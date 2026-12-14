"""Run as a separate process with a trusted, locally installed analysis adapter."""

import argparse
import json
import random
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib import import_module
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Engine, and_, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from backend import dependencies
from backend.config import Settings
from backend.engine_adapter import AnalysisSnapshot, PeerObservation, ZoneContext
from backend.integrations import (
    AnalysisInput,
    Analyzer,
    EngineBusyError,
    EngineTimeoutError,
    EngineUnavailableError,
    PermanentFailure,
)
from backend.logs import record
from backend.persistence.db import database, now, stamp, worker_heartbeat, write
from backend.persistence.v1 import analyses, assessments, incidents, jobs, links, reports
from backend.persistence.v2 import assignments, inventory
from backend.persistence.v4 import events, transitions
from backend.persistence.v5 import (
    incident_intelligence_state,
    report_intelligence,
    zone_telemetry,
)
from backend.persistence.v6 import assignment_item_custody
from backend.persistence.v9 import report_locations
from backend.schemas import SOS, Assessment
from backend.service import current_link, trace

due = jobs.c.status.in_(["pending", "retryable_failure"])


@dataclass(frozen=True)
class Claim:
    scope: str
    job_id: str
    worker_id: str
    fence: int
    item: AnalysisInput
    attempt: int
    maximum: int
    snapshot: AnalysisSnapshot | None = None


def backoff(attempt: int) -> float:
    seconds = min(300, 2 ** min(9, attempt))
    return random.uniform(seconds / 2, seconds)


def _source_key(scope: str, user_id: str, event_id: str) -> str:
    from uuid import uuid5

    guest_marker = str(uuid5(UUID(scope), "guest-reports"))
    return f"guest:{event_id}" if user_id == guest_marker else user_id


def _load_snapshot(
    session, scope: str, job_event: str, input_version: int, sos: SOS, instant: datetime
):
    rep = session.execute(
        select(
            reports,
            report_locations.c.latitude.label("rl_lat"),
            report_locations.c.longitude.label("rl_lon"),
            report_locations.c.accuracy_m.label("rl_acc"),
            report_locations.c.location_source.label("rl_source"),
            report_locations.c.location_captured_at.label("rl_cap"),
            report_locations.c.landmark.label("rl_landmark"),
            report_locations.c.zone_id.label("rl_zone_id"),
        )
        .select_from(
            reports.outerjoin(
                report_locations,
                (report_locations.c.disaster_id == reports.c.disaster_id)
                & (report_locations.c.event_id == reports.c.event_id),
            )
        )
        .where(reports.c.disaster_id == scope, reports.c.event_id == job_event)
    ).first()
    entry = dependencies.lookup(session, scope, job_event)
    root_event = entry.root_id if entry and entry.root_id else job_event
    link = current_link(session, scope, root_event)
    inc_id = link.incident_id if link and link.incident_id else None
    inc_version = 0
    ev_revision = 0
    zone_id = None
    if inc_id:
        inc_version = (
            session.scalar(
                select(incidents.c.version).filter_by(disaster_id=scope, incident_id=inc_id)
            )
            or 0
        )
        state = session.execute(
            select(incident_intelligence_state).filter_by(disaster_id=scope, incident_id=inc_id)
        ).first()
        if state:
            ev_revision = state.evidence_revision
            zone_id = state.zone_id
    if not zone_id:
        if rep and rep.rl_zone_id:
            zone_id = rep.rl_zone_id
        elif sos.zone_id:
            zone_id = str(sos.zone_id)

    # Load up to 20 ready peer observations for evidence fusion and grouping comparisons.
    latest_links = {}
    for lk in session.execute(
        select(links.c.event_id, links.c.incident_id)
        .filter_by(disaster_id=scope)
        .order_by(links.c.event_id, links.c.version)
    ).all():
        latest_links[lk.event_id] = lk.incident_id

    peer_rows = session.execute(
        select(
            reports.c.event_id,
            reports.c.user_id,
            reports.c.original_json,
            reports.c.captured_at,
            reports.c.latitude,
            reports.c.longitude,
            report_locations.c.latitude.label("rl_lat"),
            report_locations.c.longitude.label("rl_lon"),
            report_locations.c.location_source.label("rl_source"),
            report_locations.c.landmark.label("rl_landmark"),
        )
        .select_from(
            reports.join(
                events, (events.c.disaster_id == scope) & (events.c.event_id == reports.c.event_id)
            ).outerjoin(
                report_locations,
                (report_locations.c.disaster_id == reports.c.disaster_id)
                & (report_locations.c.event_id == reports.c.event_id),
            )
        )
        .where(
            reports.c.disaster_id == scope,
            reports.c.event_id != job_event,
            events.c.status == "ready",
        )
        .order_by(reports.c.received_at.desc())
        .limit(20)
    ).all()
    peers = []
    for p in peer_rows:
        p_sos = SOS.model_validate_json(p.original_json)
        p_lat = p.rl_lat if p.rl_lat is not None else p.latitude
        p_lon = p.rl_lon if p.rl_lon is not None else p.longitude
        p_landmark = (
            p.rl_landmark
            if p.rl_landmark is not None
            else (p_sos.location.landmark if p_sos.location else None)
        )
        p_src = p.rl_source or (p_sos.location.source if p_sos.location else None)
        peers.append(
            PeerObservation(
                event_id=UUID(p.event_id),
                text=p_sos.text,
                locale="en-IN",
                observed_at=datetime.fromisoformat(p.captured_at).astimezone(UTC),
                source_key=_source_key(scope, p.user_id, p.event_id),
                supports_claim=True,
                incident_id=UUID(latest_links[p.event_id])
                if latest_links.get(p.event_id)
                else None,
                coordinates=(p_lat, p_lon) if p_lat is not None and p_lon is not None else None,
                affected_people=p_sos.affected_people,
                landmark=p_landmark,
                location_source=p_src,
            )
        )

    zone_ctx = None
    tel = None
    if zone_id:
        tel = session.execute(
            select(zone_telemetry).filter_by(disaster_id=scope, zone_id=zone_id)
        ).first()
    else:
        all_tel = session.execute(
            select(zone_telemetry).filter_by(disaster_id=scope).limit(2)
        ).all()
        if len(all_tel) == 1:
            tel = all_tel[0]
    if tel:
        zone_ctx = ZoneContext(
            zone_id=UUID(tel.zone_id),
            population_estimate=tel.population_estimate,
            hazard_severity=tel.hazard_severity,
            connectivity_estimate=tel.connectivity_estimate,
            connectivity_status=tel.connectivity_status,
            report_count=sum(
                1 for p in peers if p.incident_id == (UUID(inc_id) if inc_id else None)
            )
            + 1,
        )

    requested_units = None
    fulfilled_units = None
    if inc_id:
        phase = session.execute(
            select(transitions.c.needs_json)
            .filter_by(disaster_id=scope, incident_id=inc_id)
            .order_by(transitions.c.version.desc())
            .limit(1)
        ).first()
        if phase:
            needs = json.loads(phase.needs_json)
            # Arpit's priority context takes one quantity. Different resources
            # cannot be added, and field observations alone do not retire demand.
            if len(needs) == 1:
                need = needs[0]
                requested_units = need["quantity"]
                fulfilled_units = session.scalar(
                    select(func.coalesce(func.sum(assignment_item_custody.c.delivered_qty), 0))
                    .select_from(assignment_item_custody)
                    .join(
                        assignments,
                        (assignments.c.disaster_id == scope)
                        & (assignments.c.assignment_id == assignment_item_custody.c.assignment_id),
                    )
                    .join(
                        inventory,
                        (inventory.c.disaster_id == scope)
                        & (inventory.c.stock_id == assignment_item_custody.c.stock_id),
                    )
                    .where(
                        assignment_item_custody.c.disaster_id == scope,
                        assignments.c.incident_id == inc_id,
                        inventory.c.resource_id == need["resource_id"],
                    )
                )

    rep_lat = rep.rl_lat if rep and rep.rl_lat is not None else (rep.latitude if rep else None)
    rep_lon = rep.rl_lon if rep and rep.rl_lon is not None else (rep.longitude if rep else None)
    rep_acc = rep.rl_acc if rep and rep.rl_acc is not None else (rep.accuracy_m if rep else None)
    rep_src = (rep.rl_source if rep and rep.rl_source else None) or (
        sos.location.source if sos.location else None
    )
    rep_loc_cap = (
        datetime.fromisoformat(rep.rl_cap)
        if rep and rep.rl_cap
        else (sos.location.captured_at if sos.location else None)
    )
    rep_landmark = (rep.rl_landmark if rep and rep.rl_landmark else None) or (
        sos.location.landmark if sos.location else None
    )
    return AnalysisSnapshot(
        disaster_id=UUID(scope),
        event_id=UUID(job_event),
        input_version=input_version,
        incident_id=UUID(inc_id) if inc_id else None,
        incident_version=inc_version,
        evidence_revision=ev_revision,
        as_of=instant.astimezone(UTC),
        source_key=_source_key(scope, rep.user_id, job_event),
        coordinates=(rep_lat, rep_lon) if rep_lat is not None and rep_lon is not None else None,
        peers=tuple(peers),
        zone=zone_ctx,
        requested_units=requested_units,
        fulfilled_units=fulfilled_units,
        location_source=rep_src,
        location_accuracy_m=rep_acc,
        location_captured_at=rep_loc_cap,
        landmark=rep_landmark,
        location_verified=False,
    )


def claim(engine: Engine, settings: Settings, worker_id: str, *, clock=now) -> Claim | None:
    with write(engine) as session:
        instant = clock()
        at = stamp(instant)
        dependencies.drain(session, at)
        expired = and_(jobs.c.status == "processing", jobs.c.lease_until <= at)
        # A crash during the final attempt must not strand a lease forever.
        session.execute(
            update(jobs)
            .where(expired, jobs.c.attempt_count >= jobs.c.max_attempts)
            .values(status="manual_review", lease_until=None, last_error_code="lease_exhausted")
        )
        active = session.scalar(
            select(func.count())
            .select_from(jobs)
            .where(jobs.c.status == "processing", jobs.c.lease_until > at)
        )
        if active >= settings.worker_concurrency:
            return None
        eligible = or_(and_(due, jobs.c.next_retry_at <= at), expired)
        job = session.execute(
            select(jobs)
            .join(
                events,
                and_(
                    jobs.c.disaster_id == events.c.disaster_id, jobs.c.event_id == events.c.event_id
                ),
            )
            .where(eligible, jobs.c.attempt_count < jobs.c.max_attempts, events.c.status == "ready")
            .order_by(jobs.c.next_retry_at, jobs.c.created_at, jobs.c.job_id)
            .limit(1)
        ).first()
        if job is None:
            return None
        fence = job.claim_version + 1
        session.execute(
            update(jobs)
            .where(jobs.c.disaster_id == job.disaster_id, jobs.c.job_id == job.job_id)
            .values(
                status="processing",
                worker_id=worker_id,
                claim_version=fence,
                attempt_count=job.attempt_count + 1,
                lease_until=stamp(instant + timedelta(seconds=settings.lease_seconds)),
            )
        )
        original = session.execute(
            select(reports.c.original_json).filter_by(
                disaster_id=job.disaster_id, event_id=job.event_id
            )
        ).scalar_one()
        sos = SOS.model_validate_json(original)
        snapshot = _load_snapshot(
            session, job.disaster_id, job.event_id, job.input_version, sos, instant
        )
    # Never hold a connection while the engine runs.
    item = AnalysisInput(UUID(job.disaster_id), job.input_version, sos)
    return Claim(
        job.disaster_id,
        job.job_id,
        worker_id,
        fence,
        item,
        job.attempt_count + 1,
        job.max_attempts,
        snapshot=snapshot,
    )


def owned(ticket: Claim, at: str):
    return and_(
        jobs.c.disaster_id == ticket.scope,
        jobs.c.job_id == ticket.job_id,
        jobs.c.event_id == str(ticket.item.event.event_id),
        jobs.c.input_version == ticket.item.input_version,
        jobs.c.status == "processing",
        jobs.c.worker_id == ticket.worker_id,
        jobs.c.claim_version == ticket.fence,
        jobs.c.lease_until > at,
    )


def fail(
    engine: Engine,
    ticket: Claim,
    *,
    permanent=False,
    error_code: str | None = None,
    clock=now,
) -> bool:
    terminal = permanent or ticket.attempt >= ticket.maximum
    code = error_code or ("invalid_analysis" if permanent else "engine_failure")
    with write(engine) as session:
        instant = clock()
        changed = session.execute(
            update(jobs)
            .where(owned(ticket, stamp(instant)))
            .values(
                status="manual_review" if terminal else "retryable_failure",
                lease_until=None,
                last_error_code=code,
                next_retry_at=stamp(instant + timedelta(seconds=backoff(ticket.attempt))),
            )
        )
        if changed.rowcount != 1:
            return False
        trace(
            session, ticket.scope, "job.review" if terminal else "job.retry", ticket.job_id, uuid4()
        )
    return True


def complete(engine: Engine, ticket: Claim, output: Assessment, *, clock=now, rich=None) -> bool:
    scope, event = ticket.scope, str(ticket.item.event.event_id)
    correlation = uuid4()
    with write(engine) as session:
        instant = stamp(clock())
        link = current_link(session, scope, event)
        if dependencies.lookup(session, scope, event).status != "ready":
            return False
        if (link.version if link else 0) + 1 != ticket.item.input_version:
            return False
        changed = session.execute(
            update(jobs)
            .where(owned(ticket, instant))
            .values(
                status="completed", completed_at=instant, lease_until=None, last_error_code=None
            )
        )
        if changed.rowcount != 1:
            return False
        session.execute(
            analyses.insert().values(
                disaster_id=scope,
                job_id=ticket.job_id,
                result_json=output.model_dump_json(),
                processed_at=instant,
                confidence=output.confidence,
                priority=output.priority,
            )
        )

        entry = dependencies.lookup(session, scope, event)
        root_event = entry.root_id if entry and entry.root_id else event
        root_link = link if root_event == event else current_link(session, scope, root_event)
        target_inc = root_link.incident_id if root_link else None
        inc_row = (
            session.execute(
                select(incidents).filter_by(disaster_id=scope, incident_id=target_inc)
            ).first()
            if target_inc
            else None
        )
        cur_state = (
            session.execute(
                select(incident_intelligence_state).filter_by(
                    disaster_id=scope, incident_id=target_inc
                )
            ).first()
            if target_inc
            else None
        )
        obsolete = False
        if target_inc:
            if not inc_row or inc_row.status != "open":
                obsolete = True
            elif ticket.snapshot:
                if inc_row.version > ticket.snapshot.incident_version:
                    obsolete = True
                if cur_state and cur_state.evidence_revision > ticket.snapshot.evidence_revision:
                    obsolete = True

        if rich is not None:
            session.execute(
                report_intelligence.insert().values(
                    disaster_id=scope,
                    job_id=ticket.job_id,
                    event_id=event,
                    incident_id=target_inc,
                    input_version=ticket.item.input_version,
                    incident_version=inc_row.version if inc_row else 0,
                    evidence_revision=cur_state.evidence_revision if cur_state else 0,
                    result_schema_version=1,
                    snapshot_fingerprint=rich.snapshot_fingerprint,
                    nlp_version=rich.nlp_version,
                    evidence_version=rich.evidence_version,
                    priority_version=rich.priority_version,
                    urgency_score=rich.urgency_score,
                    confidence_score=rich.confidence_score,
                    priority_score=rich.priority_score,
                    score_min=rich.score_min,
                    score_max=rich.score_max,
                    people_estimate=rich.people_estimate,
                    emergency_review=int(rich.emergency_review),
                    requires_review=int(rich.requires_review),
                    proposed_group_id=str(rich.proposed_group_id)
                    if rich.proposed_group_id
                    else None,
                    status="superseded" if obsolete else "active",
                    output_json=rich.model_dump_json(),
                    computed_at=instant,
                )
            )

        if link and link.incident_id and inc_row and inc_row.status == "open" and not obsolete:
            # This assessment records the contribution of this report, never a synthesized total.
            version = session.execute(
                update(incidents)
                .where(
                    incidents.c.disaster_id == scope,
                    incidents.c.incident_id == link.incident_id,
                    incidents.c.status == "open",
                )
                .values(version=incidents.c.version + 1, updated_at=instant)
                .returning(incidents.c.version)
            ).scalar_one()
            session.execute(
                assessments.insert().values(
                    disaster_id=scope,
                    incident_id=link.incident_id,
                    assessment_id=str(uuid4()),
                    version=version,
                    job_id=ticket.job_id,
                    processed_at=instant,
                )
            )

        if (
            rich is not None
            and target_inc
            and inc_row
            and inc_row.status == "open"
            and not obsolete
        ):
            new_inc_ver = session.scalar(
                select(incidents.c.version).filter_by(disaster_id=scope, incident_id=target_inc)
            )
            session.execute(
                update(report_intelligence)
                .where(
                    report_intelligence.c.disaster_id == scope,
                    report_intelligence.c.incident_id == target_inc,
                    report_intelligence.c.job_id != ticket.job_id,
                    report_intelligence.c.status == "active",
                )
                .values(status="superseded")
            )
            zone_id = (
                str(ticket.snapshot.zone.zone_id)
                if ticket.snapshot and ticket.snapshot.zone
                else None
            )
            if cur_state and cur_state.override_id is not None:
                # Active human override cannot be overwritten silently; surface stale flag for review.
                session.execute(
                    update(incident_intelligence_state)
                    .filter_by(disaster_id=scope, incident_id=target_inc)
                    .values(
                        incident_version=new_inc_ver,
                        active_job_id=ticket.job_id,
                        active_fence=ticket.fence,
                        active_snapshot_fingerprint=rich.snapshot_fingerprint,
                        override_stale=1,
                        requires_review=1,
                        updated_at=instant,
                    )
                )
            elif cur_state:
                session.execute(
                    update(incident_intelligence_state)
                    .filter_by(disaster_id=scope, incident_id=target_inc)
                    .values(
                        zone_id=zone_id or cur_state.zone_id,
                        incident_version=new_inc_ver,
                        evidence_revision=cur_state.evidence_revision + 1,
                        active_job_id=ticket.job_id,
                        active_fence=ticket.fence,
                        active_snapshot_fingerprint=rich.snapshot_fingerprint,
                        urgency_score=rich.urgency_score,
                        confidence_score=rich.confidence_score,
                        priority_score=rich.priority_score,
                        people_estimate=rich.people_estimate,
                        emergency_review=int(rich.emergency_review),
                        requires_review=int(rich.requires_review),
                        stale=0,
                        assessment_json=rich.model_dump_json(),
                        updated_at=instant,
                    )
                )
            else:
                session.execute(
                    incident_intelligence_state.insert().values(
                        disaster_id=scope,
                        incident_id=target_inc,
                        zone_id=zone_id,
                        incident_version=new_inc_ver,
                        evidence_revision=1,
                        active_job_id=ticket.job_id,
                        active_fence=ticket.fence,
                        active_snapshot_fingerprint=rich.snapshot_fingerprint,
                        urgency_score=rich.urgency_score,
                        confidence_score=rich.confidence_score,
                        priority_score=rich.priority_score,
                        people_estimate=rich.people_estimate,
                        emergency_review=int(rich.emergency_review),
                        requires_review=int(rich.requires_review),
                        stale=0,
                        assessment_json=rich.model_dump_json(),
                        override_id=None,
                        override_stale=0,
                        updated_at=instant,
                    )
                )
        trace(
            session,
            scope,
            "job.superseded" if obsolete else "job.completed",
            ticket.job_id,
            correlation,
        )
    record("job.completed", correlation, disaster_id=scope, entity_id=ticket.job_id)
    return True


def process_one(engine: Engine, settings: Settings, worker_id: str, analyzer: Analyzer) -> bool:
    ticket = claim(engine, settings, worker_id)
    if not ticket:
        return False
    try:
        if getattr(analyzer, "accepts_snapshot", False):
            rich = analyzer.analyze_snapshot(ticket.item, ticket.snapshot)
            result = rich.to_assessment()
        else:
            rich = None
            result = Assessment.model_validate(analyzer(ticket.item))
    except (PermanentFailure, ValidationError):
        fail(engine, ticket, permanent=True)
    except EngineTimeoutError:
        fail(engine, ticket, error_code="engine_timeout")
    except EngineUnavailableError:
        fail(engine, ticket, error_code="engine_unavailable")
    except EngineBusyError:
        fail(engine, ticket, error_code="engine_busy")
    except Exception:
        # Exception strings may contain the original SOS. Retain only a fixed code.
        fail(engine, ticket)
    else:
        complete(engine, ticket, result, rich=rich)
    return True


def run(settings: Settings, analyzer: Analyzer, *, once=False):
    engine = database(settings)
    worker = str(uuid4())
    next_beat = 0
    while True:
        try:
            if not once and time.monotonic() >= next_beat:
                worker_heartbeat(engine, "analysis")
                next_beat = time.monotonic() + 10
            worked = process_one(engine, settings, worker, analyzer)
        except (SQLAlchemyError, OSError):
            record("worker.storage_error", uuid4())
            if once:
                raise SystemExit(1) from None
            worked = False  # A transaction failure leaves the lease recoverable.
        if once:
            return
        if not worked:
            time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", required=True, help="trusted module:callable")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    module, name = args.adapter.split(":", 1)
    adapter = getattr(import_module(module), name)
    if not callable(adapter):
        parser.error("An analysis callable is required")
    settings = Settings()
    if args.adapter == "backend.engine_adapter:analyze":
        from backend.engine_adapter import ArpitIntelligenceAdapter

        adapter = ArpitIntelligenceAdapter(settings)
    run(settings, adapter, once=args.once)
