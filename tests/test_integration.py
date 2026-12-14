"""Cross-module checks against the real exercise seed, engines and SQLite."""

import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.exercise import BASE, D, command, prepare, uid
from backend.main import create_app
from backend.persistence.db import write
from tests.support import login_as, migrate

DASH = "/api/dashboard?disaster_id=" + D
RECON = BASE + "/reconciliation"


@pytest.fixture
def exercise(settings, tmp_path):
    settings = settings.model_copy(update={"signing_key_dir": tmp_path / "keys"})
    migrate(settings)
    password, other = secrets.token_hex(32), secrets.token_hex(32)
    engine = prepare(settings, password, other)
    with TestClient(create_app(settings)) as c:
        assert c.get(DASH).status_code == 401
        field = login_as(c, "field", other)
        c.headers.update(login_as(c, "demo", password))
        yield c, field, engine


def test_snapshot(exercise):
    c, field, engine = exercise
    for url in (DASH, RECON, "/api/zones?disaster_id=" + D, "/api/inventory?disaster_id=" + D):
        assert c.get(url, headers=field).status_code == 403
        assert c.get(url.replace(D, str(uuid4()))).status_code == 403
    for query in ("&limit=51", "&offset=-1", "&sort=invalid"):
        assert c.get(DASH + query).status_code == 422
    data = c.get(DASH)
    assert data.status_code == 200, data.text
    body = data.json()
    assert body["counts"]["reports"] == 3 and body["counts"]["incidents"] == 1
    assert body["incidents"][0]["reports"] == 3 and body["counts"]["high_priority"] == 1
    assert body["counts"]["silent_candidates"] >= 1 and len(body["zones"]) == 3
    assert body["jobs"]["completed"] == 3
    assert body["demand"][0]["confirmed"] == 60
    assert body["inventory"][0]["available"] == 40
    assert len(c.get(DASH + "&limit=1").json()["reports"]) == 1
    for section in ("incidents", "inventory", "zones"):
        assert c.get(f"/api/{section}?disaster_id={D}").json() == body[section]
    assert c.get(f"/api/hazards?disaster_id={D}").json() == []
    assert c.get(f"/api/routes/{uuid4()}?disaster_id={D}").status_code == 404
    assert "stranded" not in data.text and "original_json" not in data.text
    assert c.get(RECON).json()["total"] == 0
    with write(engine) as s:
        s.execute(text("update inventory set on_hand=41"))
    issues = c.get(RECON).json()
    assert {x["code"] for x in issues["discrepancies"]} == {"ledger", "lot_balance"}
    assert c.get(DASH).json()["inventory"][0]["on_hand"] == 41


def test_late_zone_assessment(exercise, monkeypatch):
    from backend import assessments

    c, _, engine = exercise
    actual = assessments.assess_zones_adapter

    def racing(*args, **kwargs):
        result = actual(*args, **kwargs)
        with write(engine) as s:
            s.execute(text("update zone_telemetry set evidence_revision=evidence_revision+1"))
        return result

    monkeypatch.setattr(assessments, "assess_zones_adapter", racing)
    assert c.post(BASE + "/zones/assess", json={"schema_version": 1}).status_code == 409
    with engine.connect() as con:
        assert con.scalar(text("select count(*) from zone_assessments")) == 3


def test_twenty_competing_allocations(exercise):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    c, _, engine = exercise
    ready = Barrier(20)

    def compete(_):
        ready.wait(timeout=15)
        return c.post(
            BASE + "/allocations/reserve",
            json={
                "schema_version": 1,
                "request_id": str(uuid4()),
                "incident_id": uid("willow-incident"),
                "volunteer_id": uid("field"),
                "items": [
                    {
                        "warehouse_id": uid("depot"),
                        "resource_id": uid("water"),
                        "unit": "piece",
                        "quantity": 10,
                    }
                ],
            },
        )

    with ThreadPoolExecutor(20) as pool:
        responses = list(pool.map(compete, range(20)))
    codes = [r.status_code for r in responses]
    assert codes.count(200) == 4 and set(codes) <= {200, 409, 503}, codes
    assert all(
        r.status_code != 503 or r.json()["error"]["code"] == "database_busy" for r in responses
    )
    assert c.get(DASH).json()["inventory"][0]["reserved"] == 40
    with engine.connect() as con:
        assert con.scalar(text("select sum(delta_reserved) from stock_ledger")) == 40
    assert c.get(RECON).json()["total"] == 0


def test_competing_transitions(exercise):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    c, _, engine = exercise
    url = BASE + f"/incidents/{uid('willow-incident')}/state"
    version = c.get(url).json()["version"]
    ready = Barrier(2)

    def decide(target):
        ready.wait(timeout=10)
        return c.put(url, json=dict(**command(version), state=target, reason="assessment"))

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(decide, ["assessing_needs", "manual_review"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert c.get(url).json()["version"] == version + 1
    assert c.get(RECON).json()["total"] == 0


def test_execution(exercise):
    c, field, engine = exercise
    pid = str(uuid4())
    plan = c.post(
        "/api/allocate?disaster_id=" + D,
        json=dict(schema_version=1, plan_id=pid, warehouse_id=uid("depot")),
    )
    assert plan.status_code == 200, plan.text
    assert plan.json()["items"][0]["quantity"] == 40
    assert c.get(DASH).json()["inventory"][0]["reserved"] == 0
    approve = c.post(BASE + f"/plans/{pid}/approve", json=command(1))
    assert approve.status_code == 200, approve.text
    assert c.get(DASH).json()["inventory"][0]["reserved"] == 0
    execute = c.post(
        BASE + f"/plans/{pid}/execute", json=dict(**command(2), volunteer_id=uid("field"))
    )
    assert execute.status_code == 200, execute.text
    aid = execute.json()["assignment_ids"][0]
    assert c.get(DASH).json()["inventory"][0]["reserved"] == 40
    pickup = c.post(BASE + f"/assignments/{aid}/pickup", json=command(1), headers=field)
    assert pickup.status_code == 200, pickup.text
    from backend.persistence.db import now, stamp

    post = dict(
        schema_version=1,
        assignment_id=aid,
        event_id=str(uuid4()),
        expected_version=2,
        captured_at=stamp(now()),
        items=[dict(resource_id=uid("water"), unit="piece", quantity=25)],
    )
    response = c.post("/api/deliveries?disaster_id=" + D, json=post, headers=field)
    assert response.status_code == 200, response.text
    body = c.get(DASH).json()
    demand = c.get(BASE + "/allocation-snapshot").json()["confirmed_demand"][0]
    assert demand["fulfilled_quantity"] == 25 and demand["in_transit_quantity"] == 15
    assert body["signatures"] == {"signature_pending": 1}
    assert body["counts"]["partial"] == 1 and body["inventory"][0]["in_transit"] == 15
    assert body["demand"][0]["outstanding"] == 35 and body["demand"][0]["uncommitted"] == 20
    assert c.post(BASE + "/receipts/process").status_code == 200
    check = c.get(RECON).json()
    assert check["total"] == 0 and check["checked_receipts"] == 1, check

    # A reanalysis uses validated deliveries only, in the requested resource's unit.
    from sqlalchemy import select

    from backend.persistence.v1 import reports
    from backend.schemas import SOS
    from backend.security import reading
    from backend.worker import _load_snapshot

    with reading(engine) as session:
        raw = session.execute(select(reports).filter_by(disaster_id=D)).first()
        report = SOS.model_validate_json(raw.original_json)
        inputs = _load_snapshot(session, D, raw.event_id, 2, report, now())
        assert (inputs.requested_units, inputs.fulfilled_units) == (60, 25)
    with write(engine) as session:
        session.execute(text("update signing_key_metadata set public_key_b64=:k"), {"k": "A" * 43})
    result = c.get(RECON).json()
    assert {i["code"] for i in result["discrepancies"]} == {"key_registry", "receipt_trust"}


def test_lease_and_orphan_checks(exercise):
    c, _, engine = exercise
    from datetime import timedelta

    from backend.config import Settings
    from backend.persistence.db import now, stamp
    from backend.worker import claim

    r = c.post(
        "/api/sos?disaster_id=" + D,
        json={
            "event_id": str(uuid4()),
            "text": "Exercise pending lease",
            "captured_at": stamp(now()),
            "schema_version": 1,
        },
    )
    assert r.status_code == 202
    assert claim(engine, Settings(), "paused")
    with write(engine) as session:
        session.execute(
            text("update jobs set lease_until=:expired where status='processing'"),
            {"expired": stamp(now() - timedelta(seconds=1))},
        )
    assert c.get(RECON).json()["discrepancies"] == [
        {"code": "expired_lease", "entity_id": r.json()["job_id"]}
    ]
    # A hypothetical partial import, without disabling any database safeguards.
    from sqlalchemy import select

    from backend.persistence.v1 import reports

    with write(engine) as session:
        row = dict(session.execute(select(reports)).mappings().first())
        row["event_id"] = str(uuid4())
        session.execute(reports.insert().values(**row))
    assert {"code": "intake", "entity_id": row["event_id"]} in c.get(RECON).json()["discrepancies"]
