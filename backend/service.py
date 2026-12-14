"""All public mutating operations run inside one request-local transaction."""

import secrets
from datetime import timedelta
from uuid import UUID, uuid4, uuid5

from sqlalchemy import Engine, select, update
from sqlalchemy.dialects.sqlite import insert

from backend import dependencies
from backend.canonical import event_values
from backend.config import Settings
from backend.errors import Problem
from backend.logs import record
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
from backend.persistence.v2 import assignments
from backend.persistence.v3 import capabilities
from backend.persistence.v4 import events, transitions
from backend.schemas import SOS, Ack, GroupChange, GroupResult, PrivateStatus
from backend.security import Identity, authorize, digest, reading


def guest_reference(s, scope):
    # Legacy reports require a membership FK. This inactive marker cannot log in.
    user = str(uuid5(UUID(scope), "guest-reports"))
    s.execute(
        insert(users)
        .values(user_id=user, status="inactive", token_hash=secrets.token_hex(32))
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    s.execute(
        insert(memberships)
        .values(disaster_id=scope, user_id=user, role="reporter", status="inactive")
        .on_conflict_do_nothing()
    )
    return user


def private_status(engine, scope, event, identity, secret, *, details=False):
    with reading(engine) as s:
        if identity:
            user = authorize(s, scope, identity).user
            found = s.scalar(
                select(reports.c.event_id).filter_by(
                    disaster_id=scope, event_id=event, user_id=user
                )
            )
        elif secret:
            found = s.scalar(
                select(capabilities.c.event_id).where(
                    capabilities.c.disaster_id == scope,
                    capabilities.c.event_id == event,
                    capabilities.c.secret_hash == digest(secret),
                    capabilities.c.expires_at > stamp(now()),
                )
            )
        else:
            raise Problem(401, "unauthorized")
        if not found:
            raise Problem(404, "not_found")
        state = s.scalar(
            select(jobs.c.status)
            .filter_by(disaster_id=scope, event_id=event)
            .order_by(jobs.c.input_version.desc())
            .limit(1)
        )
        more = {}
        if details:
            entry = dependencies.lookup(s, scope, event)
            more = dict(
                processing_status=state, dependency_state=entry.status, late=bool(entry.late)
            )
            if entry.status == "pending_dependency":
                more["processing_status"] = "blocked"
            link = current_link(s, scope, entry.root_id) if entry.root_id else None
            if link and link.incident_id:
                incident = link.incident_id
                inc_status = s.scalar(
                    select(incidents.c.status).filter_by(disaster_id=scope, incident_id=incident)
                )
                phase = s.scalar(
                    select(transitions.c.status)
                    .filter_by(disaster_id=scope, incident_id=incident)
                    .order_by(transitions.c.version.desc())
                    .limit(1)
                )
                more["incident_state"] = phase or (
                    "resolved" if inc_status == "closed" else "reported"
                )
                if more["incident_state"] not in ("resolved", "cancelled"):
                    states = set(
                        s.scalars(
                            select(assignments.c.status).filter_by(
                                disaster_id=scope, incident_id=incident
                            )
                        )
                    )
                    if "dispatched" in states:
                        more["assignment_state"] = "response_in_progress"
                    elif "planned" in states:
                        more["assignment_state"] = "response_assigned"
        return PrivateStatus(
            schema_version=1,
            event_id=event,
            **more,
            status={"pending": "received", "processing": "processing", "completed": "assessed"}.get(
                state, "review"
            ),
        )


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
    engine: Engine,
    settings: Settings,
    scope: str,
    identity: Identity | None,
    item: SOS,
    correlation: UUID,
    secret: str | None = None,
) -> Ack:
    event = str(item.event_id)
    with write(engine) as session:
        current = now()
        at = stamp(current)
        try:
            values = event_values(scope, item, current)
        except (OverflowError, ValueError) as exc:
            raise Problem(422, "invalid_request") from exc
        issued = None
        if identity:
            user = authorize(session, scope, identity).user
        else:
            if not session.scalar(
                select(disasters.c.disaster_id).filter_by(disaster_id=scope, status="active")
            ):
                raise Problem(404, "not_found")
            user = guest_reference(session, scope)
        original = item.model_dump_json()
        existing = session.execute(
            select(reports).filter_by(disaster_id=scope, event_id=event)
        ).first()
        if existing:
            if not identity:
                if not secret or not session.scalar(
                    select(capabilities.c.event_id).where(
                        capabilities.c.disaster_id == scope,
                        capabilities.c.event_id == event,
                        capabilities.c.secret_hash == digest(secret),
                        capabilities.c.expires_at > stamp(now()),
                    )
                ):
                    raise Problem(409, "conflict")
            previous = dependencies.lookup(session, scope, event)
            if existing.user_id != user or previous.fingerprint != values["fingerprint"]:
                raise Problem(409, "conflict")
            job = session.execute(
                select(jobs.c.job_id).filter_by(disaster_id=scope, event_id=event, input_version=1)
            ).scalar_one()
            received, suspect, status = existing.received_at, existing.clock_suspect, "duplicate"
        else:
            if item.corrects_event_id and not identity and not secret:
                raise Problem(401, "unauthorized")
            dependencies.validate_reference(
                session, scope, item, user, digest(secret) if secret else None, at
            )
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
            session.execute(events.insert().values(**values))
            job = enqueue(session, settings, scope, event, 1, at)
            if not identity:
                if not secret:
                    issued = secrets.token_hex(32)
                session.execute(
                    capabilities.insert().values(
                        disaster_id=scope,
                        event_id=event,
                        secret_hash=digest(secret or issued),
                        expires_at=stamp(current + timedelta(days=30)),
                    )
                )
            trace(
                session,
                scope,
                "sos.correction" if item.corrects_event_id else "sos.accepted",
                event,
                correlation,
                user if identity else None,
            )
            received, status = at, "accepted"
        if item.corrects_event_id:
            dependencies.resolve(session, scope, event, at)
        dependencies.drain(session, at, scope=scope)
        stored = dependencies.lookup(session, scope, event)
        if stored.status == "pending_dependency":
            status = "pending_dependency"
        ack = Ack(
            schema_version=1,
            disaster_id=scope,
            event_id=event,
            job_id=job,
            received_at=received,
            clock_suspect=suspect,
            status=status,
            capability_token=issued,
        )
    # Reviewable branches must remain durable, even though the client cannot acknowledge them.
    if stored.status in ("review", "rejected"):
        raise Problem(409, stored.reason or "conflict")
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
    identity: Identity,
    item: GroupChange,
    correlation: UUID,
) -> GroupResult:
    change = str(item.change_id)
    target = str(item.incident_id) if item.incident_id else None
    version = item.expected_version + 1
    with write(engine) as session:
        user = authorize(session, scope, identity, "coordinator").user
        entry = dependencies.lookup(session, scope, event)
        if entry and entry.candidate_id:
            raise Problem(409, "group_original_only")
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
            from backend.assessments import mark_incident_stale

            mark_incident_stale(session, scope, [old, target], "grouping_changed", at)
            enqueue(session, settings, scope, event, version + 1, at)
            trace(session, scope, "report.regrouped", change, correlation, user)
    return GroupResult(
        schema_version=1, event_id=event, incident_id=target, version=version, change_id=change
    )
