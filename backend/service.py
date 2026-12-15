"""All public mutating operations run inside one request-local transaction."""

import json
import secrets
from datetime import datetime, timedelta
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
from backend.persistence.v2 import assignments, zones
from backend.persistence.v3 import capabilities
from backend.persistence.v4 import events, transitions
from backend.persistence.v5 import incident_intelligence_state, report_intelligence
from backend.persistence.v9 import report_locations
from backend.privacy import build_report_preview
from backend.schemas import (
    SOS,
    Ack,
    GroupChange,
    GroupResult,
    PrivateStatus,
    ReportDetailView,
    ReportLocationView,
)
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


def _parse_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def get_report_detail(
    engine: Engine, scope: str, event: str, identity: Identity
) -> ReportDetailView:
    """Return authorized structured SOS and citizen location detail within disaster scope."""
    with reading(engine) as s:
        actor = authorize(s, scope, identity)
        rl = report_locations
        row = s.execute(
            select(
                reports.c.disaster_id,
                reports.c.event_id,
                reports.c.user_id,
                reports.c.original_json,
                reports.c.occurred_at,
                reports.c.captured_at,
                reports.c.received_at,
                reports.c.clock_suspect,
                reports.c.latitude,
                reports.c.longitude,
                reports.c.accuracy_m,
                rl.c.latitude.label("rl_lat"),
                rl.c.longitude.label("rl_lon"),
                rl.c.accuracy_m.label("rl_acc"),
                rl.c.location_source.label("rl_source"),
                rl.c.location_captured_at.label("rl_cap"),
                rl.c.landmark.label("rl_landmark"),
                rl.c.zone_id.label("rl_zone_id"),
                rl.c.recorded_at.label("rl_recorded"),
            )
            .select_from(
                reports.outerjoin(
                    rl,
                    (rl.c.disaster_id == reports.c.disaster_id)
                    & (rl.c.event_id == reports.c.event_id),
                )
            )
            .where(reports.c.disaster_id == scope, reports.c.event_id == event)
        ).first()
        if not row or (actor.role != "coordinator" and row.user_id != actor.user):
            raise Problem(404, "not_found")
        original = json.loads(row.original_json)
        orig_loc = original.get("location") or {}
        lat = row.rl_lat if row.rl_lat is not None else row.latitude
        lon = row.rl_lon if row.rl_lon is not None else row.longitude
        acc = row.rl_acc if row.rl_acc is not None else row.accuracy_m
        source = row.rl_source or orig_loc.get("source") or "unknown"
        cap = _parse_iso(row.rl_cap) if row.rl_cap else _parse_iso(orig_loc.get("captured_at"))
        landmark = row.rl_landmark if row.rl_landmark is not None else orig_loc.get("landmark")
        zone_raw = row.rl_zone_id or original.get("zone_id")
        loc_view = None
        if row.rl_recorded is not None or lat is not None or orig_loc or zone_raw:
            loc_view = ReportLocationView(
                latitude=lat,
                longitude=lon,
                accuracy_m=acc,
                source=source,
                captured_at=cap,
                landmark=landmark,
                zone_id=UUID(zone_raw) if zone_raw else None,
            )
        entry = dependencies.lookup(s, scope, event)
        latest_job = s.execute(
            select(jobs.c.job_id, jobs.c.status)
            .filter_by(disaster_id=scope, event_id=event)
            .order_by(jobs.c.input_version.desc())
            .limit(1)
        ).first()
        state = latest_job.status if latest_job else None
        proc = "blocked" if entry and entry.status == "pending_dependency" else state
        link = current_link(s, scope, entry.root_id) if entry and entry.root_id else None
        coord_preview: dict = {}
        if actor.role == "coordinator":
            inc_zone_id = (
                s.scalar(
                    select(incident_intelligence_state.c.zone_id).filter_by(
                        disaster_id=scope, incident_id=link.incident_id
                    )
                )
                if link and link.incident_id
                else None
            )
            eff_zone_id = zone_raw or inc_zone_id
            zone_name = (
                s.scalar(
                    select(zones.c.name).filter_by(disaster_id=scope, zone_id=str(eff_zone_id))
                )
                if eff_zone_id
                else None
            )
            intel_row = (
                s.execute(
                    select(
                        report_intelligence.c.output_json,
                        report_intelligence.c.emergency_review,
                        report_intelligence.c.requires_review,
                    ).filter_by(
                        disaster_id=scope,
                        job_id=latest_job.job_id,
                        status="active",
                    )
                ).first()
                if latest_job
                else None
            )
            preview = build_report_preview(
                processing_status=state,
                active_output_json=intel_row.output_json if intel_row else None,
                emergency_review_col=intel_row.emergency_review if intel_row else None,
                requires_review_col=intel_row.requires_review if intel_row else None,
                landmark=landmark,
                has_coords=(lat is not None and lon is not None),
            )
            coord_preview = {
                "assessment_status": preview["assessment_status"],
                "summary": preview["summary"],
                "needs": preview["needs"],
                "categories": preview["categories"],
                "requires_review": preview["requires_review"],
                "emergency_review": preview["emergency_review"],
                "review_reasons": preview["review_reasons"],
                "zone_name": zone_name,
                "assessed_location_status": preview["location_status"],
            }
        return ReportDetailView(
            schema_version=1,
            event_id=UUID(row.event_id),
            disaster_id=UUID(row.disaster_id),
            text=original.get("text", ""),
            occurred_at=_parse_iso(row.occurred_at),
            captured_at=datetime.fromisoformat(row.captured_at),
            received_at=datetime.fromisoformat(row.received_at),
            affected_people=original.get("affected_people"),
            clock_suspect=bool(row.clock_suspect),
            corrects_event_id=(
                UUID(original["corrects_event_id"]) if original.get("corrects_event_id") else None
            ),
            location_status="reported" if lat is not None and lon is not None else "unavailable",
            location=loc_view,
            processing_status=proc,
            dependency_state=entry.status if entry else None,
            incident_id=UUID(link.incident_id) if link and link.incident_id else None,
            **coord_preview,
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
            if item.zone_id and not session.scalar(
                select(zones.c.zone_id).filter_by(disaster_id=scope, zone_id=str(item.zone_id))
            ):
                raise Problem(422, "invalid_zone")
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
            if loc or item.zone_id:
                session.execute(
                    report_locations.insert().values(
                        disaster_id=scope,
                        event_id=event,
                        latitude=loc.latitude if loc else None,
                        longitude=loc.longitude if loc else None,
                        accuracy_m=loc.accuracy_m if loc else None,
                        location_source=loc.source if loc else "unknown",
                        location_captured_at=(
                            loc.captured_at.isoformat() if loc and loc.captured_at else None
                        ),
                        landmark=loc.landmark if loc else None,
                        zone_id=str(item.zone_id) if item.zone_id else None,
                        recorded_at=at,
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
