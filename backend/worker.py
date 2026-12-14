"""Run as a separate process with a trusted, locally installed analysis adapter."""

import argparse
import random
import time
from dataclasses import dataclass
from datetime import timedelta
from importlib import import_module
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Engine, and_, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from backend import dependencies
from backend.config import Settings
from backend.integrations import AnalysisInput, Analyzer, PermanentFailure
from backend.logs import record
from backend.persistence.db import database, now, stamp, write
from backend.persistence.v1 import analyses, assessments, incidents, jobs, reports
from backend.persistence.v4 import events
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


def backoff(attempt: int) -> float:
    seconds = min(300, 2 ** min(9, attempt))
    return random.uniform(seconds / 2, seconds)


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
    # Never hold a connection while the engine runs.
    item = AnalysisInput(
        UUID(job.disaster_id), job.input_version, SOS.model_validate_json(original)
    )
    return Claim(
        job.disaster_id, job.job_id, worker_id, fence, item, job.attempt_count + 1, job.max_attempts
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


def fail(engine: Engine, ticket: Claim, *, permanent=False, clock=now) -> bool:
    terminal = permanent or ticket.attempt >= ticket.maximum
    with write(engine) as session:
        instant = clock()
        changed = session.execute(
            update(jobs)
            .where(owned(ticket, stamp(instant)))
            .values(
                status="manual_review" if terminal else "retryable_failure",
                lease_until=None,
                last_error_code="invalid_analysis" if permanent else "engine_failure",
                next_retry_at=stamp(instant + timedelta(seconds=backoff(ticket.attempt))),
            )
        )
        if changed.rowcount != 1:
            return False
        trace(
            session, ticket.scope, "job.review" if terminal else "job.retry", ticket.job_id, uuid4()
        )
    return True


def complete(engine: Engine, ticket: Claim, output: Assessment, *, clock=now) -> bool:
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
        if (
            link
            and link.incident_id
            and session.scalar(
                select(incidents.c.status).filter_by(
                    disaster_id=scope, incident_id=link.incident_id
                )
            )
            == "open"
        ):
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
        trace(session, scope, "job.completed", ticket.job_id, correlation)
    record("job.completed", correlation, disaster_id=scope, entity_id=ticket.job_id)
    return True


def process_one(engine: Engine, settings: Settings, worker_id: str, analyzer: Analyzer) -> bool:
    ticket = claim(engine, settings, worker_id)
    if not ticket:
        return False
    try:
        result = Assessment.model_validate(analyzer(ticket.item))
    except (PermanentFailure, ValidationError):
        fail(engine, ticket, permanent=True)
    except Exception:
        # Exception strings may contain the original SOS. Retain only a fixed code.
        fail(engine, ticket)
    else:
        complete(engine, ticket, result)
    return True


def run(settings: Settings, analyzer: Analyzer, *, once=False):
    engine = database(settings)
    worker = str(uuid4())
    while True:
        try:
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
    run(Settings(), adapter, once=args.once)
