"""Shared object filters for detail, lists and all-or-nothing lookups."""

from typing import Literal

from pydantic import ValidationError
from sqlalchemy import case, func, select

from backend.advisory import Recommendation
from backend.errors import Problem
from backend.persistence.v1 import audit, disasters, incidents, memberships
from backend.persistence.v2 import (
    assignments,
    deliveries,
    delivery_events,
    hazards,
    inventory,
    plans,
    receipts,
    routes,
    warehouses,
)
from backend.persistence.v3 import credentials, decisions, grants, reviews
from backend.requests import Observation
from backend.security import active, authorize, member, reading

Kind = Literal[
    "incidents",
    "hazards",
    "warehouses",
    "inventory",
    "plans",
    "assignments",
    "routes",
    "deliveries",
    "receipts",
    "audit",
    "reviews",
    "members",
]
# Only these columns can leave the service. Never serialize original_json or receipt payloads.
VIEWS = {
    "incidents": (incidents, "incident_id status version updated_at"),
    "hazards": (hazards, "hazard_id zone_id status version updated_at"),
    "warehouses": (warehouses, "warehouse_id zone_id name version"),
    "inventory": (
        inventory,
        "stock_id warehouse_id resource_id on_hand reserved version updated_at",
    ),
    "plans": (plans, "plan_id status version expires_at"),
    "assignments": (assignments, "assignment_id plan_id incident_id status version"),
    "routes": (routes, "route_id assignment_id status version hazard_version graph_version"),
    "deliveries": (deliveries, "delivery_id event_id validated_at"),
    "receipts": (receipts, "receipt_id delivery_id key_id issued_at"),
    "audit": (audit, "audit_id action entity_id user_id recorded_at correlation_id"),
    "reviews": (reviews, "event_id reason recovery_reason"),
    "members": (memberships, "user_id status version"),
}


def statement(scope, actor, kind):
    table, fields = VIEWS[kind]
    columns = [table.c[name] for name in fields.split()]
    key = columns[0]
    query = select(*columns).where(table.c.disaster_id == scope)
    if kind in ("audit", "members"):
        actor.require("administrator")
        if kind == "members":
            legacy = case((memberships.c.role == "operator", "coordinator"), else_="citizen")
            query = (
                query.join(credentials, credentials.c.user_id == memberships.c.user_id)
                .outerjoin(
                    grants,
                    (grants.c.disaster_id == scope) & (grants.c.user_id == memberships.c.user_id),
                )
                .add_columns(
                    func.coalesce(grants.c.role, legacy).label("role"),
                    func.coalesce(grants.c.inventory_write, 0).label("inventory_write"),
                )
            )
    elif kind in ("assignments", "routes", "deliveries", "receipts"):
        actor.require("volunteer", "coordinator")
        if actor.role == "volunteer":
            owned = select(assignments.c.assignment_id).where(
                assignments.c.disaster_id == scope,
                assignments.c.user_id == actor.user,
                assignments.c.status.in_(["planned", "dispatched", "completed"]),
            )
            if kind in ("assignments", "routes"):
                query = query.where(table.c.assignment_id.in_(owned))
            else:
                own_events = select(delivery_events.c.event_id).where(
                    delivery_events.c.disaster_id == scope,
                    delivery_events.c.user_id == actor.user,
                    delivery_events.c.assignment_id.in_(owned),
                )
                if kind == "deliveries":
                    query = query.where(deliveries.c.event_id.in_(own_events))
                else:
                    query = query.where(
                        receipts.c.delivery_id.in_(
                            select(deliveries.c.delivery_id).where(
                                deliveries.c.disaster_id == scope,
                                deliveries.c.event_id.in_(own_events),
                            )
                        )
                    )
        elif kind == "assignments":
            query = query.add_columns(assignments.c.user_id)
    else:
        actor.require("coordinator")
        if kind == "reviews":
            query = (
                query.join(delivery_events)
                .outerjoin(
                    decisions,
                    (decisions.c.disaster_id == reviews.c.disaster_id)
                    & (decisions.c.event_id == reviews.c.event_id),
                )
                .add_columns(
                    delivery_events.c.assignment_id,
                    delivery_events.c.received_at,
                    decisions.c.decision,
                )
            )
    return query, key


def records(engine, scope, identity, kind, *, ids=None, offset=0, limit=50):
    with reading(engine) as s:
        actor = authorize(s, scope, identity)
        stmt, key = statement(scope, actor, kind)
        if ids is not None:
            stmt = stmt.where(key.in_(ids))
        data = [
            dict(r) for r in s.execute(stmt.order_by(key).offset(offset).limit(limit)).mappings()
        ]
        if ids is not None and len(data) != len(set(ids)):
            raise Problem(404, "not_found")
        if kind == "plans" and ids and len(ids) == 1:
            raw = s.scalar(
                select(plans.c.proposal_json).filter_by(disaster_id=scope, plan_id=ids[0])
            )
            try:
                proposal = Recommendation.model_validate_json(raw)
            except ValidationError as exc:
                raise Problem(409, "conflict") from exc
            if str(proposal.disaster_id) != scope or str(proposal.plan_id) != ids[0]:
                raise Problem(409, "conflict")
            data[0]["items"] = list(proposal.items)
        if kind == "reviews" and ids and len(ids) == 1:
            raw = s.scalar(
                select(delivery_events.c.original_json).filter_by(
                    disaster_id=scope, event_id=ids[0]
                )
            )
            observation = Observation.model_validate_json(raw)
            data[0]["items"] = [line.model_dump(mode="json") for line in observation.items]
            data[0]["expected_version"] = observation.expected_version
            data[0]["captured_at"] = observation.captured_at
        return data


def operations(engine, identity):
    with reading(engine) as s:
        active(s, identity)
        scopes = s.scalars(
            select(memberships.c.disaster_id)
            .join(disasters)
            .where(
                memberships.c.user_id == identity.user,
                memberships.c.status == "active",
                disasters.c.status == "active",
            )
            .order_by(memberships.c.disaster_id)
            .limit(100)
        ).all()
        result = []
        for scope in scopes:
            access = member(s, scope, identity.user)
            result.append(
                dict(
                    schema_version=1,
                    disaster_id=scope,
                    role=access.role,
                    inventory_write=access.inventory_write,
                )
            )
        return result


def dashboard(engine, scope):
    with reading(engine) as s:
        if not s.scalar(
            select(disasters.c.disaster_id).filter_by(disaster_id=scope, status="active")
        ):
            raise Problem(404, "not_found")
        count = s.scalar(
            select(func.count()).select_from(incidents).filter_by(disaster_id=scope, status="open")
        )
    band = (
        "suppressed"
        if count < 10
        else "10-49"
        if count < 50
        else "50-99"
        if count < 100
        else "100+"
    )
    return dict(schema_version=1, open_incidents=band)
