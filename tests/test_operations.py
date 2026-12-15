import json
import secrets
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.maintenance import DEMO_USER
from backend.persistence import v1, v2, v3
from backend.persistence.db import now, stamp, write
from backend.security import create_identity, hasher
from tests.support import PATH, login_as, rows

BASE = PATH[:-4]
OBS = BASE + "/delivery-observations"


def uid():
    return str(uuid4())


def command(**values):
    return dict(schema_version=1, request_id=uid(), expected_version=1, **values)


def put(s, table, **values):
    s.execute(table.insert().values(disaster_id=SCOPE, **values))


@pytest.fixture
def field(client, engine):
    f = SimpleNamespace(
        **{
            name: uid()
            for name in (
                "zone",
                "warehouse",
                "stock",
                "resource",
                "incident",
                "plan",
                "hazard",
                "key",
                "other",
            )
        }
    )
    f.ids = {}
    f.auth = {}
    f.objects = {}
    password = secrets.token_hex(24)
    f.password = password
    encoded = hasher.hash(password)
    at = stamp(now())
    expiry = stamp(now() + timedelta(days=1))
    with write(engine) as s:
        s.execute(
            v1.disasters.insert().values(
                disaster_id=f.other, name="other", updated_at=at, status="active"
            )
        )
        for name, role in [
            ("alice", "volunteer"),
            ("bob", "volunteer"),
            ("citizen", "citizen"),
            ("store", "coordinator"),
            ("admin", "administrator"),
        ]:
            user = uid()
            f.ids[name] = user
            create_identity(s, user, name, encoded)
            put(s, v1.memberships, user_id=user, status="active", role="reporter")
            put(s, v3.grants, user_id=user, role=role, inventory_write=int(name == "store"))
        put(s, v1.incidents, incident_id=f.incident, status="open", updated_at=at)
        put(s, v2.zones, zone_id=f.zone, name="zone", geometry_json="{}")
        put(s, v2.hazards, hazard_id=f.hazard, zone_id=f.zone, status="unknown", updated_at=at)
        put(s, v2.warehouses, warehouse_id=f.warehouse, zone_id=f.zone, name="base")
        put(s, v2.resources, resource_id=f.resource, name="water", unit="mL")
        put(
            s,
            v2.inventory,
            stock_id=f.stock,
            warehouse_id=f.warehouse,
            resource_id=f.resource,
            on_hand=100,
            reserved=20,
            updated_at=at,
        )
        proposal = dict(
            schema_version=1,
            disaster_id=SCOPE,
            plan_id=f.plan,
            version=1,
            state="proposed",
            expires_at=expiry,
            items=[
                dict(
                    incident_id=f.incident,
                    incident_version=1,
                    warehouse_id=f.warehouse,
                    resource_id=f.resource,
                    stock_version=1,
                    quantity=25,
                    unit="mL",
                )
            ],
        )
        put(
            s,
            v2.plans,
            plan_id=f.plan,
            proposal_json=json.dumps(proposal),
            status="proposed",
            expires_at=expiry,
            updated_at=at,
        )
        put(
            s,
            v2.keys,
            key_id=f.key,
            algorithm="Ed25519",
            public_key_b64="synthetic",
            status="active",
        )
        for name in ("alice", "bob"):
            task, route, delivery, receipt, event = [uid() for _ in range(5)]
            f.objects[name] = dict(
                assignments=task, routes=route, deliveries=delivery, receipts=receipt
            )
            put(
                s,
                v2.assignments,
                assignment_id=task,
                plan_id=f.plan,
                incident_id=f.incident,
                user_id=f.ids[name],
                status="dispatched",
                updated_at=at,
            )
            put(
                s,
                v2.routes,
                route_id=route,
                assignment_id=task,
                graph_version=1,
                hazard_version=1,
                status="unknown",
                result_json="synthetic-private",
                created_at=at,
            )
            put(
                s,
                v2.delivery_events,
                event_id=event,
                assignment_id=task,
                user_id=f.ids[name],
                original_json="synthetic-private",
                captured_at=at,
                received_at=at,
            )
            put(
                s,
                v2.deliveries,
                delivery_id=delivery,
                event_id=event,
                validated_at=at,
                validated_items_json="synthetic-private",
                user_id=DEMO_USER,
            )
            put(
                s,
                v2.receipts,
                receipt_id=receipt,
                delivery_id=delivery,
                key_id=f.key,
                payload_b64="synthetic-private",
                signature_b64="synthetic-private",
                issued_at=at,
            )
    for name in f.ids:
        f.auth[name] = login_as(client, name, password)
    f.task = f.objects["alice"]["assignments"]
    f.obs = dict(
        schema_version=1,
        event_id=uid(),
        assignment_id=f.task,
        expected_version=1,
        captured_at=at,
        location=dict(latitude=11, longitude=22, landmark="private-address"),
        items=[dict(resource_id=f.resource, quantity=25, unit="mL")],
    )
    return f


def test_record_scope_bulk_and_filters(client, field):
    f = field
    for name, key in f.objects["alice"].items():
        path = BASE + "/records/" + name
        allowed = client.get(path + "/" + key, headers=f.auth["alice"])
        assert allowed.status_code == 200 and "synthetic-private" not in allowed.text
        assert client.get(path + "/" + key, headers=f.auth["bob"]).status_code == 404
        assert client.get(path + "/" + key, headers=f.auth["admin"]).status_code == 403
        assert client.get(path + "/" + key, headers=f.auth["citizen"]).status_code == 403
        assert client.get(path + "/" + key).status_code == 200
        result = client.get(path, headers=f.auth["alice"]).json()
        assert len(result) == 1 and key in str(result)
        assert (
            client.get(path + "?user_id=" + f.ids["bob"], headers=f.auth["alice"]).status_code
            == 422
        )
    lookup = BASE + "/assignments/lookup"
    tasks = [f.task, f.objects["bob"]["assignments"]]
    data = dict(schema_version=1, assignment_ids=tasks)
    denied = client.post(lookup, json=data, headers=f.auth["alice"])
    assert denied.status_code == 404 and f.task not in denied.text
    assert len(client.post(lookup, json=data).json()) == 2
    assert client.post(lookup, json={**data, "assignment_ids": tasks * 26}).status_code == 422
    for kind, value in dict(
        incidents=f.incident,
        hazards=f.hazard,
        warehouses=f.warehouse,
        inventory=f.stock,
        plans=f.plan,
    ).items():
        path = BASE + "/records/" + kind + "/" + value
        assert client.get(path).status_code == 200
        assert client.get(path, headers=f.auth["alice"]).status_code == 403
        assert client.get(path.replace(SCOPE, f.other)).status_code == 403
    assert client.get(BASE + "/records/audit").status_code == 403
    assert (
        client.get(BASE + "/records/assignments/export", headers=f.auth["alice"]).status_code == 422
    )


def test_inventory_permission_and_stale_plan(client, engine, field):
    f = field
    path = BASE + "/inventory/" + f.stock + "/receive"
    payload = command(quantity=12)
    for name in ["citizen", "alice", "admin"]:
        assert client.post(path, json=payload, headers=f.auth[name]).status_code == 403
    assert client.post(path, json=payload).status_code == 403
    assert (
        client.post(path.replace(SCOPE, f.other), json=payload, headers=f.auth["store"]).status_code
        == 403
    )
    assert not rows(engine, v2.movements) and rows(engine, v2.inventory)[0].on_hand == 100
    for _ in range(2):
        result = client.post(path, json=payload, headers=f.auth["store"])
        assert result.status_code == 200 and result.json()["version"] == 2
    assert (
        client.post(path, json={**payload, "quantity": 13}, headers=f.auth["store"]).status_code
        == 409
    )
    assert len(rows(engine, v2.movements)) == 1
    assert rows(engine, v2.inventory)[0].on_hand == 112
    assert client.post(BASE + "/plans/" + f.plan + "/approve", json=command()).status_code == 409
    assert rows(engine, v2.plans)[0].status == "proposed"
    (action,) = rows(engine, v1.audit)
    assert action.action == "inventory.received" and action.user_id == f.ids["store"]
    assert action.entity_id == f.stock and action.disaster_id == SCOPE and action.recorded_at


def test_approval_is_explicit(client, engine, field):
    path = BASE + "/plans/" + field.plan + "/approve"
    data = command()
    assert client.post(path, json=data, headers=field.auth["admin"]).status_code == 403
    assert client.post(path, json={**data, "approved": True}).status_code == 422
    assert rows(engine, v2.plans)[0].status == "proposed"
    assert client.post(path, json=data).status_code == 200
    assert client.post(path, json=data).status_code == 200
    assert rows(engine, v2.plans)[0].status == "approved"
    assert rows(engine, v2.inventory)[0].reserved == 20
    assert not rows(engine, v2.movements)
    assert len(rows(engine, v1.audit)) == 1


def test_offline_expired_and_renewed(client, engine, field, settings):
    f = field
    with write(engine) as s:
        s.execute(
            update(v3.sessions)
            .filter_by(user_id=f.ids["alice"])
            .values(expires_at=stamp(now() - timedelta(minutes=1)))
        )
    before = rows(engine, v2.delivery_events)
    with TestClient(create_app(settings)) as anonymous:
        assert anonymous.post(OBS, json=f.obs).status_code == 401
    assert client.post(OBS, json=f.obs, headers=f.auth["alice"]).status_code == 401
    assert client.post(OBS, json=f.obs, headers=f.auth["bob"]).status_code == 404
    assert client.post(OBS, json=f.obs).status_code == 403
    assert rows(engine, v2.delivery_events) == before
    renewed = login_as(client, "alice", f.password)
    for _ in range(2):
        response = client.post(OBS, json=f.obs, headers=renewed)
        assert response.status_code == 202 and response.json()["status"] == "submitted"
    assert len(rows(engine, v2.delivery_events)) == len(before) + 1
    assert not rows(engine, v2.movements)
    assert rows(engine, v3.reviews)[0].reason == "owner"


def test_reassigned_offline_and_review(client, engine, field):
    f = field
    transfer = BASE + "/assignments/" + f.task + "/owner"
    command_data = command(volunteer_id=f.ids["bob"])
    assert client.put(transfer, json=command_data, headers=f.auth["alice"]).status_code == 403
    assert client.put(transfer, json=command_data).status_code == 200
    assert client.put(transfer, json=command_data).status_code == 200
    assert len(rows(engine, v3.changes)) == 1
    assert (
        client.get(BASE + "/records/assignments/" + f.task, headers=f.auth["alice"]).status_code
        == 404
    )
    submitted = client.post(OBS, json=f.obs, headers=f.auth["alice"])
    assert submitted.status_code == 202 and submitted.json()["status"] == "needs_review"
    event = f.obs["event_id"]
    assert rows(engine, v3.reviews)[0].reason == "assignment_changed"
    path = BASE + "/records/reviews/" + event
    assert client.get(path, headers=f.auth["alice"]).status_code == 403
    detail = client.get(path)
    assert detail.status_code == 200 and "private-address" not in detail.text
    assert detail.json()["items"] == f.obs["items"]
    decision = dict(schema_version=1, decision="verified_evidence", reason="field_records")
    path = OBS + "/" + event + "/review"
    assert client.put(path, json=decision, headers=f.auth["bob"]).status_code == 403
    for _ in range(2):
        assert client.put(path, json=decision).status_code == 200
    assert rows(engine, v3.decisions)[0].user_id == DEMO_USER
    assert (
        client.put(
            path, json=dict(schema_version=1, decision="rejected", reason="conflicting_records")
        ).status_code
        == 409
    )
    assert len(rows(engine, v2.deliveries)) == 2 and not rows(engine, v2.movements)
    assert rows(engine, v2.inventory)[0].on_hand == 100
    assert {r.action for r in rows(engine, v1.audit)} == {
        "assignment.reassigned",
        "evidence.assignment_changed",
        "evidence.verified_evidence",
    }


def test_coordinator_recovery_separation(client, engine, field):
    f = field
    data = {"schema_version": 1, "observation": f.obs, "reason": "lost_access"}
    path = OBS + "/recover"
    assert client.post(path, json=data, headers=f.auth["alice"]).status_code == 403
    assert client.post(path, json=data, headers=f.auth["admin"]).status_code == 403
    assert client.post(path, json=data).json()["status"] == "needs_review"
    assert rows(engine, v3.reviews)[0].recovery_reason == "lost_access"
    event = f.obs["event_id"]
    decision = dict(schema_version=1, decision="rejected", reason="insufficient_evidence")
    path = OBS + "/" + event + "/review"
    assert client.put(path, json=decision).status_code == 403
    assert client.put(path, json=decision, headers=f.auth["store"]).status_code == 200
    assert len(rows(engine, v2.deliveries)) == 2 and not rows(engine, v2.movements)
    assert {r.action for r in rows(engine, v1.audit)} == {
        "evidence.override.lost_access",
        "evidence.rejected",
    }
    assert "private-address" not in str(rows(engine, v1.audit))
