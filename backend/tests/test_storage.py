import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from uuid import uuid4

import pytest

from contracts.events import event_digest
from datasets.seed import CONTRACTS, validate_flood


@pytest.fixture
def reservation(operations, flood):
    example = operations["reserveInventory"]["requestBody"]["content"]["application/json"]["example"]
    data, context = flood
    coordinator = next(user for user in context["users"] if user["role"] == "coordinator")
    return dict(example, coordinator=coordinator["id"], incident=context["incident"]["id"],
                created=data["as_of"])


def reserve(db, row):
    with db:
        db.execute(
            """INSERT INTO reservations (id, incident_id, coordinator_id, responder_id,
               depot_id, village_id, sku, quantity, reason, created_at) VALUES
               (:id, :incident, :coordinator, :responder_id, :depot_id, :village_id,
               :sku, :quantity, :reason, :created)""",
            row,
        )


def water(db):
    return db.execute("SELECT on_hand, reserved FROM inventory WHERE sku = 'water_pack'").fetchone()


def test_cross_file_validation(flood, spec):
    data, context = deepcopy(flood)
    context["demands"][0]["village_id"] = data["depot"]["id"]
    with pytest.raises(ValueError, match="village reference"):
        validate_flood(data, context, spec)
    data, context = deepcopy(flood)
    context["evidence_signals"][0]["observed_at"] = "2026-12-14T10:00:00Z"
    with pytest.raises(ValueError, match="cutoff"):
        validate_flood(data, context, spec)
    data, context = deepcopy(flood)
    data["blockage_reports"].pop()
    with pytest.raises(ValueError, match="Blocked roads"):
        validate_flood(data, context, spec)


@pytest.mark.parametrize("section, field, value", [
    ("demands", "sku", "water_typo"),
    ("demands", "quantity", 0),
    ("demands", "quantity", True),
    ("evidence_signals", "supports_claim", "false"),
    ("evidence_signals", "independent_source_key", ""),
])
def test_invalid_context_fields(flood, spec, section, field, value):
    data, context = deepcopy(flood)
    context[section][0][field] = value
    with pytest.raises(ValueError):
        validate_flood(data, context, spec)


def test_unknown_road_endpoint(flood, spec):
    data, context = deepcopy(flood)
    data["roads"][0]["source_node_id"] = context["incident"]["id"]
    with pytest.raises(ValueError, match="distinct fixture nodes"):
        validate_flood(data, context, spec)


def test_seeded_worker_connection(db_path):
    def read_in_worker():
        with closing(sqlite3.connect(db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
            return conn.execute("SELECT count(*) FROM reports").fetchone()

    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(read_in_worker).result() == (3,)


def test_seed_and_constraints(db, flood):
    data, _ = flood
    assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert db.execute("SELECT count(*) FROM users WHERE password_hash IS NULL").fetchone() == (4,)
    assert db.execute("SELECT count(*) FROM sync_events").fetchone() == (5,)
    assert dict(db.execute("SELECT id, status FROM reports")) == {
        report["id"]: report["status"] for report in data["reports"]
    }
    assert db.execute("SELECT count(*) FROM evidence_signals").fetchone() == (4,)
    assert dict(db.execute("SELECT sku, sum(quantity) FROM demands GROUP BY sku")) == {
        "water_pack": 27, "food_box": 20
    }
    for sql in (
        "UPDATE roads SET destination_node_id = 'missing'",
        "UPDATE reports SET incident_id = 'wrong-incident'",
        "UPDATE nodes SET connectivity_estimate = 1.1 WHERE kind = 'village'",
        "UPDATE inventory SET reserved = on_hand + 1",
        "DELETE FROM audit_log",
        "UPDATE sync_events SET committed_at = 'later'",
        "INSERT INTO sync_events SELECT * FROM sync_events",
    ):
        with pytest.raises(sqlite3.IntegrityError), db:
            db.execute(sql)


def test_triage_order(db, sync_examples):
    event_id = sync_examples["report"]["event_id"]

    def transition(status):
        with db:
            db.execute("UPDATE reports SET status = ? WHERE id = ?", (status, event_id))

    with pytest.raises(sqlite3.IntegrityError):
        transition("resolved")
    transition("triaged")
    transition("triaged")
    transition("resolved")
    with pytest.raises(sqlite3.IntegrityError):
        transition("triaged")


def test_reserve_release_and_conflicts(db, reservation):
    reserve(db, reservation)
    assert water(db) == (18, 5)
    with pytest.raises(sqlite3.IntegrityError):
        reserve(db, reservation)
    with pytest.raises(sqlite3.IntegrityError, match="stock unavailable"):
        reserve(db, dict(reservation, id=str(uuid4()), quantity=14))
    with pytest.raises(sqlite3.IntegrityError, match="missing delivery"), db:
        db.execute("UPDATE reservations SET status = 'fulfilled'")
    assert water(db) == (18, 5)
    with db:
        db.execute("UPDATE reservations SET status = 'released'")
        db.execute("UPDATE reservations SET status = 'released'")
    assert water(db) == (18, 0)
    with pytest.raises(sqlite3.IntegrityError), db:
        db.execute("UPDATE reservations SET status = 'reserved'")


@pytest.mark.parametrize("assigned", [True, False])
def test_delivery_transaction(db, reservation, sync_examples, assigned):
    event = sync_examples["delivery"]
    payload = event["payload"]
    issuer = reservation["responder_id"]
    reserve(db, reservation if assigned else dict(reservation, responder_id=None))

    def deliver():
        with db:
            db.execute(
                """INSERT INTO sync_events (event_id, incident_id, actor_id, kind, schema_version,
                   observed_at, committed_at, event_sha256) VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
                (event["event_id"], reservation["incident"], issuer, event["kind"],
                 event["observed_at"], event["observed_at"], event_digest(event)),
            )
            db.execute(
                """INSERT INTO deliveries (id, incident_id, reservation_id, issuer_id, key_id,
                   signature) VALUES (?, ?, ?, ?, ?, ?)""",
                (event["event_id"], reservation["incident"], payload["reservation_id"],
                 issuer, payload["key_id"], payload["signature"]),
            )

    if not assigned:
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            deliver()
        assert water(db) == (18, 5)
        assert db.execute("SELECT count(*) FROM sync_events").fetchone() == (5,)
        return
    deliver()
    assert db.execute("SELECT status FROM reservations").fetchone() == ("fulfilled",)
    with pytest.raises(sqlite3.IntegrityError), db:
        db.execute("UPDATE reservations SET status = 'released'")
    with pytest.raises(sqlite3.IntegrityError):
        deliver()
    assert water(db) == (13, 0)
    assert db.execute("SELECT count(*) FROM deliveries").fetchone() == (1,)


@pytest.mark.parametrize("final", ["acknowledged", "needs_review"])
def test_device_outbox_recovery(sync_examples, flood, final):
    event = sync_examples["report"]
    data, context = flood
    with closing(sqlite3.connect(":memory:")) as device:
        device.executescript((CONTRACTS / "outbox.sql").read_text(encoding="utf-8"))
        with device:
            device.execute(
                """INSERT INTO outbox (event_id, actor_id, incident_id, event_json, queued_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (event["event_id"], context["users"][0]["id"], context["incident"]["id"],
                 json.dumps(event), data["as_of"]),
            )
            for state in ("sending", "queued", "sending"):
                device.execute("UPDATE outbox SET state = ?", (state,))
            device.execute(
                "UPDATE outbox SET state = ?, committed_at = ?, error_code = ?",
                (final, data["as_of"] if final == "acknowledged" else None,
                 "state_conflict" if final == "needs_review" else None),
            )
        with pytest.raises(sqlite3.IntegrityError), device:
            device.execute("UPDATE outbox SET state = 'queued', committed_at = NULL")
        with pytest.raises(sqlite3.IntegrityError), device:
            device.execute("UPDATE outbox SET event_json = '{}'")
        assert json.loads(device.execute("SELECT event_json FROM outbox").fetchone()[0]) == event
