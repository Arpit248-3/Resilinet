"""Preserve offline field observations. These actions never issue stock or sign receipts."""

import hashlib
import json

from pydantic import ValidationError
from sqlalchemy import select, update

from backend.canonical import canonical_json
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v2 import assignments, delivery_events
from backend.persistence.v3 import changes, decisions, reviews
from backend.persistence.v8 import (
    delivery_observation_records,
    delivery_observation_states,
    delivery_states,
)
from backend.requests import EvidenceStatus, Observation
from backend.security import authorize
from backend.service import trace


def observation_fingerprint(scope: str, item: Observation) -> str:
    """Canonical SHA-256 over immutable observation fields (excluding transport metadata)."""
    payload = item.model_dump()
    payload["disaster_id"] = scope
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def submit(engine, scope, identity, item, correlation, *, recovery=None, sync=False):
    event = str(item.event_id)
    assignment = str(item.assignment_id)
    fp = observation_fingerprint(scope, item)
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
            try:
                prior_bytes = canonical_json(
                    Observation.model_validate_json(prior.original_json).model_dump()
                )
            except ValidationError as exc:
                # A direct delivery or correction already owns this event identifier.
                raise Problem(409, "conflict") from exc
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
                and task.status in ("dispatched",)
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
            s.execute(
                delivery_observation_records.insert().values(
                    disaster_id=scope,
                    event_id=event,
                    fingerprint=fp,
                    captured_at=stamp(item.captured_at),
                    received_at=received,
                    reporter_id=actor.user,
                    assignment_id=assignment,
                    expected_version=item.expected_version,
                    evidence_kind=item.evidence_kind,
                    evidence_summary=item.evidence_ref,
                    items_json=json.dumps(
                        [line.model_dump(mode="json") for line in item.items], sort_keys=True
                    ),
                )
            )
            rev_reasons = [reason] + ([recovery] if recovery else [])
            ev_st = "submitted" if reason == "owner" else "needs_review"
            s.execute(
                delivery_observation_states.insert().values(
                    disaster_id=scope,
                    event_id=event,
                    business_status="reported" if reason == "owner" else "pending_review",
                    evidence_status=ev_st,
                    requires_reconciliation=int(reason != "owner"),
                    review_reasons_json=json.dumps(rev_reasons),
                    delivery_id=None,
                    version=1,
                    updated_at=received,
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
            at = stamp(now())
            s.execute(
                decisions.insert().values(
                    disaster_id=scope,
                    event_id=event,
                    user_id=actor.user,
                    decision=item.decision,
                    reason=item.reason,
                    decided_at=at,
                )
            )
            obs_st = s.execute(
                select(delivery_observation_states).filter_by(disaster_id=scope, event_id=event)
            ).first()
            if obs_st:
                s.execute(
                    update(delivery_observation_states)
                    .filter_by(disaster_id=scope, event_id=event, version=obs_st.version)
                    .values(
                        evidence_status=item.decision,
                        version=obs_st.version + 1,
                        updated_at=at,
                    )
                )
                if obs_st.delivery_id:
                    ds = s.execute(
                        select(delivery_states).filter_by(
                            disaster_id=scope, delivery_id=obs_st.delivery_id
                        )
                    ).first()
                    if ds:
                        s.execute(
                            update(delivery_states)
                            .filter_by(
                                disaster_id=scope,
                                delivery_id=obs_st.delivery_id,
                                version=ds.version,
                            )
                            .values(
                                evidence_status=item.decision,
                                version=ds.version + 1,
                                updated_at=at,
                            )
                        )
            trace(s, scope, "evidence." + item.decision, event, correlation, actor.user)
    return EvidenceStatus(schema_version=1, event_id=event, status=item.decision)
