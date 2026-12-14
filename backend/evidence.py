"""Preserve offline field observations. These actions never issue stock or sign receipts."""

from sqlalchemy import select

from backend.canonical import canonical_json
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v2 import assignments, delivery_events
from backend.persistence.v3 import changes, decisions, reviews
from backend.requests import EvidenceStatus, Observation
from backend.security import authorize
from backend.service import trace


def submit(engine, scope, identity, item, correlation, *, recovery=None, sync=False):
    event = str(item.event_id)
    assignment = str(item.assignment_id)
    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator" if recovery else "volunteer")
        original = item.model_dump_json()
        received = stamp(now())
        prior = s.execute(
            select(delivery_events, reviews.c.reason, reviews.c.recovery_reason)
            .outerjoin(reviews)
            .where(delivery_events.c.disaster_id == scope, delivery_events.c.event_id == event)
        ).first()
        if prior:
            if not prior.reason:
                raise Problem(409, "conflict")
            prior_bytes = canonical_json(
                Observation.model_validate_json(prior.original_json).model_dump()
            )
            if (prior.user_id, prior_bytes, prior.recovery_reason) != (
                actor.user,
                canonical_json(item.model_dump()),
                recovery,
            ):
                raise Problem(409, "conflict")
            reason = prior.reason
        else:
            task = s.execute(
                select(assignments).filter_by(disaster_id=scope, assignment_id=assignment)
            ).first()
            if not task:
                raise Problem(404, "not_found")
            if recovery:
                reason = "assisted"
            elif (
                task.user_id == actor.user
                and task.version == item.expected_version
                and task.status == "dispatched"
            ):
                reason = "owner"
            elif task.user_id == actor.user or s.scalar(
                select(changes.c.request_id).filter_by(
                    disaster_id=scope,
                    assignment_id=assignment,
                    old_user=actor.user,
                    previous_version=item.expected_version,
                )
            ):
                reason = "assignment_changed"
            else:
                raise Problem(404, "not_found")
            s.execute(
                delivery_events.insert().values(
                    disaster_id=scope,
                    event_id=event,
                    assignment_id=assignment,
                    user_id=actor.user,
                    original_json=original,
                    captured_at=item.captured_at.isoformat(),
                    received_at=received,
                )
            )
            s.execute(
                reviews.insert().values(
                    disaster_id=scope, event_id=event, reason=reason, recovery_reason=recovery
                )
            )
            action = "evidence.override." + recovery if recovery else "evidence." + reason
            trace(s, scope, action, event, correlation, actor.user)
        decision = s.scalar(
            select(decisions.c.decision).filter_by(disaster_id=scope, event_id=event)
        )
    result = EvidenceStatus(
        schema_version=1,
        event_id=event,
        status=decision or ("submitted" if reason == "owner" else "needs_review"),
    )
    if sync:
        return result, prior is not None, prior.received_at if prior else received
    return result


def decide(engine, scope, identity, event, item, correlation):
    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        source = s.scalar(
            select(delivery_events.c.user_id)
            .join(reviews)
            .where(delivery_events.c.disaster_id == scope, delivery_events.c.event_id == event)
        )
        if not source:
            raise Problem(404, "not_found")
        if actor.user == source:
            raise Problem(403, "forbidden")
        prior = s.execute(select(decisions).filter_by(disaster_id=scope, event_id=event)).first()
        if prior:
            if (prior.user_id, prior.decision, prior.reason) != (
                actor.user,
                item.decision,
                item.reason,
            ):
                raise Problem(409, "conflict")
        else:
            s.execute(
                decisions.insert().values(
                    disaster_id=scope,
                    event_id=event,
                    user_id=actor.user,
                    decision=item.decision,
                    reason=item.reason,
                    decided_at=stamp(now()),
                )
            )
            trace(s, scope, "evidence." + item.decision, event, correlation, actor.user)
    return EvidenceStatus(schema_version=1, event_id=event, status=item.decision)
