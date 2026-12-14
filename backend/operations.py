"""Authorization and conditional writes. Recheck permissions under the same writer lock."""

import json
from collections import Counter
from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import select, update

from backend.accounts import change_role
from backend.advisory import Recommendation
from backend.errors import Problem
from backend.inventory_ops import _allocatable_for_stock, apply_receive_tx
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import incidents
from backend.persistence.v2 import assignments, inventory, plans, resources
from backend.persistence.v3 import changes, commands
from backend.persistence.v5 import allocation_plan_states, zone_assessments
from backend.persistence.v6 import (
    allocation_plan_contexts,
    assignment_item_custody,
    assignment_states,
)
from backend.persistence.v9 import assignment_mission_states
from backend.persistence.v10 import mission_lifecycle_extensions, responder_active_missions
from backend.requests import Changed
from backend.security import authorize, digest, member
from backend.service import trace


def record_stock(s, scope, actor, entity, item):
    return apply_receive_tx(s, scope, actor, entity, item)


def approve(s, scope, actor, entity, item):
    plan = s.execute(select(plans).filter_by(disaster_id=scope, plan_id=entity)).first()
    if not plan:
        raise Problem(404, "not_found")
    if s.scalar(
        select(allocation_plan_states.c.stale).filter_by(disaster_id=scope, plan_id=entity)
    ):
        raise Problem(409, "stale_version")
    try:
        recommendation = Recommendation.model_validate_json(plan.proposal_json)
        expiry = datetime.fromisoformat(plan.expires_at)
    except (ValidationError, ValueError) as exc:
        raise Problem(409, "conflict") from exc
    if (
        plan.status != "proposed"
        or plan.version != item.expected_version
        or str(recommendation.disaster_id) != scope
        or str(recommendation.plan_id) != entity
        or recommendation.version != plan.version
        or recommendation.expires_at != expiry
        or expiry <= now()
    ):
        raise Problem(409, "stale_version")
    # Approval records an authorization only. Execution must recheck the same snapshots.
    ctx = s.execute(
        select(allocation_plan_contexts).filter_by(disaster_id=scope, plan_id=entity)
    ).first()
    if ctx:
        for zid, zinfo in json.loads(ctx.zone_versions_json).items():
            latest_z = s.execute(
                select(zone_assessments)
                .filter_by(disaster_id=scope, zone_id=zid, stale=0)
                .order_by(zone_assessments.c.computed_at.desc())
                .limit(1)
            ).first()
            if not latest_z or latest_z.assessment_id != zinfo.get("assessment_id"):
                raise Problem(409, "stale_version")
    quantities = Counter()
    at_iso = stamp(now())
    for line in recommendation.items:
        incident = s.scalar(
            select(incidents.c.version).filter_by(
                disaster_id=scope, incident_id=str(line.incident_id), status="open"
            )
        )
        stock = s.execute(
            select(inventory, resources.c.unit)
            .join(resources)
            .where(
                inventory.c.disaster_id == scope,
                inventory.c.resource_id == str(line.resource_id),
                inventory.c.warehouse_id == str(line.warehouse_id),
            )
        ).first()
        if (
            not stock
            or stock.version != line.stock_version
            or stock.unit != line.unit
            or incident != line.incident_version
        ):
            raise Problem(409, "stale_version")
        allocatable, _ = _allocatable_for_stock(s, scope, stock, at_iso)
        quantities[stock.stock_id] += line.quantity
        if quantities[stock.stock_id] > allocatable:
            raise Problem(409, "conflict")
    if expiry <= now():
        raise Problem(409, "stale_version")
    s.execute(
        update(plans)
        .filter_by(disaster_id=scope, plan_id=entity)
        .values(status="approved", version=plan.version + 1, updated_at=stamp(now()))
    )
    return plan.version + 1


def reassign(s, scope, actor, entity, item):
    task = s.execute(select(assignments).filter_by(disaster_id=scope, assignment_id=entity)).first()
    if not task:
        raise Problem(404, "not_found")
    target = str(item.volunteer_id)
    member(s, scope, target).require("volunteer")
    if task.version != item.expected_version:
        raise Problem(409, "stale_version")
    if task.status not in ("planned", "dispatched") or task.user_id == target:
        raise Problem(409, "conflict")
    s.execute(
        changes.insert().values(
            disaster_id=scope,
            request_id=str(item.request_id),
            assignment_id=entity,
            old_user=task.user_id,
            new_user=target,
            previous_version=task.version,
        )
    )
    at = stamp(now())
    s.execute(
        update(assignments)
        .filter_by(disaster_id=scope, assignment_id=entity)
        .values(user_id=target, version=task.version + 1, updated_at=at)
    )
    ms = s.execute(
        select(assignment_mission_states).filter_by(disaster_id=scope, assignment_id=entity)
    ).first()
    if ms:
        ext_row = s.execute(
            select(mission_lifecycle_extensions).filter_by(disaster_id=scope, assignment_id=entity)
        ).first()
        in_transit = any(
            c.in_transit_qty > 0
            for c in s.execute(
                select(assignment_item_custody).filter_by(disaster_id=scope, assignment_id=entity)
            ).all()
        )
        can_reset_reconcile = (
            ms.mission_status == "reconciliation_required"
            and not in_transit
            and ext_row is not None
            and ext_row.extended_status in ("declined", "reassignment_required")
        )
        reset_status = (
            "assigned"
            if ms.mission_status in ("assigned", "acknowledged", "en_route", "arrived")
            or can_reset_reconcile
            else ms.mission_status
        )
        if in_transit:
            reset_status = "reconciliation_required"
            s.execute(
                update(assignment_states)
                .filter_by(disaster_id=scope, assignment_id=entity)
                .values(
                    lifecycle_status=reset_status,
                    reconciliation_reason="Owner changed with stock in custody",
                    version=assignment_states.c.version + 1,
                    updated_at=at,
                )
            )
        s.execute(
            update(assignment_mission_states)
            .filter_by(disaster_id=scope, assignment_id=entity)
            .values(
                owner_user_id=target,
                mission_status=reset_status,
                acknowledged_at=None if reset_status == "assigned" else ms.acknowledged_at,
                en_route_at=None if reset_status == "assigned" else ms.en_route_at,
                arrived_at=None if reset_status == "assigned" else ms.arrived_at,
                last_note="reassigned",
                version=ms.version + 1,
                updated_at=at,
            )
        )
        s.execute(
            responder_active_missions.delete().where(
                responder_active_missions.c.disaster_id == scope,
                responder_active_missions.c.assignment_id == entity,
            )
        )
        if ext_row and reset_status in ("assigned", "reconciliation_required"):
            s.execute(
                update(mission_lifecycle_extensions)
                .filter_by(disaster_id=scope, assignment_id=entity)
                .values(
                    extended_status=reset_status,
                    previous_active_status=None,
                    reason="reassigned",
                    updated_by=actor.user,
                    version=ext_row.version + 1,
                    updated_at=at,
                )
            )
    return task.version + 1


def execute(engine, scope, identity, entity, item, action, correlation):
    role, apply = {
        "access.changed": ("administrator", change_role),
        "inventory.received": ("coordinator", record_stock),
        "plan.approved": ("coordinator", approve),
        "assignment.reassigned": ("coordinator", reassign),
    }[action]
    with write(engine) as s:
        actor = authorize(s, scope, identity, role)
        if action == "inventory.received" and not actor.inventory_write:
            raise Problem(403, "forbidden")
        request_id = str(item.request_id)
        fingerprint = digest(item.model_dump_json())
        existing = s.execute(
            select(commands).filter_by(disaster_id=scope, request_id=request_id)
        ).first()
        if existing:
            if (existing.user_id, existing.entity_id, existing.action, existing.fingerprint) != (
                actor.user,
                entity,
                action,
                fingerprint,
            ):
                raise Problem(409, "conflict")
            return Changed.model_validate_json(existing.result_json)
        version = apply(s, scope, actor, entity, item)
        result = Changed(schema_version=1, entity_id=entity, version=version)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=request_id,
                user_id=actor.user,
                entity_id=entity,
                action=action,
                fingerprint=fingerprint,
                result_json=result.model_dump_json(),
            )
        )
        if action == "access.changed":
            action += f".{item.role}." + ("active" if item.active else "inactive")
            if item.inventory_write:
                action += ".inventory"
        trace(s, scope, action, entity, correlation, actor.user)
    return result
