import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

from backend.integrations import Probes
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER, DEMO_USER
from backend.persistence import v1 as db
from backend.persistence.db import now, stamp, write
from tests.support import PATH, TOKEN, change, group_path, migrate, rows


def test_startup_and_openapi(client):
    assert client.get("/api/health/live").json() == {"status": "alive"}
    details = client.get("/api/health/ready").json()
    assert details == dict(
        ready=True,
        status="degraded",
        database="ready",
        intelligence="degraded",
        routing="degraded",
        signing="degraded",
    )
    document = client.get("/openapi.json").json()
    assert len(document["paths"]) == 129
    assert "/api/disasters/{disaster_id}/intelligence/analyze" in document["paths"]
    assert "/api/disasters/{disaster_id}/simulation/run" in document["paths"]
    assert "/api/disasters/{disaster_id}/simulation/runs" in document["paths"]
    assert "/api/disasters/{disaster_id}/responders/telemetry" in document["paths"]
    assert "/api/disasters/{disaster_id}/responders/me/heartbeat" in document["paths"]
    assert "/api/disasters/{disaster_id}/missions" in document["paths"]
    assert "/api/disasters/{disaster_id}/assignments/{assignment_id}/decline" in document["paths"]
    assert "/api/health/dependencies" in document["paths"]
    post = document["paths"]["/api/disasters/{disaster_id}/sos"]["post"]
    assert {"200", "202", "409", "422", "503"} <= set(post["responses"])
    assert post["security"] == [{"HTTPBearer": []}, {}]
    assert "text" in document["components"]["schemas"]["SOS"]["required"]


def test_missing_database_and_schema(settings, item):
    with TestClient(create_app(settings)) as api:
        assert api.get("/api/health/live").status_code == 200
        response = api.get("/api/health")
        assert response.status_code == 503 and response.json()["database"] == "unavailable"
        assert str(settings.db_path) not in response.text
        assert not settings.db_path.exists()
        migrate(settings, "0001")
        response = api.get("/api/health/ready")
        assert response.status_code == 503 and response.json()["database"] == "schema_missing"
        migrate(settings)
        assert api.get("/api/health").json()["ready"]
        with api.app.state.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE jobs RENAME COLUMN job_type TO missing_column")
        assert api.get("/api/health").json()["database"] == "schema_missing"


def test_engine_outage_does_not_block(client, settings, item, engine):
    def offline():
        raise RuntimeError("secret diagnostic")

    probes = Probes(intelligence=offline, routing=offline, signing=lambda: True)
    with TestClient(
        create_app(settings, probes), headers={"Authorization": client.headers["Authorization"]}
    ) as api:
        details = api.get("/api/health")
        assert "secret diagnostic" not in details.text
        assert details.json() == dict(
            ready=True,
            database="ready",
            intelligence="degraded",
            status="degraded",
            signing="ready",
            routing="degraded",
        )
        assert api.post(PATH, json=item).status_code == 202
        assert rows(engine, db.jobs)[0].status == "pending"


def test_replay_and_conflict(client, engine, item, accepted):
    again = client.post(PATH, json=item)
    assert again.status_code == 200
    assert again.json() == {**accepted, "status": "duplicate"}
    changed = client.post(PATH, json={**item, "text": "different"})
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "conflict"
    assert [len(rows(engine, t)) for t in (db.reports, db.jobs, db.audit, db.incidents)] == [
        1,
        1,
        1,
        0,
    ]
    assert rows(engine, db.jobs)[0].job_id == accepted["job_id"]


def test_parallel_requests(client, engine, item):
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: client.post(PATH, json=item), range(4)))
    assert sorted(r.status_code for r in results) == [200, 200, 200, 202]
    assert len({r.json()["job_id"] for r in results}) == 1
    assert len(rows(engine, db.reports)) == len(rows(engine, db.jobs)) == 1


def test_job_insert_failure_rolls_back_sos(client, item, engine):
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER broken BEFORE INSERT ON jobs BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
    response = client.post(PATH, json=item)
    assert response.status_code == 503
    assert not any(rows(engine, t) for t in (db.reports, db.jobs, db.audit))


def test_commit_refusal(client, item, engine):
    # All inserts succeed. SQLite itself rejects COMMIT because the FK is deferred.
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE guard (missing TEXT REFERENCES users(user_id) DEFERRABLE INITIALLY DEFERRED)"
        )
        conn.exec_driver_sql(
            "CREATE TRIGGER refuse AFTER INSERT ON audit_events BEGIN INSERT INTO guard VALUES ('missing'); END"
        )
    attempts = []
    event.listen(client.app.state.engine, "commit", lambda conn: attempts.append(True))
    response = client.post(PATH, json=item)
    assert attempts == [True]
    assert response.status_code == 503
    assert "accepted" not in response.text
    assert not any(rows(engine, t) for t in (db.reports, db.jobs, db.audit))
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER refuse")
    assert client.post(PATH, json=item).status_code == 202


def test_lock_contention(engine, client, item):
    with write(engine):
        start = time.monotonic()
        result = client.post(PATH, json=item)
        assert time.monotonic() - start < 3
        assert result.status_code == 503 and result.json()["error"]["code"] == "database_busy"
        assert result.headers["Retry-After"] == "1"
    assert not rows(engine, db.reports)
    assert client.post(PATH, json=item).status_code == 202


def test_unknown_location_and_clock(client, engine, item):
    first = client.post(PATH, json={**item, "captured_at": "2099-01-01T01:00:00+05:30"})
    assert first.json()["clock_suspect"]
    second = client.post(
        PATH,
        json={
            **item,
            "event_id": str(uuid4()),
            "location": None,
            "captured_at": "1999-01-01T12:00:00Z",
            "occurred_at": "2000-01-01T00:00:00Z",
        },
    )
    assert second.json()["clock_suspect"]
    assert first.json()["received_at"] < second.json()["received_at"]
    saved = rows(engine, db.reports)
    assert all(r.latitude is None and r.longitude is None for r in saved)
    original = next(r for r in saved if r.event_id == item["event_id"])
    assert original.captured_at == "2099-01-01T01:00:00+05:30"
    assert (
        json.loads(original.original_json)["location"]["landmark"] == item["location"]["landmark"]
    )


@pytest.mark.parametrize(
    "invalid",
    [
        {"event_id": "x"},
        {"text": "  "},
        {"text": "x" * 4097},
        {"schema_version": 2},
        {"schema_version": True},
        {"captured_at": "2026-01-01T12:00:00"},
        {"captured_at": 12},
        {"captured_at": "1732019000"},
        {"location": {"captured_at": 1234}},
        {"affected_people": -1},
        {"location": {"latitude": 91, "longitude": 0}},
        {"location": {"longitude": 1}},
        {"location": {"latitude": 0, "longitude": -181}},
        {"location": {"accuracy_m": -1}},
        {"user_id": DEMO_USER},
    ],
)
def test_strict_input(client, item, invalid, engine):
    response = client.post(PATH, json={**item, **invalid})
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"
    assert not rows(engine, db.reports)


def test_limits_and_cors(client, item, settings):
    assert client.post(PATH, json=[item, item]).status_code == 422
    too_big = client.post(PATH, content=b"x" * (settings.body_bytes + 1))
    assert too_big.status_code == 413 and too_big.json()["error"]["code"] == "body_too_large"
    for origin, allowed in [("https://example.invalid", False), ("http://localhost:5173", True)]:
        result = client.get("/api/health/live", headers={"Origin": origin})
        assert ("access-control-allow-origin" in result.headers) == allowed
    assert client.get(PATH).json()["error"]["code"] == "method_not_allowed"


def test_slow_body_deadline(settings):
    import asyncio

    from backend.http import Limits

    sent = []

    async def stalled():
        await asyncio.sleep(5)

    async def send(message):
        sent.append(message)

    async def unreachable(*args):
        pytest.fail("Request body was never ready")

    limits = Limits(unreachable, settings.model_copy(update={"request_seconds": 0.1}))
    asyncio.run(limits({"type": "http"}, stalled, send))
    assert sent[0]["status"] == 504 and b"request_timeout" in sent[1]["body"]


def test_authorization_and_scope(client, engine, item, accepted):
    other = str(uuid4())
    assert (
        client.post(PATH, json=item, headers={"Authorization": "Bearer bogus"}).status_code == 401
    )
    with write(engine) as s:
        s.execute(
            db.disasters.insert().values(
                disaster_id=other, name="B", status="active", updated_at=stamp(now())
            )
        )
        s.execute(db.memberships.update().values(role="reporter"))
    assert client.post(PATH.replace(DEMO_DISASTER, other), json=item).status_code == 403
    assert client.put(group_path(item), json=change(str(uuid4()), create=True)).status_code == 403
    with write(engine) as s:
        s.execute(
            db.memberships.insert().values(
                disaster_id=other, user_id=DEMO_USER, role="operator", status="active"
            )
        )
    with pytest.raises(IntegrityError, match="FOREIGN KEY"), write(engine) as s:
        s.execute(
            db.jobs.insert().values(**{**rows(engine, db.jobs)[0]._asdict(), "disaster_id": other})
        )
    assert (
        client.put(group_path(item).replace(DEMO_DISASTER, other), json=change()).status_code == 404
    )
    assert client.post(PATH.replace(DEMO_DISASTER, other), json=item).status_code == 202
    assert {r.disaster_id for r in rows(engine, db.jobs)} == {DEMO_DISASTER, other}
    with write(engine) as s:
        s.execute(db.users.update().values(status="inactive"))
    assert client.post(PATH, json=item).status_code == 401


def test_grouping_correction(client, engine, item, accepted):
    second = {**item, "event_id": str(uuid4())}
    assert client.post(PATH, json=second).status_code == 202
    group = str(uuid4())
    first = change(group, create=True)
    assert client.put(group_path(item), json=first).json()["version"] == 1
    assert client.put(group_path(second), json=change(group)).status_code == 200
    stale = client.put(group_path(item), json=change())
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_version"
    assert client.put(group_path(item), json=change(version=1)).json()["incident_id"] is None
    assert client.put(group_path(item), json=first).json()["version"] == 1
    assert [len(rows(engine, t)) for t in (db.links, db.incidents, db.reports)] == [3, 1, 2]
    assert [json.loads(r.original_json)["affected_people"] for r in rows(engine, db.reports)] == [
        3,
        3,
    ]


def test_no_sensitive_logs(client, engine, item, caplog, settings):
    from backend.worker import process_one

    result = client.post(PATH, json=item)
    assert result.status_code == 202

    def broken(snapshot):
        raise RuntimeError("private-key-marker password-marker " + snapshot.event.text)

    process_one(engine, settings, "w", broken)
    invalid = client.post(PATH, json={**item, "text": ["secret-marker"]})
    assert invalid.status_code == 422
    captured = caplog.text + invalid.text + result.text + str(rows(engine, db.jobs))
    for secret in [
        TOKEN,
        item["text"],
        item["location"]["landmark"],
        "secret-marker",
        "private-key-marker",
        "password-marker",
        str(settings.db_path),
    ]:
        assert secret not in captured
    logs = [json.loads(r.message) for r in caplog.records if r.name == "resilinet"]
    assert any(
        log["entity_id"] == item["event_id"]
        and UUID(log["correlation_id"]) == UUID(result.headers["x-correlation-id"])
        for log in logs
    )
