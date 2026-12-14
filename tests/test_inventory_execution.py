"""Mandatory concurrency, idempotency, lifecycle custody, and reconciliation tests."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.persistence import v1, v2, v3, v6
from backend.persistence.db import database, now, stamp, write
from backend.security import create_identity, hasher
from tests.support import PATH, change, group_path, login_as, rows

BASE = f"/api/disasters/{SCOPE}"


def uid():
    return str(uuid4())


@pytest.fixture
def ops(client, engine):
    f = SimpleNamespace(
        zone=uid(),
        zone_b=uid(),
        wh_a=uid(),
        wh_b=uid(),
        res_water=uid(),
        res_food=uid(),
        res_med=uid(),
        res_piece=uid(),
        stock_a=uid(),
        stock_b=uid(),
        stock_food=uid(),
        stock_med=uid(),
        stock_piece=uid(),
        ids={},
        auth={},
        passwords={},
    )
    at = stamp(now())
    pw = secrets.token_hex(16)
    encoded = hasher.hash(pw)
    with write(engine) as s:
        for name, role, inv in [
            ("coord_inv", "coordinator", 1),
            ("coord_noinv", "coordinator", 0),
            ("vol_a", "volunteer", 0),
            ("vol_b", "volunteer", 0),
            ("citizen_u", "citizen", 0),
            ("admin_u", "administrator", 0),
        ]:
            u = uid()
            f.ids[name] = u
            create_identity(s, u, name, encoded)
            s.execute(
                v1.memberships.insert().values(
                    disaster_id=SCOPE, user_id=u, role="reporter", status="active"
                )
            )
            s.execute(
                v3.grants.insert().values(
                    disaster_id=SCOPE, user_id=u, role=role, inventory_write=inv
                )
            )
        for zid, zname in [(f.zone, "Zone-Alpha"), (f.zone_b, "Zone-Beta")]:
            s.execute(
                v2.zones.insert().values(
                    disaster_id=SCOPE, zone_id=zid, name=zname, geometry_json="{}"
                )
            )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=f.wh_a, zone_id=f.zone, name="Depot-A"
            )
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=f.wh_b, zone_id=f.zone_b, name="Depot-B"
            )
        )
        for rid, rname, unit in [
            (f.res_water, "Water", "mL"),
            (f.res_food, "Rations", "g"),
            (f.res_med, "Insulin", "mL"),
            (f.res_piece, "Blankets", "piece"),
        ]:
            s.execute(
                v2.resources.insert().values(
                    disaster_id=SCOPE, resource_id=rid, name=rname, unit=unit
                )
            )
        for sid, wid, rid, qty in [
            (f.stock_a, f.wh_a, f.res_water, 100),
            (f.stock_b, f.wh_b, f.res_water, 70),
            (f.stock_food, f.wh_a, f.res_food, 1000),
            (f.stock_med, f.wh_a, f.res_med, 50),
            (f.stock_piece, f.wh_a, f.res_piece, 100),
        ]:
            s.execute(
                v2.inventory.insert().values(
                    disaster_id=SCOPE,
                    stock_id=sid,
                    warehouse_id=wid,
                    resource_id=rid,
                    on_hand=qty,
                    reserved=0,
                    updated_at=at,
                )
            )
    for name in f.ids:
        f.auth[name] = login_as(client, name, pw)
    return f


def _create_confirmed_incident(client, f, item, needs, *, priority=0.9, zone_id=None):
    inc_id = uid()
    r = {**item, "event_id": uid(), "text": f"Emergency at {inc_id}"}
    assert client.post(PATH, json=r).status_code == 202
    assert client.put(group_path(r), json=change(inc_id, create=True)).status_code == 200
    assert (
        client.put(
            f"{BASE}/incidents/{inc_id}/state",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 2,
                "state": "response_pending",
                "reason": "assessment",
                "needs": needs,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/incidents/{inc_id}/override",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "reason": "Confirmed priority",
                "priority_score": priority,
                "urgency_score": priority,
                "confidence_score": 0.9,
                "people_estimate": 25,
                "emergency_review": priority >= 0.8,
                "zone_id": zone_id or f.zone,
            },
        ).status_code
        == 200
    )
    return inc_id, 4


def test_reservation_sufficiency_units_binary_floats_and_warehouses(client, engine, ops, item):
    f = ops
    # Set up stock_a=30 and keep stock_b=70 separate.
    with write(engine) as s:
        s.execute(
            update(v2.inventory).filter_by(disaster_id=SCOPE, stock_id=f.stock_a).values(on_hand=30)
        )
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_water, "quantity": 10000, "unit": "mL"}]
    )

    # Reject unauthorized roles and coordinator without inventory_write.
    req = {
        "schema_version": 1,
        "request_id": uid(),
        "incident_id": inc_id,
        "items": [
            {"warehouse_id": f.wh_a, "resource_id": f.res_water, "quantity": 10, "unit": "mL"}
        ],
    }
    for role_name in ("citizen_u", "vol_a", "admin_u", "coord_noinv"):
        assert (
            client.post(
                f"{BASE}/allocations/reserve", json=req, headers=f.auth[role_name]
            ).status_code
            == 403
        )

    # Zero, negative, binary float, indivisible fractional piece, and incompatible units rejected.
    bad_pay = [
        {"quantity": 0, "unit": "mL"},
        {"quantity": -5, "unit": "mL"},
        {"quantity": 1.5, "unit": "L"},  # binary JSON float rejected!
        {"warehouse_id": f.wh_a, "resource_id": f.res_piece, "quantity": "0.5", "unit": "piece"},
        {"warehouse_id": f.wh_a, "resource_id": f.res_water, "quantity": 5, "unit": "kg"},
    ]
    for patch in bad_pay:
        body = {**req, "request_id": uid(), "items": [{**req["items"][0], **patch}]}
        assert (
            client.post(
                f"{BASE}/allocations/reserve", json=body, headers=f.auth["coord_inv"]
            ).status_code
            == 422
        )

    # Valid exact fixed-precision divisible unit conversion on receive ("1.5" L -> +1500 mL).
    rcv = client.post(
        f"{BASE}/inventory/{f.stock_b}/receive",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "quantity": "1.5",
            "unit": "L",
        },
        headers=f.auth["coord_inv"],
    )
    assert rcv.status_code == 200
    assert (
        client.get(f"{BASE}/inventory/{f.stock_b}", headers=f.auth["coord_inv"]).json()["on_hand"]
        == 1570
    )

    # Warehouse A has only 30; requesting 40 from Warehouse A fails even though Warehouse B has 1570.
    fail_wh_a = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "items": [
                {"warehouse_id": f.wh_a, "resource_id": f.res_water, "quantity": 40, "unit": "mL"}
            ],
        },
        headers=f.auth["coord_inv"],
    )
    assert fail_wh_a.status_code == 409

    # Reserving 40 from Warehouse B succeeds without touching Warehouse A!
    ok_wh_b = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "items": [
                {"warehouse_id": f.wh_b, "resource_id": f.res_water, "quantity": 40, "unit": "mL"}
            ],
        },
        headers=f.auth["coord_inv"],
    )
    assert ok_wh_b.status_code == 200
    assert (
        client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()["reserved"]
        == 0
    )
    assert (
        client.get(f"{BASE}/inventory/{f.stock_b}", headers=f.auth["coord_inv"]).json()["reserved"]
        == 40
    )


def test_concurrent_competing_reservations_100_vs_80_and_70(client, engine, settings, ops, item):
    f = ops
    # Two separate incidents with confirmed needs of 80 and 70, competing for single warehouse stock of 100.
    inc_1, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_piece, "quantity": 80, "unit": "piece"}]
    )
    inc_2, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_piece, "quantity": 70, "unit": "piece"}]
    )

    barrier = Barrier(2)

    def race(inc_id, qty):
        with TestClient(create_app(settings)) as c:
            barrier.wait(timeout=5)
            return c.post(
                f"{BASE}/allocations/reserve",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "incident_id": inc_id,
                    "volunteer_id": f.ids["vol_a"],
                    "items": [
                        {
                            "warehouse_id": f.wh_a,
                            "resource_id": f.res_piece,
                            "quantity": qty,
                            "unit": "piece",
                        }
                    ],
                },
                headers=f.auth["coord_inv"],
            )

    with ThreadPoolExecutor(2) as pool:
        f1 = pool.submit(race, inc_1, 80)
        f2 = pool.submit(race, inc_2, 70)
        r1, r2 = f1.result(), f2.result()

    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409], (r1.status_code, r1.text, r2.status_code, r2.text)

    stock = client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()
    assert stock["on_hand"] == 100
    assert stock["reserved"] in (70, 80)
    assert stock["available"] == 100 - stock["reserved"]
    assert stock["reserved"] <= stock["on_hand"]

    # Database constraints prevent negative custody or negative ledger values directly.
    with pytest.raises(IntegrityError), write(engine) as s:
        s.execute(update(v6.assignment_item_custody).values(in_transit_qty=-1))


def test_concurrent_demand_overcommitment_and_contingency_override(client, settings, ops, item):
    f = ops
    # Stock has plenty (100), but Incident confirmed need is ONLY 20!
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_piece, "quantity": 20, "unit": "piece"}]
    )

    barrier = Barrier(2)

    def allocate_20():
        with TestClient(create_app(settings)) as c:
            barrier.wait(timeout=5)
            return c.post(
                f"{BASE}/allocations/reserve",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "incident_id": inc_id,
                    "volunteer_id": f.ids["vol_a"],
                    "items": [
                        {
                            "warehouse_id": f.wh_a,
                            "resource_id": f.res_piece,
                            "quantity": 20,
                            "unit": "piece",
                        }
                    ],
                },
                headers=f.auth["coord_inv"],
            )

    with ThreadPoolExecutor(2) as pool:
        res = list(pool.map(lambda _: allocate_20(), range(2)))

    assert sorted(r.status_code for r in res) == [200, 409]
    conflict = next(r for r in res if r.status_code == 409)
    assert conflict.json()["error"]["code"] == "demand_already_committed"
    # Total reserved stays 20, not 40!
    assert (
        client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()[
            "reserved"
        ]
        == 20
    )

    # Explicit authorized contingency overcommit requires a reason and records it cleanly.
    no_reason = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "contingency_overcommit": True,
            "items": [
                {"warehouse_id": f.wh_a, "resource_id": f.res_piece, "quantity": 5, "unit": "piece"}
            ],
        },
        headers=f.auth["coord_inv"],
    )
    assert no_reason.status_code == 422

    override_ok = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "contingency_overcommit": True,
            "contingency_reason": "Emergency buffer approved for incoming evacuees",
            "items": [
                {"warehouse_id": f.wh_a, "resource_id": f.res_piece, "quantity": 5, "unit": "piece"}
            ],
        },
        headers=f.auth["coord_inv"],
    )
    assert override_ok.status_code == 200
    assert (
        client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()[
            "reserved"
        ]
        == 25
    )


def test_multi_item_atomic_rollback_and_explicit_partial_policy(client, engine, ops, item):
    f = ops
    # Warehouse A has 100 Water and 1000 Rations; shrink Rations to 200 so partial vs atomic differs.
    with write(engine) as s:
        s.execute(
            update(v2.inventory)
            .filter_by(disaster_id=SCOPE, stock_id=f.stock_food)
            .values(on_hand=200)
        )
    inc_id, _ = _create_confirmed_incident(
        client,
        f,
        item,
        [
            {"resource_id": f.res_water, "quantity": 40, "unit": "mL"},
            {"resource_id": f.res_food, "quantity": 500, "unit": "g"},
        ],
    )
    plan_id = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": plan_id, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )

    # Proposal saw 200 Rations; reduce Rations to 120 BEFORE execution vs wait: to test partial vs atomic on a plan,
    # alter proposal stock or adjust Rations down while manually creating proposal! Let's insert proposal requesting 40 water + 500 rations:
    # Actually better: adjust Rations on_hand=150 (with same version or create fresh proposal where food=150 then drop food=100? Wait: dropping food bumps version!).
    # So test atomic vs partial on TWO stocks in reserve_direct AND multi-item proposal with expired/insufficient second item!
    req_atomic = {
        "schema_version": 1,
        "request_id": uid(),
        "incident_id": inc_id,
        "policy": "all_or_nothing",
        "items": [
            {"warehouse_id": f.wh_a, "resource_id": f.res_water, "quantity": 40, "unit": "mL"},
            {"warehouse_id": f.wh_a, "resource_id": f.res_food, "quantity": 500, "unit": "g"},
        ],
    }
    fail = client.post(f"{BASE}/allocations/reserve", json=req_atomic, headers=f.auth["coord_inv"])
    assert fail.status_code == 409
    # All-or-nothing rolled back Water too!
    assert (
        client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()["reserved"]
        == 0
    )
    assert (
        client.get(f"{BASE}/inventory/{f.stock_food}", headers=f.auth["coord_inv"]).json()[
            "reserved"
        ]
        == 0
    )
    assert not rows(engine, v2.assignments) and not rows(engine, v6.stock_ledger)

    # Explicit partial fulfillment commits valid accepted quantities and preserves unmet demand.
    part = client.post(
        f"{BASE}/allocations/reserve",
        json={**req_atomic, "request_id": uid(), "policy": "partial"},
        headers=f.auth["coord_inv"],
    )
    assert part.status_code == 200, part.text
    body = part.json()
    assert body["status"] == "partial_committed" and body["policy"] == "partial"
    assert len(body["accepted_items"]) == 2
    assert len(body["rejected_items"]) == 1
    assert body["rejected_items"][0]["accepted_quantity"] == 200
    assert body["rejected_items"][0]["rejected_quantity"] == 300
    assert body["rejected_items"][0]["reason"] == "insufficient_stock"

    # Unfulfilled Rations remain 300 in snapshot and incident is NOT resolved.
    snap = client.get(f"{BASE}/allocation-snapshot").json()
    food_demand = next(d for d in snap["confirmed_demand"] if d["resource_id"] == f.res_food)
    assert food_demand["reserved_quantity"] == 200
    assert food_demand["outstanding_quantity"] == 300
    assert client.get(f"{BASE}/incidents/{inc_id}/state").json()["state"] == "response_pending"


def test_idempotent_execution_conflict_and_halfway_tx_rollback(client, engine, ops, item):
    f = ops
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_water, "quantity": 30, "unit": "mL"}]
    )
    plan_id = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": plan_id, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )

    # Halfway SQL failure trigger aborts execution atomically and rolls back reservations/assignments.
    with write(engine) as s:
        s.connection().exec_driver_sql(
            "CREATE TRIGGER fail_mid_exec BEFORE INSERT ON allocation_executions "
            "BEGIN SELECT RAISE(ABORT, 'mid_tx_fault'); END"
        )
    req_exec = {
        "schema_version": 1,
        "request_id": uid(),
        "expected_version": 1,
        "volunteer_id": f.ids["vol_a"],
    }
    fail_res = client.post(
        f"{BASE}/plans/{plan_id}/execute", json=req_exec, headers=f.auth["coord_inv"]
    )
    assert fail_res.status_code == 503

    assert (
        client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()["reserved"]
        == 0
    )
    assert not rows(engine, v2.assignments) and not rows(engine, v6.stock_ledger)
    assert rows(engine, v2.plans)[0].status == "proposed"

    with write(engine) as s:
        s.connection().exec_driver_sql("DROP TRIGGER fail_mid_exec")

    # Repeat same request_id succeeds once and replays identically on duplicate submission.
    r1 = client.post(f"{BASE}/plans/{plan_id}/execute", json=req_exec, headers=f.auth["coord_inv"])
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"{BASE}/plans/{plan_id}/execute", json=req_exec, headers=f.auth["coord_inv"])
    assert r2.status_code == 200 and r2.json() == r1.json()
    assert len(rows(engine, v6.allocation_executions)) == 1
    assert len(rows(engine, v2.assignments)) == 1
    assert (
        client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()["reserved"]
        == 30
    )

    # Conflicting idempotency payload rejected cleanly.
    conflict = client.post(
        f"{BASE}/plans/{plan_id}/execute",
        json={**req_exec, "volunteer_id": f.ids["vol_b"]},
        headers=f.auth["coord_inv"],
    )
    assert conflict.status_code == 409


def test_stale_inventory_demand_zone_and_unrelated_changes(client, ops, item):
    f = ops
    inc_id, inc_ver = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_water, "quantity": 20, "unit": "mL"}]
    )
    # Record silent-zone baseline.
    assert (
        client.put(
            f"{BASE}/zones/{f.zone}/telemetry",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "population_estimate": 500,
                "hazard_severity": 0.6,
                "connectivity_estimate": 0.4,
                "connectivity_status": "degraded",
                "last_observation_at": stamp(now()),
                "evidence_coverage": 0.8,
            },
        ).status_code
        == 200
    )
    assert client.post(f"{BASE}/zones/assess", json={"schema_version": 1}).status_code == 200

    # 1. Stale inventory snapshot rejected.
    p1 = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": p1, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/inventory/{f.stock_a}/receive",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1, "quantity": 5},
            headers=f.auth["coord_inv"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/plans/{p1}/execute",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=f.auth["coord_inv"],
        ).status_code
        == 409
    )

    # 2. Stale demand snapshot rejected.
    p2 = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": p2, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/incidents/{inc_id}/state",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": inc_ver,
                "state": "assessing_needs",
                "reason": "new_information",
                "needs": [{"resource_id": f.res_water, "quantity": 25, "unit": "mL"}],
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/plans/{p2}/execute",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=f.auth["coord_inv"],
        ).status_code
        == 409
    )

    # 3. Stale silent-zone snapshot rejected.
    p3 = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": p3, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/zones/{f.zone}/telemetry",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "connectivity_status": "connected",
                "connectivity_estimate": 0.9,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/plans/{p3}/execute",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=f.auth["coord_inv"],
        ).status_code
        == 409
    )

    # 4. Unrelated incident, unrelated warehouse, and unrelated zone changes DO NOT invalidate a valid plan!
    assert client.post(f"{BASE}/zones/assess", json={"schema_version": 1}).status_code == 200
    p4 = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": p4, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )
    _create_confirmed_incident(
        client,
        f,
        item,
        [{"resource_id": f.res_piece, "quantity": 10, "unit": "piece"}],
        priority=0.5,
        zone_id=f.zone_b,
    )
    assert (
        client.post(
            f"{BASE}/inventory/{f.stock_b}/receive",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1, "quantity": 10},
            headers=f.auth["coord_inv"],
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/zones/{f.zone_b}/telemetry",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "connectivity_status": "degraded",
                "connectivity_estimate": 0.3,
            },
        ).status_code
        == 200
    )
    ok = client.post(
        f"{BASE}/plans/{p4}/execute",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "volunteer_id": f.ids["vol_a"],
        },
        headers=f.auth["coord_inv"],
    )
    assert ok.status_code == 200, ok.text


def test_expired_and_unsuitable_stock_excluded_and_pre_pickup_expiry(client, ops, item):
    f = ops
    # Replace stock_a with multi-lot inventory:
    # Lot-Expired (30, expired), Lot-Valid (50, valid), Lot-Damaged (20, damaged).
    assert (
        client.post(
            f"{BASE}/inventory/{f.stock_a}/adjust",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "kind": "loss",
                "delta": -100,
                "reason": "Reset unlotted stock for lot test",
            },
            headers=f.auth["coord_inv"],
        ).status_code
        == 200
    )
    past = stamp(now() - timedelta(days=2))
    future = stamp(now() + timedelta(days=30))
    for i, (code, qty, exp, suit) in enumerate(
        [
            ("LOT-EXP", 30, past, "suitable"),
            ("LOT-GOOD", 50, future, "suitable"),
            ("LOT-BAD", 20, future, "damaged"),
        ],
        start=2,
    ):
        assert (
            client.post(
                f"{BASE}/inventory",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": i,
                    "warehouse_id": f.wh_a,
                    "resource_id": f.res_water,
                    "quantity": qty,
                    "lot_code": code,
                    "expires_at": exp,
                    "suitability": suit,
                },
                headers=f.auth["coord_inv"],
            ).status_code
            == 200
        )

    detail = client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()
    assert detail["on_hand"] == 100
    assert detail["available"] == 100
    assert detail["allocatable"] == 50

    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_water, "quantity": 60, "unit": "mL"}]
    )
    snap = client.get(f"{BASE}/allocation-snapshot", params={"warehouse_id": f.wh_a}).json()
    w_view = next(s for s in snap["inventory"] if s["stock_id"] == f.stock_a)
    assert w_view["allocatable"] == 50 and w_view["expired_or_unsuitable"] == 50
    assert snap["recommendations"][0]["quantity"] == 50

    # Attempting to reserve 60 directly fails (cannot pull expired/damaged lots).
    assert (
        client.post(
            f"{BASE}/allocations/reserve",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "incident_id": inc_id,
                "items": [
                    {
                        "warehouse_id": f.wh_a,
                        "resource_id": f.res_water,
                        "quantity": 60,
                        "unit": "mL",
                    }
                ],
            },
            headers=f.auth["coord_inv"],
        ).status_code
        == 409
    )

    # Reserving 40 draws strictly from LOT-GOOD.
    res = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "volunteer_id": f.ids["vol_a"],
            "items": [
                {"warehouse_id": f.wh_a, "resource_id": f.res_water, "quantity": 40, "unit": "mL"}
            ],
        },
        headers=f.auth["coord_inv"],
    )
    assert res.status_code == 200
    aid = res.json()["assignment_ids"][0]
    adet = client.get(f"{BASE}/assignments/{aid}", headers=f.auth["vol_a"]).json()
    assert adet["items"][0]["lots"][0]["lot_code"] == "LOT-GOOD"
    good_lot_id = adet["items"][0]["lots"][0]["lot_id"]

    # If LOT-GOOD becomes spoiled/expired BEFORE pickup, adjust flags assignment reconciliation_required & releases reserve.
    st_now = client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()
    adj = client.post(
        f"{BASE}/inventory/{f.stock_a}/adjust",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": st_now["version"],
            "kind": "expire",
            "lot_id": good_lot_id,
            "suitability": "expired",
            "reason": "Cold-chain failed prior to pickup",
        },
        headers=f.auth["coord_inv"],
    )
    assert adj.status_code == 200
    assert str(aid) in adj.json()["affected_assignment_ids"]
    adet_after = client.get(f"{BASE}/assignments/{aid}", headers=f.auth["coord_inv"]).json()
    assert adet_after["lifecycle_status"] == "reconciliation_required"
    assert adet_after["items"][0]["reserved_qty"] == 0
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/pickup",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": adet_after["version"],
            },
            headers=f.auth["vol_a"],
        ).status_code
        == 409
    )


def test_silent_zone_reaches_arpit_allocation_and_blocked_hazards(client, engine, ops, item):
    f = ops
    # Silent zone_b has confirmed connectivity loss and zero citizen reports.
    assert (
        client.put(
            f"{BASE}/zones/{f.zone_b}/telemetry",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "population_estimate": 1500,
                "hazard_severity": 0.85,
                "connectivity_status": "confirmed_loss",
                "connectivity_estimate": 0.1,
                "evidence_coverage": 0.6,
            },
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/zones/{f.zone}/telemetry",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "population_estimate": 800,
                "hazard_severity": 0.85,
                "connectivity_status": "confirmed_loss",
                "connectivity_estimate": 0.15,
                "last_observation_at": stamp(now()),
                "evidence_coverage": 0.7,
            },
        ).status_code
        == 200
    )
    assert client.post(f"{BASE}/zones/assess", json={"schema_version": 1}).status_code == 200

    inc_a, _ = _create_confirmed_incident(
        client,
        f,
        item,
        [{"resource_id": f.res_water, "quantity": 10, "unit": "mL"}],
        priority=0.65,
        zone_id=f.zone,
    )
    snap = client.get(f"{BASE}/allocation-snapshot", params={"warehouse_id": f.wh_a}).json()
    # Zone-Alpha's recommendation from Arpit's engine received silent-zone context and critical pass!
    rec_reasons = snap["recommendations"][0]["reasons"]
    assert any("Silent-zone assessment" in r for r in rec_reasons)
    assert any("Critical request" in r for r in rec_reasons)
    # Zone-Beta has 0 incidents yet stays visible in unmet_escalations for outreach/contingency!
    assert any(e.get("zone_id") == f.zone_b for e in snap["unmet_escalations"])

    # Blocked hazard in Zone-Alpha excludes inc_a via Arpit's reachable constraint!
    with write(engine) as s:
        s.execute(
            v2.hazards.insert().values(
                disaster_id=SCOPE,
                hazard_id=uid(),
                zone_id=f.zone,
                status="blocked",
                updated_at=stamp(now()),
            )
        )
    blocked_snap = client.get(f"{BASE}/allocation-snapshot", params={"warehouse_id": f.wh_a}).json()
    assert not blocked_snap["recommendations"]
    assert any(
        e.get("incident_id") == inc_a and e.get("reachable") is False
        for e in blocked_snap["unmet_escalations"]
    )


def test_medical_safeguard_and_no_arbitrary_status(client, ops, item):
    f = ops
    pol = client.put(
        f"{BASE}/resources/{f.res_med}/policy",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 0,
            "category": "medical",
            "restricted_medical": True,
            "reason": "Cold-chain insulin requires clinical triage authorization",
        },
        headers=f.auth["coord_inv"],
    )
    assert pol.status_code == 200
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_med, "quantity": 10, "unit": "mL"}]
    )

    plan_id = uid()
    prop = client.post(
        f"{BASE}/allocations/propose",
        json={"schema_version": 1, "plan_id": plan_id, "warehouse_id": f.wh_a},
    )
    assert prop.status_code == 200 and prop.json()["requires_medical_review"] is True

    # Cannot execute medical resource allocation without explicit clinical/human approval reason.
    no_med = client.post(
        f"{BASE}/plans/{plan_id}/execute",
        json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
        headers=f.auth["coord_inv"],
    )
    assert (
        no_med.status_code == 409 and no_med.json()["error"]["code"] == "medical_approval_required"
    )

    ok_med = client.post(
        f"{BASE}/plans/{plan_id}/execute",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "volunteer_id": f.ids["vol_a"],
            "medical_approval_reason": "Clinician verified Type-1 patient manifest",
        },
        headers=f.auth["coord_inv"],
    )
    assert ok_med.status_code == 200
    aid = ok_med.json()["assignment_ids"][0]
    # Direct arbitrary status override endpoint does not exist.
    assert (
        client.put(
            f"{BASE}/assignments/{aid}/status",
            json={"status": "fully_delivered"},
            headers=f.auth["coord_inv"],
        ).status_code
        == 404
    )


def test_full_custody_lifecycle_100_reserve_40_pickup_40_deliver_25_return_15(
    client, engine, ops, item
):
    f = ops
    # Starting balance: 100 Blankets in stock_piece.
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_piece, "quantity": 40, "unit": "piece"}]
    )
    plan_id = uid()
    assert (
        client.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": plan_id, "warehouse_id": f.wh_a},
        ).status_code
        == 200
    )

    # Illegal premature delivery before pickup rejected.
    ex = client.post(
        f"{BASE}/plans/{plan_id}/execute",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "volunteer_id": f.ids["vol_a"],
        },
        headers=f.auth["coord_inv"],
    )
    assert ex.status_code == 200
    aid = ex.json()["assignment_ids"][0]
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/deliver",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=f.auth["vol_a"],
        ).status_code
        == 409
    )

    # Partial pickup 15 preserves remaining reservation of 25!
    p1 = client.post(
        f"{BASE}/assignments/{aid}/pickup",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "items": [{"stock_id": f.stock_piece, "quantity": 15, "unit": "piece"}],
        },
        headers=f.auth["vol_a"],
    )
    assert p1.status_code == 200
    st1 = client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()
    assert st1["on_hand"] == 85 and st1["reserved"] == 25 and st1["available"] == 60
    assert (
        p1.json()["items"][0]["reserved_qty"] == 25
        and p1.json()["items"][0]["in_transit_qty"] == 15
    )

    # Complete remaining pickup 25 (with idempotent duplicate check).
    p2_req = {
        "schema_version": 1,
        "request_id": uid(),
        "expected_version": 2,
        "items": [{"stock_id": f.stock_piece, "quantity": 25, "unit": "piece"}],
    }
    p2 = client.post(f"{BASE}/assignments/{aid}/pickup", json=p2_req, headers=f.auth["vol_a"])
    assert p2.status_code == 200
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/pickup", json=p2_req, headers=f.auth["vol_a"]
        ).status_code
        == 200
    )
    st2 = client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()
    assert st2["on_hand"] == 60 and st2["reserved"] == 0 and st2["available"] == 60

    # Explicit dispatch -> in_transit.
    disp = client.post(
        f"{BASE}/assignments/{aid}/dispatch",
        json={"schema_version": 1, "request_id": uid(), "expected_version": 3},
        headers=f.auth["vol_a"],
    )
    assert disp.status_code == 200 and disp.json()["lifecycle_status"] == "in_transit"

    # Deliver 10 then 15 (= 25 delivered), leaving 15 in transit; warehouse on_hand stays 60!
    d1 = client.post(
        f"{BASE}/assignments/{aid}/deliver",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 4,
            "items": [{"stock_id": f.stock_piece, "quantity": 10, "unit": "piece"}],
        },
        headers=f.auth["vol_a"],
    )
    assert d1.status_code == 200 and d1.json()["lifecycle_status"] == "partially_delivered"
    d2 = client.post(
        f"{BASE}/assignments/{aid}/deliver",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 5,
            "items": [{"stock_id": f.stock_piece, "quantity": 15, "unit": "piece"}],
        },
        headers=f.auth["vol_a"],
    )
    assert d2.status_code == 200
    assert (
        d2.json()["items"][0]["delivered_qty"] == 25
        and d2.json()["items"][0]["in_transit_qty"] == 15
    )
    assert (
        client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()[
            "on_hand"
        ]
        == 60
    )

    # Excess delivery (16 > 15) rejected!
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/deliver",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 6,
                "items": [{"stock_id": f.stock_piece, "quantity": 16, "unit": "piece"}],
            },
            headers=f.auth["vol_a"],
        ).status_code
        == 409
    )

    # Return 15 physically back to warehouse; repeated return never inflates stock!
    ret_req = {
        "schema_version": 1,
        "request_id": uid(),
        "expected_version": 6,
        "items": [{"stock_id": f.stock_piece, "quantity": 15, "unit": "piece"}],
    }
    ret1 = client.post(f"{BASE}/assignments/{aid}/return", json=ret_req, headers=f.auth["vol_a"])
    assert ret1.status_code == 200 and ret1.json()["lifecycle_status"] == "returned"
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/return", json=ret_req, headers=f.auth["vol_a"]
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/return",
            json={**ret_req, "request_id": uid(), "expected_version": 7},
            headers=f.auth["vol_a"],
        ).status_code
        == 409
    )

    # Final expected Section 17 accounting: 75 at warehouse, 25 delivered, 0 reserved, 0 in transit.
    final_stock = client.get(
        f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]
    ).json()
    final_assign = client.get(f"{BASE}/assignments/{aid}", headers=f.auth["coord_inv"]).json()
    assert final_stock["on_hand"] == 75
    assert final_stock["reserved"] == 0
    assert final_stock["available"] == 75
    assert final_assign["items"][0]["delivered_qty"] == 25
    assert final_assign["items"][0]["returned_qty"] == 15
    assert final_assign["items"][0]["in_transit_qty"] == 0
    assert final_assign["items"][0]["reserved_qty"] == 0
    assert len(final_stock["movements"]) == 6
    assert [m["kind"] for m in final_stock["movements"]] == [
        "reserve",
        "pickup",
        "pickup",
        "deliver_custody",
        "deliver_custody",
        "return",
    ]


def test_pre_and_post_pickup_cancellation_and_ownership(client, ops, item):
    f = ops
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_piece, "quantity": 40, "unit": "piece"}]
    )

    # 1. Pre-pickup cancel releases stock once and reopens unmet demand.
    ex1 = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "volunteer_id": f.ids["vol_a"],
            "items": [
                {
                    "warehouse_id": f.wh_a,
                    "resource_id": f.res_piece,
                    "quantity": 40,
                    "unit": "piece",
                }
            ],
        },
        headers=f.auth["coord_inv"],
    )
    aid1 = ex1.json()["assignment_ids"][0]
    # Wrong volunteer vol_b cannot view or pick up vol_a's assignment.
    assert client.get(f"{BASE}/assignments/{aid1}", headers=f.auth["vol_b"]).status_code == 404
    assert (
        client.post(
            f"{BASE}/assignments/{aid1}/pickup",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=f.auth["vol_b"],
        ).status_code
        == 404
    )

    c_req = {
        "schema_version": 1,
        "request_id": uid(),
        "expected_version": 1,
        "reason": "Route washed out",
    }
    c1 = client.post(f"{BASE}/assignments/{aid1}/cancel", json=c_req, headers=f.auth["coord_inv"])
    assert c1.status_code == 200 and c1.json()["lifecycle_status"] == "cancelled"
    assert (
        client.post(
            f"{BASE}/assignments/{aid1}/cancel", json=c_req, headers=f.auth["coord_inv"]
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/assignments/{aid1}/cancel",
            json={**c_req, "request_id": uid(), "expected_version": 2},
            headers=f.auth["coord_inv"],
        ).status_code
        == 409
    )
    st = client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()
    assert st["on_hand"] == 100 and st["reserved"] == 0
    assert (
        client.get(f"{BASE}/allocation-snapshot", params={"warehouse_id": f.wh_a}).json()[
            "confirmed_demand"
        ][0]["outstanding_quantity"]
        == 40
    )

    # 2. Post-pickup cancellation NEVER fabricates returned stock and enters reconciliation_required.
    ex2 = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "volunteer_id": f.ids["vol_a"],
            "items": [
                {
                    "warehouse_id": f.wh_a,
                    "resource_id": f.res_piece,
                    "quantity": 40,
                    "unit": "piece",
                }
            ],
        },
        headers=f.auth["coord_inv"],
    )
    aid2 = ex2.json()["assignment_ids"][0]
    assert (
        client.post(
            f"{BASE}/assignments/{aid2}/pickup",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=f.auth["vol_a"],
        ).status_code
        == 200
    )
    post_c = client.post(
        f"{BASE}/assignments/{aid2}/cancel",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 2,
            "reason": "Road closed ahead",
        },
        headers=f.auth["coord_inv"],
    )
    assert (
        post_c.status_code == 200 and post_c.json()["lifecycle_status"] == "reconciliation_required"
    )
    st_mid = client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()
    assert st_mid["on_hand"] == 60 and st_mid["reserved"] == 0

    # Actual return of 15 + audited reconciliation of 25 lost closes custody cleanly!
    assert (
        client.post(
            f"{BASE}/assignments/{aid2}/return",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "items": [{"stock_id": f.stock_piece, "quantity": 15, "unit": "piece"}],
            },
            headers=f.auth["vol_a"],
        ).status_code
        == 200
    )
    rec = client.post(
        f"{BASE}/assignments/{aid2}/reconcile",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 4,
            "reason": "25 blankets lost crossing swollen stream",
            "items": [{"stock_id": f.stock_piece, "lost_quantity": 25, "unit": "piece"}],
        },
        headers=f.auth["coord_inv"],
    )
    assert rec.status_code == 200 and rec.json()["items"][0]["in_transit_qty"] == 0
    assert (
        client.get(f"{BASE}/inventory/{f.stock_piece}", headers=f.auth["coord_inv"]).json()[
            "on_hand"
        ]
        == 75
    )


def test_physical_reconciliation_transfer_and_db_restart(client, engine, settings, ops, item):
    f = ops
    # Reserve 40 from 100 Water, then record damage of -70 (leaving 30 on hand < 40 reserved!).
    inc_id, _ = _create_confirmed_incident(
        client, f, item, [{"resource_id": f.res_water, "quantity": 40, "unit": "mL"}]
    )
    ex = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc_id,
            "volunteer_id": f.ids["vol_a"],
            "items": [
                {"warehouse_id": f.wh_a, "resource_id": f.res_water, "quantity": 40, "unit": "mL"}
            ],
        },
        headers=f.auth["coord_inv"],
    )
    aid = ex.json()["assignment_ids"][0]
    dmg = client.post(
        f"{BASE}/inventory/{f.stock_a}/adjust",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 2,
            "kind": "damage",
            "delta": -70,
            "reason": "Pallet crushed by falling debris",
        },
        headers=f.auth["coord_inv"],
    )
    assert dmg.status_code == 200
    dmg_json = dmg.json()
    assert dmg_json["on_hand"] == 30 and dmg_json["reserved"] == 30
    assert str(aid) in dmg_json["affected_assignment_ids"]
    assert (
        client.get(f"{BASE}/assignments/{aid}", headers=f.auth["coord_inv"]).json()[
            "lifecycle_status"
        ]
        == "reconciliation_required"
    )

    # Audited cross-warehouse transfer from Wh B (70) -> Wh A (20).
    tr = client.post(
        f"{BASE}/inventory/{f.stock_b}/transfer",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "destination_warehouse_id": f.wh_a,
            "quantity": 20,
            "unit": "mL",
            "reason": "Rebalance emergency stock to Depot-A",
        },
        headers=f.auth["coord_inv"],
    )
    assert tr.status_code == 200
    assert (
        client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"]).json()["on_hand"]
        == 50
    )
    assert (
        client.get(f"{BASE}/inventory/{f.stock_b}", headers=f.auth["coord_inv"]).json()["on_hand"]
        == 50
    )

    # Audited restock, count_adjustment, and duplicate JSON key rejection.
    rst = client.post(
        f"{BASE}/inventory/{f.stock_b}/adjust",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 2,
            "kind": "restock",
            "delta": 15,
            "reason": "Evening convoy arrival",
        },
        headers=f.auth["coord_inv"],
    )
    assert rst.status_code == 200 and rst.json()["on_hand"] == 65
    cnt = client.post(
        f"{BASE}/inventory/{f.stock_b}/adjust",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 3,
            "kind": "count_adjustment",
            "delta": -5,
            "reason": "Physical shelf cycle recount",
        },
        headers=f.auth["coord_inv"],
    )
    assert cnt.status_code == 200 and cnt.json()["on_hand"] == 60
    dup = client.post(
        f"{BASE}/inventory/{f.stock_b}/receive",
        content='{"schema_version":1,"request_id":"'
        + uid()
        + '","expected_version":4,"quantity":1,"quantity":2}',
        headers={**f.auth["coord_inv"], "Content-Type": "application/json"},
    )
    assert dup.status_code == 422

    # Dispose DB engine & create fresh engine + client to verify persistence across process restart.
    before_ledger = rows(engine, v6.stock_ledger)
    before_mv = rows(engine, v2.movements)
    before_cust = rows(engine, v6.assignment_item_custody)
    engine.dispose()

    restarted_engine = database(settings)
    with TestClient(create_app(settings)) as fresh_client:
        fresh_inv = fresh_client.get(f"{BASE}/inventory/{f.stock_a}", headers=f.auth["coord_inv"])
        assert fresh_inv.status_code == 200 and fresh_inv.json()["on_hand"] == 50
        assert rows(restarted_engine, v6.stock_ledger) == before_ledger
        assert rows(restarted_engine, v2.movements) == before_mv
        assert rows(restarted_engine, v6.assignment_item_custody) == before_cust
    restarted_engine.dispose()
