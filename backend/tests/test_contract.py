import base64
import json
from copy import deepcopy

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jsonschema import ValidationError
from openapi_spec_validator import validate

from backend.main import app
from contracts.events import delivery_message, event_digest, validate_event_ids
from datasets.seed import CONTRACTS


@pytest.mark.anyio
async def test_health(check_schema):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    check_schema("Health", response.json())


def test_health_client_contract(spec, check_schema):
    # Clients use operation IDs to switch from design examples to live handlers.
    path = "/api/v1/health"
    live = app.openapi()
    operation = live["paths"][path]["get"]
    assert operation["operationId"] == spec["paths"][path]["get"]["operationId"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    if "$ref" in schema:
        schema = live["components"]["schemas"][schema["$ref"].split("/")[-1]]
    check_schema(schema, {"status": "ok"})
    for invalid in ({}, {"status": "unknown"}, {"status": "ok", "other": "extra"}):
        with pytest.raises(ValidationError):
            check_schema(schema, invalid)


def test_openapi_and_examples(spec, operations, check_schema):
    validate(spec)
    public = {"getHealth", "createToken", "getSigningKey"}
    roles = set(spec["components"]["schemas"]["Token"]["properties"]["role"]["enum"])
    for name, operation in operations.items():
        if name in public:
            assert operation["security"] == []
        else:
            assert operation["security"] == [{"bearerAuth": []}]
            assert set(operation["x-roles"]) <= roles and operation["x-roles"]
            assert {"401", "403"} <= operation["responses"].keys()
        bodies = list(operation["responses"].values())
        if "requestBody" in operation:
            assert {"400", "422"} <= operation["responses"].keys()
            bodies.append(operation["requestBody"])
        for body in bodies:
            if "$ref" in body:
                body = spec["components"]["responses"][body["$ref"].split("/")[-1]]
            media = body["content"]["application/json"]
            values = [item["value"] for item in media.get("examples", {}).values()]
            if "example" in media:
                values.append(media["example"])
            assert values, f"Missing example for {name}"
            for value in values:
                check_schema(media["schema"], value)


def test_invalid_events_and_batches(check_schema, sync_examples):
    report = sync_examples["report"]
    for invalid in (
        {**report, "schema_version": 2},
        {**report, "kind": "road.status_reported"},
        {**report, "event_id": "bad-id"},
        {**report, "observed_at": "2026-12-14T09:00:00"},
        {**report, "payload": {**report["payload"], "text": ""}},
        {**report, "actor_id": report["event_id"]},
    ):
        with pytest.raises(ValidationError):
            check_schema("SyncEvent", invalid)
    for batch in ([], [report] * 2, [report] * 51):
        with pytest.raises(ValidationError):
            check_schema("SyncBatch", {"events": batch})


@pytest.mark.parametrize("status", ["committed", "replayed", "conflict", "rejected"])
def test_ack_fields(status, check_schema, sync_examples, spec):
    event = sync_examples["report"]
    ok = status in ("committed", "replayed")
    code = "Error403" if status == "rejected" else "Error409"
    error = spec["components"]["responses"][code]["content"]["application/json"]["example"]
    ack = {
        "event_id": event["event_id"],
        "status": status,
        "committed_at": event["observed_at"] if ok else None,
        "error": None if ok else error,
    }
    check_schema("SyncAck", ack)
    with pytest.raises(ValidationError):
        check_schema("SyncAck", {**ack, "error": error if ok else None})
    if not ok:
        changed = "conflict" if status == "rejected" else "rejected"
        with pytest.raises(ValidationError):
            check_schema("SyncAck", {**ack, "status": changed})


def test_mixed_sync_example(db, check_schema, sync_examples):
    pair = json.loads((CONTRACTS / "examples/sync-mixed.json").read_text(encoding="utf-8"))
    check_schema("SyncBatch", pair["request"])
    check_schema("SyncResult", pair["response"])
    events, acks = pair["request"]["events"], pair["response"]["acks"]
    validate_event_ids(events, acks=acks[::-1])
    assert events[0] == sync_examples["report"]
    assert {a["status"] for a in acks} == {"committed", "replayed", "conflict", "rejected"}
    # Compare the expected outcomes with the initial fixture, without writing any events.
    villages = {r[0] for r in db.execute("SELECT id FROM nodes WHERE kind = 'village'")}
    by_id = {a["event_id"]: a for a in acks}
    for event in events:
        ack = by_id[event["event_id"]]
        receipt = db.execute(
            "SELECT actor_id, incident_id, event_sha256, committed_at FROM sync_events WHERE event_id=?",
            (event["event_id"],),
        ).fetchone()
        if receipt:
            assert receipt[:2] == (pair["actor_id"], pair["incident_id"])
            if receipt[2] == event_digest(event):
                assert ack["status"] == "replayed" and ack["committed_at"] == receipt[3]
            else:
                assert ack["status"] == "conflict"
        elif event["payload"]["village_id"] in villages:
            assert ack["status"] == "committed" and ack["committed_at"] == pair["server_time"]
        else:
            assert ack["status"] == "rejected" and ack["error"]["code"] == "not_found"

    collision = dict(events[1], event_id=events[0]["event_id"])
    with pytest.raises(ValueError, match="Duplicate"):
        validate_event_ids([events[0], collision])
    for invalid in (acks[:-1], acks[:-1] + [acks[0]]):
        with pytest.raises(ValueError, match="one acknowledgement"):
            validate_event_ids(events, acks=invalid)


def test_client_scope_and_active_reservations(operations, flood, check_schema):
    def response(name, status="200"):
        return operations[name]["responses"][status]["content"]["application/json"]

    token = response("createToken")["example"]
    context = flood[1]
    assert token["incident_id"] == context["incident"]["id"]
    assert (token["actor_id"], token["role"]) in {(u["id"], u["role"]) for u in context["users"]}
    active = response("listActiveReservations")["schema"]
    row = response("reserveInventory", "201")["example"]
    check_schema(active, [row])
    for status in ("released", "fulfilled"):
        with pytest.raises(ValidationError):
            check_schema(active, [dict(row, status=status)])


def test_route_distance_matches_path_shape(operations, check_schema):
    route = operations["calculateRoute"]["responses"]["200"]["content"]["application/json"]["example"]
    check_schema("Route", dict(route, road_ids=[], distance_m=0))
    for invalid in (dict(route, road_ids=[]), dict(route, distance_m=0)):
        with pytest.raises(ValidationError):
            check_schema("Route", invalid)


def test_seed_replay_digests(db, sync_examples):
    for kind in ("report", "road"):
        event = sync_examples[kind]
        digest, committed = db.execute(
            "SELECT event_sha256, committed_at FROM sync_events WHERE event_id = ?",
            (event["event_id"],),
        ).fetchone()
        assert committed == event["observed_at"]
        assert event_digest(dict(reversed(event.items()))) == digest
        assert event_digest(dict(event, schema_version=1.0)) == digest
        changed = deepcopy(event)
        changed["payload"].update({"text" if kind == "report" else "reason": "Edited"})
        assert event_digest(changed) != digest


def test_delivery_vector(operations, sync_examples, flood):
    def response(operation):
        return operations[operation]["responses"]["200"]["content"]["application/json"]["example"]

    event = sync_examples["delivery"]
    proof = response("getDelivery")
    public = response("getSigningKey")
    assert public == flood[1]["signing_key"]
    assert proof["id"] == event["event_id"]
    assert proof["issuer_id"] == public["issuer_id"]
    assert proof["key_id"] == public["id"]
    assert proof["observed_at"] == event["observed_at"]
    assert event["payload"].items() <= proof.items()
    key = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(public["public_key"] + "="))
    signature = base64.urlsafe_b64decode(proof["signature"] + "==")
    key.verify(signature, delivery_message(event, issuer_id=proof["issuer_id"]))
    changed = deepcopy(event)
    changed["payload"]["reservation_id"] = proof["id"]
    with pytest.raises(InvalidSignature):
        key.verify(signature, delivery_message(changed, issuer_id=proof["issuer_id"]))
    with pytest.raises(InvalidSignature):
        key.verify(signature, delivery_message(event, issuer_id=proof["id"]))
