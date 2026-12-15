import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from backend.integrations import PermanentFailure
from backend.persistence import v1 as db
from backend.persistence.db import database, now, stamp, write
from backend.worker import backoff, claim, complete, fail, process_one
from tests.support import PATH, change, fixture_analysis, group_path, rows


def test_restart_subprocess(engine, settings, item):
    # The submitting process exits without lifespan cleanup. A new process claims the work.
    import json

    from tests.support import TOKEN

    script = """
import os,json
from backend.main import app
from fastapi.testclient import TestClient
with TestClient(app) as client:
    login=client.post("/api/auth/login",json={"username":"demo","password":os.environ["TEST_TOKEN"]})
    response=client.post(os.environ["SOS_PATH"],json=json.loads(os.environ["SOS_INPUT"]),
        headers={"Authorization":"Bearer "+login.json()["access_token"]})
    os._exit(0 if response.status_code==202 else 1)
"""
    env = {**os.environ, "RESILINET_DB_PATH": str(settings.db_path)}
    subprocess.run(
        [sys.executable, "-c", script],
        env={**env, "TEST_TOKEN": TOKEN, "SOS_PATH": PATH, "SOS_INPUT": json.dumps(item)},
        check=True,
        timeout=30,
    )
    (job,) = rows(engine, db.jobs)
    assert job.status == "pending" and job.event_id == item["event_id"]
    subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.worker",
            "--adapter",
            "tests.support:fixture_analysis",
            "--once",
        ],
        env=env,
        check=True,
        timeout=30,
    )
    assert rows(engine, db.jobs)[0].status == "completed"
    assert rows(engine, db.analyses)[0].job_id == job.job_id


def test_expired_fence(engine, settings, accepted):
    start = now()
    first = claim(engine, settings, "old", clock=lambda: start)
    second_engine = database(settings)
    assert claim(second_engine, settings, "new") is None
    expired = start + timedelta(seconds=settings.lease_seconds)
    assert not complete(engine, first, fixture_analysis(first.item), clock=lambda: expired)
    newer = claim(second_engine, settings, "new", clock=lambda: expired)
    assert newer.job_id == first.job_id and newer.fence == first.fence + 1 and newer.attempt == 2
    assert not fail(engine, first, clock=lambda: start)
    assert not complete(engine, first, fixture_analysis(first.item), clock=lambda: start)
    valid = fixture_analysis(newer.item)
    assert complete(second_engine, newer, valid, clock=lambda: expired)
    assert not complete(
        engine, first, valid.model_copy(update={"priority": 0}), clock=lambda: expired
    )
    (analysis,) = rows(engine, db.analyses)
    assert analysis.priority == 95 and analysis.confidence == 0.2
    assert rows(engine, db.jobs)[0].worker_id == "new"


def test_expired_last_attempt(engine, settings, accepted):
    instant = now()
    for attempt in range(settings.max_attempts):
        ticket = claim(engine, settings, "crash", clock=lambda t=instant: t)
        assert ticket.attempt == attempt + 1
        instant += timedelta(seconds=settings.lease_seconds + 1)
    assert claim(engine, settings, "next", clock=lambda: instant) is None
    (job,) = rows(engine, db.jobs)
    assert job.status == "manual_review" and job.last_error_code == "lease_exhausted"
    assert len(rows(engine, db.reports)) == 1


def test_two_workers(engine, settings, accepted):
    start = Barrier(2)
    calls = []

    def analyze(snapshot):
        # Another writer can acquire the lock while analysis is running.
        with write(database(settings)):
            calls.append(snapshot.event.event_id)
        return fixture_analysis(snapshot)

    def acquire(worker):
        start.wait(timeout=5)
        return process_one(database(settings), settings, worker, analyze)

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(acquire, ["one", "two"])) == [False, True]
    assert len(calls) == 1
    assert len(rows(engine, db.analyses)) == 1
    assert len([r for r in rows(engine, db.audit) if r.action == "job.completed"]) == 1
    (job,) = rows(engine, db.jobs)
    assert job.status == "completed" and job.claim_version == 1 and job.completed_at


def test_failure_and_backoff(engine, settings, accepted):
    def unavailable(item):
        raise RuntimeError("engine offline")

    before = rows(engine, db.reports)
    assert process_one(engine, settings, "a", unavailable)
    (job,) = rows(engine, db.jobs)
    assert job.status == "retryable_failure" and job.last_error_code == "engine_failure"
    assert job.next_retry_at > job.created_at
    assert claim(engine, settings, "b") is None
    for i in range(1, 20):
        cap = min(300, 2**i)
        assert cap / 2 <= backoff(i) <= cap
    at = now() + timedelta(minutes=10)
    for i in range(2, settings.max_attempts + 1):
        ticket = claim(engine, settings, "b", clock=lambda t=at: t)
        assert ticket.attempt == i
        assert fail(engine, ticket, clock=lambda t=at: t)
        at += timedelta(minutes=10)
    assert rows(engine, db.jobs)[0].status == "manual_review"
    assert rows(engine, db.reports) == before and not rows(engine, db.analyses)


@pytest.mark.parametrize("mode", ["invalid", "permanent"])
def test_bad_output_requires_review(mode, engine, settings, accepted):
    def invalid(item):
        if mode == "permanent":
            raise PermanentFailure()
        return {**fixture_analysis(item).model_dump(), "confidence": 101}

    process_one(engine, settings, "worker", invalid)
    (job,) = rows(engine, db.jobs)
    assert job.status == "manual_review" and job.last_error_code == "invalid_analysis"
    assert not rows(engine, db.analyses) and rows(engine, db.reports)


def test_group_change_supersedes_input(engine, settings, client, item, accepted):
    old = claim(engine, settings, "w")
    result = client.put(group_path(item), json=change(str(uuid4()), create=True))
    assert result.status_code == 200
    assert not complete(engine, old, fixture_analysis(old.item))
    assert not rows(engine, db.analyses)
    fresh = claim(engine, settings, "w")
    assert fresh.item.input_version == old.item.input_version + 1
    assert complete(engine, fresh, fixture_analysis(fresh.item))
    assert rows(engine, db.assessments)[0].job_id == fresh.job_id
    assert len(rows(engine, db.reports)) == 1
    assert client.post(PATH, json=item).json()["job_id"] == old.job_id


def test_completion_atomicity(engine, settings, client, item, accepted):
    assert client.put(group_path(item), json=change(str(uuid4()), create=True)).status_code == 200
    ticket = claim(engine, settings, "worker")
    before = rows(engine, db.incidents)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER stop BEFORE INSERT ON incident_assessments "
            "BEGIN SELECT RAISE(ABORT,'injected'); END"
        )
    with pytest.raises(IntegrityError):
        complete(engine, ticket, fixture_analysis(ticket.item))
    assert not rows(engine, db.analyses) and not rows(engine, db.assessments)
    assert rows(engine, db.incidents) == before
    assert (
        next(j for j in rows(engine, db.jobs) if j.job_id == ticket.job_id).status == "processing"
    )
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER stop")
    assert complete(engine, ticket, fixture_analysis(ticket.item))
    assert len(rows(engine, db.assessments)) == len(rows(engine, db.analyses)) == 1
    assert rows(engine, db.incidents)[0].version == before[0].version + 1
    assert not complete(engine, ticket, fixture_analysis(ticket.item))


def test_retry_succeeds(engine, settings, accepted):
    first = claim(engine, settings, "w1")
    assert fail(engine, first)
    with write(engine) as s:
        s.execute(db.jobs.update().values(next_retry_at=stamp(now())))
    assert process_one(engine, settings, "w2", fixture_analysis)
    (job,) = rows(engine, db.jobs)
    assert job.status == "completed" and job.attempt_count == 2 and job.last_error_code is None
