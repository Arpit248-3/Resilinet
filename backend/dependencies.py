"""Resolve immutable correction references under the same writer lock as job state."""

from uuid import UUID, uuid5

from sqlalchemy import and_, select, update
from sqlalchemy.orm import aliased

from backend.errors import Problem
from backend.persistence.v1 import jobs, links, reports
from backend.persistence.v3 import capabilities
from backend.persistence.v4 import events
from backend.persistence.v5 import incident_intelligence_state


def lookup(s, scope, event):
    return s.execute(select(events).filter_by(disaster_id=scope, event_id=event)).first()


def owner(s, scope, event, at):
    user = s.scalar(select(reports.c.user_id).filter_by(disaster_id=scope, event_id=event))
    secret = s.execute(select(capabilities).filter_by(disaster_id=scope, event_id=event)).first()
    if (secret and secret.expires_at <= at) or (
        not secret and user == str(uuid5(UUID(scope), "guest-reports"))
    ):
        return None
    return user, secret.secret_hash if secret else None


def validate_reference(s, scope, item, user, proof, at):
    if not item.corrects_event_id:
        return
    parent = str(item.corrects_event_id)
    for _ in range(32):
        if parent == str(item.event_id):
            raise Problem(422, "dependency_cycle")
        entry = lookup(s, scope, parent)
        if not entry:
            return
        if owner(s, scope, parent, at) != (user, proof):
            raise Problem(409, "conflict")
        if not entry.candidate_id:
            return
        parent = entry.candidate_id
    raise Problem(422, "invalid_reference")


def block(s, scope, condition, state, code):
    affected = select(events.c.event_id).where(events.c.disaster_id == scope, condition)
    s.execute(
        update(jobs)
        .where(
            jobs.c.disaster_id == scope,
            jobs.c.event_id.in_(affected),
            jobs.c.status.in_(["processing", "pending", "retryable_failure"]),
        )
        .values(status="manual_review", lease_until=None, last_error_code=code)
    )
    s.execute(
        update(events)
        .where(events.c.disaster_id == scope, condition)
        .values(status=state, reason=code)
    )


def resolve(s, scope, event, at):
    child = lookup(s, scope, event)
    if child.status != "pending_dependency":
        return
    parent = lookup(s, scope, child.candidate_id)
    if not parent or parent.status == "pending_dependency":
        return
    source = owner(s, scope, event, at)
    if not source or source != owner(s, scope, parent.event_id, at) or parent.status == "rejected":
        block(s, scope, events.c.event_id == event, "rejected", "conflict")
        return
    if child.event_version != parent.event_version + 1:
        block(s, scope, events.c.event_id == event, "review", "stale_version")
        return
    sibling = s.scalar(
        select(events.c.event_id).where(
            events.c.disaster_id == scope, events.c.parent_id == parent.event_id
        )
    )
    s.execute(
        update(events)
        .filter_by(disaster_id=scope, event_id=event)
        .values(
            parent_id=parent.event_id,
            root_id=parent.root_id,
            status="ready" if parent.root_id else "review",
        )
    )
    if sibling or parent.status == "review":
        # Freeze all derived branches. The original SOS remains eligible for assessment.
        reason = "competing_corrections" if sibling else (parent.reason or "competing_corrections")
        affected = (
            and_(events.c.root_id == parent.root_id, events.c.parent_id.is_not(None))
            if parent.root_id
            else events.c.event_id == event
        )
        block(s, scope, affected, "review", reason)
    elif parent.root_id:
        root_link = s.execute(
            select(links.c.incident_id)
            .filter_by(disaster_id=scope, event_id=parent.root_id)
            .order_by(links.c.version.desc())
            .limit(1)
        ).first()
        if root_link and root_link.incident_id:
            s.execute(
                update(incident_intelligence_state)
                .where(
                    incident_intelligence_state.c.disaster_id == scope,
                    incident_intelligence_state.c.incident_id == root_link.incident_id,
                )
                .values(
                    evidence_revision=incident_intelligence_state.c.evidence_revision + 1,
                    stale=1,
                    requires_review=1,
                    updated_at=at,
                )
            )
            s.execute(
                update(incident_intelligence_state)
                .where(
                    incident_intelligence_state.c.disaster_id == scope,
                    incident_intelligence_state.c.incident_id == root_link.incident_id,
                    incident_intelligence_state.c.override_id.is_not(None),
                )
                .values(override_stale=1)
            )


def drain(s, at, *, scope=None, limit=32):
    """Bound fan-out per transaction. Worker polling and authorized retries resume the rest."""
    parent = aliased(events)
    statement = (
        select(events.c.disaster_id, events.c.event_id)
        .join(
            parent,
            and_(
                parent.c.disaster_id == events.c.disaster_id,
                parent.c.event_id == events.c.candidate_id,
            ),
        )
        .where(events.c.status == "pending_dependency", parent.c.status != "pending_dependency")
    )
    if scope is not None:
        statement = statement.where(events.c.disaster_id == scope)
    remaining = limit
    while remaining:
        rows = s.execute(statement.limit(remaining)).all()
        if not rows:
            return
        for tenant, event in rows:
            resolve(s, tenant, event, at)
        remaining -= len(rows)
