"""Explicit coordinator decisions. Analysis and assignment rows never change incident phase."""

import json
from collections import Counter
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select, update

from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import incidents
from backend.persistence.v2 import assignments, deliveries, delivery_events, resources
from backend.persistence.v3 import decisions, reviews
from backend.persistence.v4 import transitions
from backend.persistence.v6 import assignment_states
from backend.persistence.v8 import delivery_states
from backend.requests import Command, Observation, ObservationItem
from backend.router import errors
from backend.schemas import V1
from backend.security import Required, authorize, digest, reading
from backend.service import trace

router = APIRouter(responses=errors)
path = "/api/disasters/{disaster_id}/incidents/{incident_id}/state"
State = Literal[
    "reported",
    "assessing_needs",
    "response_pending",
    "response_in_progress",
    "partially_fulfilled",
    "resolved",
    "manual_review",
    "cancelled",
]
CLOSED = {"cancelled", "resolved"}
NEXT = {
    "reported": {"assessing_needs", "response_pending"},
    "assessing_needs": {
        "response_pending",
        "response_in_progress",
        "partially_fulfilled",
        "resolved",
    },
    "response_pending": {
        "assessing_needs",
        "response_in_progress",
        "partially_fulfilled",
        "resolved",
    },
    "response_in_progress": {"assessing_needs", "partially_fulfilled", "resolved"},
    "partially_fulfilled": {
        "assessing_needs",
        "response_in_progress",
        "partially_fulfilled",
        "resolved",
    },
    "manual_review": {"assessing_needs", "response_pending"},
    "resolved": {"assessing_needs"},
    "cancelled": {"assessing_needs"},
}


class Transition(Command):
    state: State
    needs: tuple[ObservationItem, ...] = Field(default=(), max_length=50)
    evidence_event_ids: tuple[UUID, ...] = Field(default=(), max_length=50)
    reason: Literal[
        "assessment",
        "dispatch",
        "field_review",
        "duplicate_incident",
        "false_alarm",
        "new_information",
        "uncertain",
    ]


class Phase(V1):
    incident_id: UUID
    state: State
    version: int
    needs: list[ObservationItem]
    evidence_event_ids: list[UUID]


def latest(s, scope, incident):
    return s.execute(
        select(transitions)
        .filter_by(disaster_id=scope, incident_id=incident)
        .order_by(transitions.c.version.desc())
        .limit(1)
    ).first()


def snapshot(incident, version, row, *, closed=False):
    return Phase(
        schema_version=1,
        incident_id=incident,
        version=version,
        state=row.status if row else ("resolved" if closed else "reported"),
        needs=json.loads(row.needs_json) if row else [],
        evidence_event_ids=json.loads(row.evidence_json) if row else [],
    )


def current(s, scope, incident):
    record = s.execute(select(incidents).filter_by(disaster_id=scope, incident_id=incident)).first()
    if not record:
        raise Problem(404, "not_found")
    return snapshot(
        incident, record.version, latest(s, scope, incident), closed=record.status == "closed"
    )


def coverage(s, scope, incident, needs, ids):
    """Only independently verified owner observations for this incident count.
    Custody-backed deliveries count additive validated lines once per current event.
    Legacy observations on one task cannot multiply its resource contribution.
    """
    reopening = s.scalar(
        select(transitions.c.recorded_at)
        .where(
            transitions.c.disaster_id == scope,
            transitions.c.incident_id == incident,
            transitions.c.previous_state.in_(CLOSED),
        )
        .order_by(transitions.c.version.desc())
        .limit(1)
    )
    query = (
        select(
            delivery_events,
            assignment_states.c.lifecycle_status,
            deliveries.c.validated_items_json,
            delivery_states.c.record_status,
        )
        .select_from(delivery_events)
        .join(assignments)
        .outerjoin(
            assignment_states,
            (assignment_states.c.disaster_id == scope)
            & (assignment_states.c.assignment_id == assignments.c.assignment_id),
        )
        .outerjoin(
            deliveries,
            (deliveries.c.disaster_id == scope)
            & (deliveries.c.event_id == delivery_events.c.event_id),
        )
        .outerjoin(
            delivery_states,
            (delivery_states.c.disaster_id == scope)
            & (delivery_states.c.delivery_id == deliveries.c.delivery_id),
        )
        .join(
            reviews,
            (reviews.c.disaster_id == scope) & (reviews.c.event_id == delivery_events.c.event_id),
        )
        .join(decisions)
        .where(
            delivery_events.c.disaster_id == scope,
            delivery_events.c.event_id.in_(ids),
            assignments.c.incident_id == incident,
            assignments.c.status.in_(["dispatched", "completed"]),
            reviews.c.reason == "owner",
            decisions.c.decision == "verified_evidence",
        )
    )
    if reopening:
        query = query.where(delivery_events.c.received_at > reopening)
    evidence = s.execute(query).all()
    if len(evidence) != len(ids):
        raise Problem(409, "unverified_evidence")
    credits = {}
    supplied = Counter()
    for row in evidence:
        if row.lifecycle_status is not None:
            if row.record_status != "current" or not row.validated_items_json:
                raise Problem(409, "unverified_evidence")
            for item in json.loads(row.validated_items_json):
                key = (item["resource_id"], item["unit"])
                if key in needs:
                    supplied[key] += item["quantity"]
            continue
        observation = Observation.model_validate_json(row.original_json)
        for line in observation.items:
            key = (str(line.resource_id), line.unit)
            if key in needs:
                task = (row.assignment_id, key)
                credits[task] = max(credits.get(task, 0), line.quantity)
    for (_, resource), qty in credits.items():
        supplied[resource] += qty
    return bool(supplied), bool(needs) and all(supplied[key] >= qty for key, qty in needs.items())


def validate(s, scope, incident, phase, item):
    target = item.state
    if phase.version != item.expected_version:
        raise Problem(409, "stale_version")
    allowed = NEXT[phase.state].copy()
    if phase.state not in CLOSED:
        allowed.update({"manual_review", "cancelled"})
    if target not in allowed:
        raise Problem(409, "invalid_transition")
    if target == "cancelled" and item.reason not in ("duplicate_incident", "false_alarm"):
        raise Problem(409, "cancellation_reason_required")
    if phase.state in CLOSED and item.reason != "new_information":
        raise Problem(409, "reopen_reason_required")
    needs = {(str(x.resource_id), x.unit): x.quantity for x in phase.needs}
    for line in item.needs:
        resource = str(line.resource_id)
        unit = s.scalar(select(resources.c.unit).filter_by(disaster_id=scope, resource_id=resource))
        if unit != line.unit or line.quantity < needs.get((resource, unit), 0):
            raise Problem(409, "invalid_need")
        needs[resource, unit] = line.quantity
    if len(needs) > 50 or (target in ("response_pending", "response_in_progress") and not needs):
        raise Problem(409, "needs_required")
    if target == "response_in_progress" and not s.scalar(
        select(assignments.c.assignment_id).filter_by(
            disaster_id=scope, incident_id=incident, status="dispatched"
        )
    ):
        raise Problem(409, "dispatch_required")
    ids = set() if phase.state in CLOSED else set(map(str, phase.evidence_event_ids))
    if ids:
        # Preserve the historical transition but never carry a reversal into a new one.
        ids.difference_update(
            s.scalars(
                select(deliveries.c.event_id)
                .join(
                    delivery_states,
                    (delivery_states.c.disaster_id == scope)
                    & (delivery_states.c.delivery_id == deliveries.c.delivery_id),
                )
                .where(
                    deliveries.c.disaster_id == scope,
                    deliveries.c.event_id.in_(ids),
                    delivery_states.c.record_status != "current",
                )
            ).all()
        )
    ids.update(map(str, item.evidence_event_ids))
    if len(ids) > 50:
        raise Problem(409, "evidence_limit")
    if target in ("partially_fulfilled", "resolved"):
        if not needs or item.reason != "field_review":
            raise Problem(409, "review_required")
        partial, complete = coverage(s, scope, incident, needs, ids)
        if target == "resolved" and not complete:
            raise Problem(409, "outstanding_needs")
        if target == "partially_fulfilled" and (not partial or complete):
            raise Problem(409, "invalid_partial")
    elif item.evidence_event_ids:
        raise Problem(409, "invalid_transition")
    return [
        dict(resource_id=k[0], unit=k[1], quantity=q) for k, q in sorted(needs.items())
    ], sorted(ids)


@router.get(path)
def state(disaster_id: UUID, incident_id: UUID, identity: Required, request: Request) -> Phase:
    with reading(request.app.state.engine) as s:
        authorize(s, str(disaster_id), identity, "coordinator")
        return current(s, str(disaster_id), str(incident_id))


@router.put(path)
def transition(
    disaster_id: UUID, incident_id: UUID, identity: Required, request: Request, item: Transition
) -> Phase:
    scope, incident = str(disaster_id), str(incident_id)
    fingerprint = digest(item.model_dump_json())
    with write(request.app.state.engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        previous = s.execute(
            select(transitions).filter_by(disaster_id=scope, request_id=str(item.request_id))
        ).first()
        if previous:
            if (previous.user_id, previous.incident_id, previous.fingerprint) != (
                actor.user,
                incident,
                fingerprint,
            ):
                raise Problem(409, "conflict")
            return snapshot(incident, previous.version, previous)
        phase = current(s, scope, incident)
        needs, ids = validate(s, scope, incident, phase, item)
        at = stamp(now())
        updated = s.execute(
            update(incidents)
            .filter_by(disaster_id=scope, incident_id=incident, version=phase.version)
            .values(
                status="closed" if item.state in CLOSED else "open",
                version=phase.version + 1,
                updated_at=at,
            )
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        s.execute(
            transitions.insert().values(
                disaster_id=scope,
                incident_id=incident,
                request_id=str(item.request_id),
                user_id=actor.user,
                previous_state=phase.state,
                status=item.state,
                version=phase.version + 1,
                needs_json=json.dumps(needs),
                evidence_json=json.dumps(ids),
                reason=item.reason,
                recorded_at=at,
                fingerprint=fingerprint,
            )
        )
        trace(
            s, scope, "incident." + item.state, incident, request.state.correlation_id, actor.user
        )
        return current(s, scope, incident)
