"""All public mutating operations run inside one request-local transaction."""

from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.errors import Problem
from backend.logs import record
from backend.maintenance import digest
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import (
    audit,
    disasters,
    incidents,
    jobs,
    links,
    memberships,
    reports,
    users,
)
from backend.schemas import SOS, Ack, GroupChange, GroupResult


def authorize(session: Session, scope: str, token: str, *, operator=False) -> str:
    user = session.scalar(
        select(users.c.user_id).where(
            users.c.token_hash == digest(token), users.c.status == "active"
        )
    )
    if user is None:
        raise Problem(401, "unauthorized")
    role = session.scalar(
        select(memberships.c.role)
        .join(disasters)
        .where(
            memberships.c.disaster_id == scope,
            memberships.c.user_id == user,
            memberships.c.status == "active",
            disasters.c.status == "active",
        )
    )
    if not role or (operator and role != "operator"):
        raise Problem(403, "forbidden")
    return user


def trace(session, scope, action, entity, correlation, user=None):
    session.execute(
        audit.insert().values(
            disaster_id=scope,
            audit_id=str(uuid4()),
            entity_id=entity,
            action=action,
            correlation_id=str(correlation),
            user_id=user,
            recorded_at=stamp(now()),
        )
    )


def enqueue(session, settings, scope, event, version, at):
    job = str(uuid4())
    session.execute(
        jobs.insert().values(
            disaster_id=scope,
            job_id=job,
            job_type="analyze_sos",
            event_id=event,
            input_version=version,
            status="pending",
            max_attempts=settings.max_attempts,
            next_retry_at=at,
            created_at=at,
        )
    )
    return job


def ingest(
    engine: Engine, settings: Settings, scope: str, token: str, item: SOS, correlation: UUID
) -> Ack:
    event = str(item.event_id)
    with write(engine) as session:
        user = authorize(session, scope, token)
        original = item.model_dump_json()
        existing = session.execute(
            select(reports).filter_by(disaster_id=scope, event_id=event)
        ).first()
        if existing:
            if existing.user_id != user or existing.original_json != original:
                raise Problem(409, "conflict")
            job = session.execute(
                select(jobs.c.job_id).filter_by(disaster_id=scope, event_id=event, input_version=1)
            ).scalar_one()
            received, suspect, status = existing.received_at, existing.clock_suspect, "duplicate"
        else:
            current = now()
            at = stamp(current)
            loc = item.location
            times = [item.captured_at, item.occurred_at, loc.captured_at if loc else None]
            suspect = any(t and abs(current - t) > timedelta(days=7) for t in times) or bool(
                item.occurred_at and item.occurred_at > item.captured_at
            )
            session.execute(
                reports.insert().values(
                    disaster_id=scope,
                    event_id=event,
                    user_id=user,
                    original_json=original,
                    occurred_at=item.occurred_at.isoformat() if item.occurred_at else None,
                    captured_at=item.captured_at.isoformat(),
                    received_at=at,
                    clock_suspect=int(suspect),
                    latitude=loc.latitude if loc else None,
                    longitude=loc.longitude if loc else None,
                    accuracy_m=loc.accuracy_m if loc else None,
                )
            )
            job = enqueue(session, settings, scope, event, 1, at)
            trace(session, scope, "sos.accepted", event, correlation, user)
            received, status = at, "accepted"
        ack = Ack(
            schema_version=1,
            disaster_id=scope,
            event_id=event,
            job_id=job,
            received_at=received,
            clock_suspect=suspect,
            status=status,
        )
    record("sos." + status, correlation, disaster_id=scope, entity_id=event)
    return ack


def current_link(session, scope, event):
    return session.execute(
        select(links)
        .filter_by(disaster_id=scope, event_id=event)
        .order_by(links.c.version.desc())
        .limit(1)
    ).first()


def regroup(
    engine: Engine,
    settings: Settings,
    scope: str,
    event: str,
    token: str,
    item: GroupChange,
    correlation: UUID,
) -> GroupResult:
    change = str(item.change_id)
    target = str(item.incident_id) if item.incident_id else None
    version = item.expected_version + 1
    with write(engine) as session:
        user = authorize(session, scope, token, operator=True)
        if not session.scalar(
            select(reports.c.event_id).filter_by(disaster_id=scope, event_id=event)
        ):
            raise Problem(404, "not_found")
        prior = session.execute(
            select(links).filter_by(disaster_id=scope, change_id=change)
        ).first()
        if prior:
            if (
                prior.user_id,
                prior.event_id,
                prior.version,
                prior.incident_id,
                prior.created_incident,
            ) != (user, event, version, target, item.create_incident):
                raise Problem(409, "conflict")
        else:
            previous = current_link(session, scope, event)
            if (previous.version if previous else 0) != item.expected_version:
                raise Problem(409, "stale_version")
            at = stamp(now())
            old = previous.incident_id if previous else None
            if old == target:
                raise Problem(409, "conflict")
            if target:
                state = session.scalar(
                    select(incidents.c.status).filter_by(disaster_id=scope, incident_id=target)
                )
                if item.create_incident and state is None:
                    session.execute(
                        incidents.insert().values(
                            disaster_id=scope, incident_id=target, status="open", updated_at=at
                        )
                    )
                elif item.create_incident or state != "open":
                    raise Problem(409, "conflict")
            session.execute(
                update(incidents)
                .where(incidents.c.disaster_id == scope, incidents.c.incident_id.in_([old, target]))
                .values(version=incidents.c.version + 1, updated_at=at)
            )
            session.execute(
                links.insert().values(
                    disaster_id=scope,
                    change_id=change,
                    event_id=event,
                    incident_id=target,
                    user_id=user,
                    version=version,
                    created_incident=item.create_incident,
                    changed_at=at,
                )
            )
            # Retire unfinished work bound to the previous grouping and queue a fresh input.
            session.execute(
                update(jobs)
                .where(
                    jobs.c.disaster_id == scope,
                    jobs.c.event_id == event,
                    jobs.c.status.in_(["pending", "processing", "retryable_failure"]),
                )
                .values(status="manual_review", last_error_code="superseded", lease_until=None)
            )
            enqueue(session, settings, scope, event, version + 1, at)
            trace(session, scope, "report.regrouped", change, correlation, user)
    return GroupResult(
        schema_version=1, event_id=event, incident_id=target, version=version, change_id=change
    )
