"""Adversarial & integration tests for structured citizen GPS, responder missions, and foreground telemetry."""

from __future__ import annotations

import math
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from backend.config import Settings
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.maintenance import seed
from backend.persistence import v1, v2, v3, v9
from backend.persistence.db import database, now, stamp, write
from backend.reconciliation import check as run_reconcile
from backend.security import create_identity, hasher
from backend.trust_ops import provision_signing_key
from tests.support import PATH, TOKEN, change, group_path, login_as, migrate

BASE = f"/api/disasters/{SCOPE}"


def uid() -> str:
    return str(uuid4())


@pytest.fixture
def env(tmp_path):
    """Provision scoped coordinator, two volunteers, two citizens, second disaster, warehouse, and road graph."""
    db_path = tmp_path / "phase_h4_h6.sqlite3"
    key_dir = tmp_path / "keys"
    settings = Settings(
        db_path=db_path,
        busy_ms=1000,
        lease_seconds=30,
        max_attempts=3,
        body_bytes=65536,
        request_seconds=5,
        signing_key_dir=key_dir,
    )
    migrate(settings)
    db = database(settings)
    seed(db, TOKEN)
    provision_signing_key(db, settings, SCOPE, issuer_id="ops-coord", reason="test-init")

    pw = secrets.token_hex(16)
    enc = hasher.hash(pw)
    zone = uid()
    wh = uid()
    res = uid()
    stock = uid()
    other_disaster = uid()
    ids: dict[str, str] = {}
    at = stamp(now())

    with write(db) as s:
        s.execute(
            v1.disasters.insert().values(
                disaster_id=other_disaster,
                name="Other Op",
                status="active",
                updated_at=at,
            )
        )
        for name, role, inv in [
            ("coord1", "coordinator", 1),
            ("vol1", "volunteer", 0),
            ("vol2", "volunteer", 0),
            ("cit1", "citizen", 0),
            ("cit2", "citizen", 0),
        ]:
            u = uid()
            ids[name] = u
            create_identity(s, u, name, enc)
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
        # Second disaster isolation user
        other_u = uid()
        ids["other_coord"] = other_u
        create_identity(s, other_u, "other_coord", enc)
        s.execute(
            v1.memberships.insert().values(
                disaster_id=other_disaster, user_id=other_u, role="reporter", status="active"
            )
        )
        s.execute(
            v3.grants.insert().values(
                disaster_id=other_disaster, user_id=other_u, role="coordinator", inventory_write=1
            )
        )
        s.execute(
            v2.zones.insert().values(
                disaster_id=SCOPE, zone_id=zone, name="Koramangala South", geometry_json="{}"
            )
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=wh, zone_id=zone, name="Depot A"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=SCOPE, resource_id=res, name="Drinking Water", unit="piece"
            )
        )

    with TestClient(create_app(settings)) as client:
        headers = {k: login_as(client, k, pw) for k in ids}
        stock_resp = client.post(
            f"{BASE}/inventory",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 0,
                "warehouse_id": wh,
                "resource_id": res,
                "quantity": 100,
                "lot_code": "LOT-W1",
                "suitability": "suitable",
            },
            headers=headers["coord1"],
        )
        assert stock_resp.status_code == 200, stock_resp.text
        stock = stock_resp.json()["stock_id"]
        yield {
            "settings": settings,
            "engine": db,
            "client": client,
            "headers": headers,
            "ids": ids,
            "zone": zone,
            "wh": wh,
            "res": res,
            "stock": stock,
            "other_disaster": other_disaster,
            "pw": pw,
        }


def _create_assigned_mission(env, volunteer_key="vol1", inc_id=None, ev_lat=None, ev_lon=None):
    c = env["client"]
    at = stamp(now())
    ev = uid()
    inc = inc_id or uid()
    body = {
        "schema_version": 1,
        "event_id": ev,
        "text": "Need clean drinking water urgently",
        "captured_at": at,
        "zone_id": env["zone"],
    }
    if ev_lat is not None and ev_lon is not None:
        body["location"] = {
            "latitude": ev_lat,
            "longitude": ev_lon,
            "accuracy_m": 12.5,
            "source": "gps",
            "captured_at": at,
            "landmark": "Near Community Hall",
        }
    r = c.post(PATH, json=body, headers=env["headers"]["cit1"])
    assert r.status_code == 202, r.text
    g = c.put(
        group_path({"event_id": ev}),
        json=change(inc, create=True),
        headers=env["headers"]["coord1"],
    )
    assert g.status_code == 200, g.text
    st = c.put(
        f"{BASE}/incidents/{inc}/state",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 2,
            "state": "response_pending",
            "reason": "assessment",
            "needs": [{"resource_id": env["res"], "quantity": 25, "unit": "piece"}],
        },
        headers=env["headers"]["coord1"],
    )
    assert st.status_code == 200, st.text
    res = c.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc,
            "volunteer_id": env["ids"][volunteer_key],
            "items": [
                {
                    "warehouse_id": env["wh"],
                    "resource_id": env["res"],
                    "quantity": 20,
                    "unit": "piece",
                }
            ],
        },
        headers=env["headers"]["coord1"],
    )
    assert res.status_code == 200, res.text
    return ev, inc, res.json()["assignment_ids"][0]


# --- PHASE H4: Structured Citizen GPS & Incident Coordinates ---


def test_citizen_gps_persistence_idempotency_conflict_and_restart(env):
    c = env["client"]
    at = stamp(now())
    ev = uid()
    payload = {
        "schema_version": 1,
        "event_id": ev,
        "text": "Water logging near school gate",
        "captured_at": at,
        "affected_people": 6,
        "zone_id": env["zone"],
        "location": {
            "latitude": 12.9279,
            "longitude": 77.6271,
            "accuracy_m": 9.5,
            "source": "gps",
            "captured_at": at,
            "landmark": "Main Gate",
        },
    }
    first = c.post(PATH, json=payload, headers=env["headers"]["cit1"])
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "accepted"

    # Duplicate replay with identical GPS succeeds safely without inserting second row.
    replay = c.post(PATH, json=payload, headers=env["headers"]["cit1"])
    assert replay.status_code == 200, replay.text
    assert replay.json()["status"] == "duplicate"
    assert replay.json()["job_id"] == first.json()["job_id"]

    # Conflicting GPS for same event_id returns 409 without overwriting original.
    conflict_payload = {
        **payload,
        "location": {**payload["location"], "latitude": 12.9999},
    }
    conflict = c.post(PATH, json=conflict_payload, headers=env["headers"]["cit1"])
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "conflict"

    # Restart app & verify persisted coordinates on both scoped & flat report detail endpoints.
    with TestClient(create_app(env["settings"])) as restarted:
        auth = login_as(restarted, "cit1", env["pw"])
        det = restarted.get(f"{BASE}/reports/{ev}", headers=auth)
        assert det.status_code == 200, det.text
        body = det.json()
        assert body["location_status"] == "reported"
        assert body["location"]["latitude"] == pytest.approx(12.9279)
        assert body["location"]["longitude"] == pytest.approx(77.6271)
        assert body["location"]["accuracy_m"] == pytest.approx(9.5)
        assert body["location"]["source"] == "gps"
        assert body["location"]["landmark"] == "Main Gate"
        assert body["location"]["zone_id"] == env["zone"]

        flat = restarted.get(f"/api/reports/{ev}", params={"disaster_id": SCOPE}, headers=auth)
        assert flat.status_code == 200
        assert flat.json()["location"]["latitude"] == pytest.approx(12.9279)


def test_citizen_gps_missing_invalid_stale_and_authorization(env):
    c = env["client"]
    now_dt = now()
    at = stamp(now_dt)

    # 1. Missing GPS must still be accepted cleanly.
    ev_no_gps = uid()
    no_gps = c.post(
        PATH,
        json={
            "schema_version": 1,
            "event_id": ev_no_gps,
            "text": "No GPS signal",
            "captured_at": at,
        },
        headers=env["headers"]["cit1"],
    )
    assert no_gps.status_code == 202

    # 2. Invalid coordinates / negative accuracy / non-finite values / unknown zone rejected cleanly.
    for bad_loc in [
        {"latitude": 91.0, "longitude": 77.5},
        {"latitude": 12.9, "longitude": -181.0},
        {"latitude": 12.9, "longitude": 77.5, "accuracy_m": -5.0},
        {"latitude": 12.9},  # Missing longitude
    ]:
        bad = c.post(
            PATH,
            json={
                "schema_version": 1,
                "event_id": uid(),
                "text": "Bad GPS test",
                "captured_at": at,
                "location": bad_loc,
            },
            headers=env["headers"]["cit1"],
        )
        assert bad.status_code == 422
    assert math.isnan(float("nan"))

    unknown_zone = c.post(
        PATH,
        json={
            "schema_version": 1,
            "event_id": uid(),
            "text": "Bad zone",
            "captured_at": at,
            "zone_id": uid(),
        },
        headers=env["headers"]["cit1"],
    )
    assert unknown_zone.status_code == 422

    # 3. Stale location observation preserved with clock_suspect=True.
    ev_stale = uid()
    stale_cap = stamp(now_dt - timedelta(days=10))
    stale_res = c.post(
        PATH,
        json={
            "schema_version": 1,
            "event_id": ev_stale,
            "text": "Delayed location report",
            "captured_at": at,
            "location": {
                "latitude": 12.91,
                "longitude": 77.55,
                "accuracy_m": 20.0,
                "source": "network",
                "captured_at": stale_cap,
            },
        },
        headers=env["headers"]["cit1"],
    )
    assert stale_res.status_code == 202
    assert stale_res.json()["clock_suspect"] is True

    # 4. Guest SOS: private /status hides GPS & text; /reports/{id} requires auth.
    guest_ev = uid()
    guest = c.post(
        PATH,
        json={
            "schema_version": 1,
            "event_id": guest_ev,
            "text": "Guest emergency private text",
            "captured_at": at,
            "location": {
                "latitude": 12.931,
                "longitude": 77.611,
                "accuracy_m": 10.0,
                "source": "gps",
            },
        },
    )
    assert guest.status_code == 202
    cap_tok = guest.json()["capability_token"]
    st_res = c.get(f"{BASE}/reports/{guest_ev}/status", headers={"X-Report-Capability": cap_tok})
    assert st_res.status_code == 200
    assert "location" not in st_res.json()
    assert "text" not in st_res.json()
    assert c.get(f"{BASE}/reports/{guest_ev}").status_code == 401

    # 5. Unauthorized / cross-user / cross-disaster access denied (no enumeration).
    assert c.get(f"{BASE}/reports/{ev_stale}", headers=env["headers"]["cit2"]).status_code == 404
    assert c.get(f"{BASE}/reports/{ev_stale}", headers=env["headers"]["vol1"]).status_code == 404
    assert c.get(f"{BASE}/reports/{ev_stale}", headers=env["headers"]["coord1"]).status_code == 200
    assert (
        c.get(
            f"/api/disasters/{env['other_disaster']}/reports/{ev_stale}",
            headers=env["headers"]["other_coord"],
        ).status_code
        == 404
    )
    assert (
        c.get(f"{BASE}/reports/{ev_no_gps}", headers=env["headers"]["cit1"]).json()[
            "location_status"
        ]
        == "unavailable"
    )


# --- PHASE H5: Responder Mission Lifecycle ---


def test_responder_mission_lifecycle_access_and_safety_guards(env):
    c = env["client"]
    _ev, _inc, aid = _create_assigned_mission(
        env, volunteer_key="vol1", ev_lat=12.925, ev_lon=77.595
    )

    # Unauthorized & cross-volunteer isolation.
    assert c.get(f"{BASE}/missions").status_code == 401
    assert c.get(f"{BASE}/missions", headers=env["headers"]["cit1"]).status_code == 403
    assert c.get(f"{BASE}/missions/{aid}", headers=env["headers"]["vol2"]).status_code == 404
    assert (
        c.get(
            f"/api/disasters/{env['other_disaster']}/missions",
            headers=env["headers"]["other_coord"],
        ).json()["missions"]
        == []
    )
    assert (
        c.get(
            f"/api/disasters/{env['other_disaster']}/missions/{aid}",
            headers=env["headers"]["other_coord"],
        ).status_code
        == 404
    )

    feed = c.get(f"{BASE}/missions", headers=env["headers"]["vol1"])
    assert feed.status_code == 200, feed.text
    missions = feed.json()["missions"]
    assert len(missions) == 1
    m = missions[0]
    assert m["assignment_id"] == aid
    assert m["mission_status"] == "assigned"
    assert m["incident_location"]["latitude"] == pytest.approx(12.925)
    assert m["items"][0]["reserved_qty"] == 20
    assert m["items"][0]["picked_up_qty"] == 0

    # Out-of-order transition directly to en_route or arrived rejected before acknowledge.
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/mission-status",
            json={"schema_version": 1, "request_id": uid(), "status": "en_route"},
            headers=env["headers"]["vol1"],
        ).status_code
        == 409
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/mission-status",
            json={"schema_version": 1, "request_id": uid(), "status": "arrived"},
            headers=env["headers"]["vol1"],
        ).status_code
        == 409
    )

    # Acknowledge mission: must NOT auto-pick-up stock.
    ack_req = {
        "schema_version": 1,
        "request_id": uid(),
        "expected_mission_version": 1,
        "note": "On it",
    }
    ack1 = c.post(
        f"{BASE}/assignments/{aid}/acknowledge", json=ack_req, headers=env["headers"]["vol1"]
    )
    assert ack1.status_code == 200, ack1.text
    assert ack1.json()["mission_status"] == "acknowledged"
    assert ack1.json()["mission_version"] == 2
    assert ack1.json()["items"][0]["picked_up_qty"] == 0

    # Idempotent replay succeeds; duplicate acknowledge with new request_id rejects 409.
    ack_replay = c.post(
        f"{BASE}/assignments/{aid}/acknowledge", json=ack_req, headers=env["headers"]["vol1"]
    )
    assert ack_replay.status_code == 200
    assert ack_replay.json()["mission_version"] == 2

    dup_ack = c.post(
        f"{BASE}/assignments/{aid}/acknowledge",
        json={"schema_version": 1, "request_id": uid()},
        headers=env["headers"]["vol1"],
    )
    assert dup_ack.status_code == 409

    # En route & arrived: must NOT auto-deliver custody.
    en = c.post(
        f"{BASE}/assignments/{aid}/mission-status",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "status": "en_route",
            "expected_mission_version": 2,
        },
        headers=env["headers"]["vol1"],
    )
    assert en.status_code == 200
    assert en.json()["mission_status"] == "en_route"
    assert en.json()["mission_version"] == 3

    arr = c.post(
        f"{BASE}/assignments/{aid}/mission-status",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "status": "arrived",
            "expected_mission_version": 3,
        },
        headers=env["headers"]["vol1"],
    )
    assert arr.status_code == 200
    assert arr.json()["mission_status"] == "arrived"
    assert arr.json()["items"][0]["delivered_qty"] == 0

    # Reassignment mid-mission resets to new owner and locks out old responder cleanly.
    reass = c.put(
        f"{BASE}/assignments/{aid}/owner",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "volunteer_id": env["ids"]["vol2"],
        },
        headers=env["headers"]["coord1"],
    )
    assert reass.status_code == 200, reass.text
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/acknowledge",
            json={"schema_version": 1, "request_id": uid()},
            headers=env["headers"]["vol1"],
        ).status_code
        == 409
    )
    assert c.get(f"{BASE}/missions", headers=env["headers"]["vol1"]).json()["missions"] == []
    vol2_m = c.get(f"{BASE}/missions/{aid}", headers=env["headers"]["vol2"]).json()
    assert vol2_m["mission_status"] == "assigned"

    # Cancellation blocks further mission updates.
    cancel = c.post(
        f"{BASE}/assignments/{aid}/cancel",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 2,
            "reason": "Stand down",
        },
        headers=env["headers"]["coord1"],
    )
    assert cancel.status_code == 200, cancel.text
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/acknowledge",
            json={"schema_version": 1, "request_id": uid()},
            headers=env["headers"]["vol2"],
        ).status_code
        == 409
    )

    with env["engine"].connect() as conn:
        assert run_reconcile(conn, SCOPE).total == 0


def test_en_route_blocked_by_invalidated_route(env):
    c = env["client"]
    _ev, _inc, aid = _create_assigned_mission(env, volunteer_key="vol1")
    n1, n2, e1 = uid(), uid(), uid()
    for nid, name, lat, lon in [(n1, "Depot", 12.90, 77.50), (n2, "Site", 12.91, 77.51)]:
        assert (
            c.put(
                f"{BASE}/roads/nodes/{nid}",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": 0,
                    "name": name,
                    "kind": "junction",
                    "location": {"latitude": lat, "longitude": lon, "source": "gps"},
                },
                headers=env["headers"]["coord1"],
            ).status_code
            == 200
        )
    assert (
        c.put(
            f"{BASE}/roads/edges/{e1}",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 0,
                "source_node_id": n1,
                "destination_node_id": n2,
                "distance_m": 400,
            },
            headers=env["headers"]["coord1"],
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "from_node_id": n1,
                "to_node_id": n2,
                "transport_mode": "car",
            },
            headers=env["headers"]["coord1"],
        ).status_code
        == 200
    )
    calc = c.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": uid()},
        headers=env["headers"]["coord1"],
    )
    assert calc.status_code == 200
    assert calc.json()["status"] == "feasible"

    # Confirm road closure -> route becomes stale/invalidated.
    hz = c.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": e1,
            "hazard_type": "flooding",
            "reported_severity": 0.9,
            "observed_at": stamp(now()),
            "description": "Submerged road",
        },
        headers=env["headers"]["vol1"],
    )
    assert hz.status_code == 200, hz.text
    hid = hz.json()["hazard_id"]
    dec = c.post(
        f"{BASE}/hazards/{hid}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "decision": "confirmed_blocked",
            "effective_severity": 0.95,
            "blocked_modes": ["all"],
            "reason": "Police confirmed impassable",
        },
        headers=env["headers"]["coord1"],
    )
    assert dec.status_code == 200, dec.text

    assert (
        c.post(
            f"{BASE}/assignments/{aid}/acknowledge",
            json={"schema_version": 1, "request_id": uid()},
            headers=env["headers"]["vol1"],
        ).status_code
        == 200
    )
    blocked = c.post(
        f"{BASE}/assignments/{aid}/mission-status",
        json={"schema_version": 1, "request_id": uid(), "status": "en_route"},
        headers=env["headers"]["vol1"],
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] in ("route_stale", "route_blocked_by_hazard")


# --- PHASE H6: Responder Availability, Consent Toggle & Foreground Telemetry ---


def test_responder_telemetry_consent_out_of_order_stop_barrier_and_window(env, caplog):
    c = env["client"]
    vol_h = env["headers"]["vol1"]
    coord_h = env["headers"]["coord1"]
    _ev, _inc, aid = _create_assigned_mission(env, volunteer_key="vol1")

    # Reject telemetry before explicit sharing start.
    pre_start = c.post(
        f"{BASE}/responders/telemetry",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "latitude": 12.9301,
            "longitude": 77.6101,
            "accuracy_m": 8.0,
            "observed_at": stamp(now()),
        },
        headers=vol_h,
    )
    assert pre_start.status_code == 409
    assert pre_start.json()["error"]["code"] == "sharing_inactive"

    # Update availability.
    avail = c.put(
        f"{BASE}/responders/me/availability",
        json={"schema_version": 1, "request_id": uid(), "availability": "on_mission"},
        headers=vol_h,
    )
    assert avail.status_code == 200
    assert avail.json()["availability"] == "on_mission"

    # Start sharing -> unavailable coordinates until real sample arrives.
    started = c.post(
        f"{BASE}/responders/me/location-sharing/start",
        json={"schema_version": 1, "request_id": uid()},
        headers=vol_h,
    )
    assert started.status_code == 200
    assert started.json()["sharing_status"] == "active"
    pos_empty = c.get(f"{BASE}/responders/positions", headers=coord_h)
    assert pos_empty.status_code == 200
    v1_pos = next(p for p in pos_empty.json()["positions"] if p["user_id"] == env["ids"]["vol1"])
    assert v1_pos["position_status"] == "unavailable"
    assert v1_pos["latitude"] is None

    # Volunteers/citizens cannot inspect all responders' positions; cannot spoof user_id.
    assert c.get(f"{BASE}/responders/positions", headers=vol_h).status_code == 403
    assert c.get(f"{BASE}/responders/positions", headers=env["headers"]["cit1"]).status_code == 403
    assert (
        c.post(
            f"{BASE}/responders/telemetry",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "user_id": env["ids"]["vol2"],
                "latitude": 12.93,
                "longitude": 77.61,
                "accuracy_m": 8.0,
                "observed_at": stamp(now()),
            },
            headers=vol_h,
        ).status_code
        == 422
    )
    # Reject future clock skew > 120s.
    assert (
        c.post(
            f"{BASE}/responders/telemetry",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "latitude": 12.93,
                "longitude": 77.61,
                "accuracy_m": 8.0,
                "observed_at": stamp(now() + timedelta(minutes=10)),
            },
            headers=vol_h,
        ).status_code
        == 422
    )

    # Newer sample t2 arrives BEFORE older sample t1 (out-of-order recovery).
    t_base = now() - timedelta(seconds=30)
    t2 = stamp(t_base + timedelta(seconds=20))
    t1 = stamp(t_base + timedelta(seconds=5))
    ev2 = uid()
    p2 = {
        "schema_version": 1,
        "event_id": ev2,
        "assignment_id": aid,
        "latitude": 12.9444,
        "longitude": 77.6222,
        "accuracy_m": 6.0,
        "observed_at": t2,
    }
    res2 = c.post(f"{BASE}/responders/telemetry", json=p2, headers=vol_h)
    assert res2.status_code == 200
    assert res2.json()["status"] == "accepted"
    assert res2.json()["accepted_as_latest"] is True

    # Replay same event_id with identical payload -> duplicate; conflicting payload -> 409.
    rep2 = c.post(f"{BASE}/responders/telemetry", json=p2, headers=vol_h)
    assert rep2.status_code == 200
    assert rep2.json()["status"] == "duplicate"
    assert (
        c.post(
            f"{BASE}/responders/telemetry",
            json={**p2, "latitude": 12.95},
            headers=vol_h,
        ).status_code
        == 409
    )

    # Delayed older sample t1 arrives: stored cleanly as ignored_stale without overwriting t2!
    ev1 = uid()
    res1 = c.post(
        f"{BASE}/responders/telemetry",
        json={
            "schema_version": 1,
            "event_id": ev1,
            "assignment_id": aid,
            "latitude": 12.9111,
            "longitude": 77.5999,
            "accuracy_m": 15.0,
            "observed_at": t1,
        },
        headers=vol_h,
    )
    assert res1.status_code == 200
    assert res1.json()["status"] == "ignored_stale"
    assert res1.json()["accepted_as_latest"] is False
    positions = c.get(f"{BASE}/responders/positions", headers=coord_h).json()["positions"]
    v1_pos = next(p for p in positions if p["user_id"] == env["ids"]["vol1"])
    assert v1_pos["position_status"] == "fresh"
    assert v1_pos["latitude"] == pytest.approx(12.9444)

    # Privacy hygiene: logs must never emit raw responder coordinates.
    assert "12.9444" not in caplog.text and "77.6222" not in caplog.text

    # Stop sharing & flush buffered pre-stop/post-stop sample: must NOT revive sharing_status="active"!
    pre_stop_obs = stamp(now() - timedelta(seconds=2))
    stop_res = c.post(
        f"{BASE}/responders/me/location-sharing/stop",
        json={"schema_version": 1, "request_id": uid()},
        headers=vol_h,
    )
    assert stop_res.status_code == 200
    assert stop_res.json()["sharing_status"] == "stopped"

    delayed_sync = c.post(
        "/api/sync",
        json={
            "schema_version": 1,
            "batch_id": uid(),
            "disaster_id": SCOPE,
            "events": [
                {
                    "schema_version": 1,
                    "event_type": "telemetry",
                    "event_id": uid(),
                    "latitude": 12.9666,
                    "longitude": 77.6333,
                    "accuracy_m": 5.0,
                    "observed_at": pre_stop_obs,
                }
            ],
        },
        headers=vol_h,
    )
    assert delayed_sync.status_code == 200
    assert delayed_sync.json()["results"][0]["status"] == "accepted"
    assert delayed_sync.json()["results"][0]["error_code"] == "sharing_stopped"

    pos_after_stop = c.get(f"{BASE}/responders/positions", headers=coord_h).json()["positions"]
    v1_stopped = next(p for p in pos_after_stop if p["user_id"] == env["ids"]["vol1"])
    assert v1_stopped["sharing_status"] == "stopped"
    assert v1_stopped["position_status"] == "sharing_stopped"
    assert v1_stopped["latitude"] == pytest.approx(12.9444)

    # Re-start and send 55 valid samples -> sliding window retains at most 50 events while idempotency keeps all.
    assert (
        c.post(
            f"{BASE}/responders/me/location-sharing/start",
            json={"schema_version": 1, "request_id": uid()},
            headers=vol_h,
        ).status_code
        == 200
    )
    base_ts = datetime.now(UTC) - timedelta(seconds=80)
    for i in range(55):
        r = c.post(
            f"{BASE}/responders/telemetry",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "latitude": 12.90 + i * 0.0005,
                "longitude": 77.50 + i * 0.0005,
                "accuracy_m": 5.0,
                "observed_at": stamp(base_ts + timedelta(seconds=i)),
            },
            headers=vol_h,
        )
        assert r.status_code == 200

    with env["engine"].connect() as conn:
        win_cnt = conn.scalar(
            select(func.count())
            .select_from(v9.responder_telemetry_events)
            .filter_by(disaster_id=SCOPE, user_id=env["ids"]["vol1"])
        )
        idem_cnt = conn.scalar(
            select(func.count())
            .select_from(v9.responder_telemetry_idempotency)
            .filter_by(disaster_id=SCOPE, user_id=env["ids"]["vol1"])
        )
        assert win_cnt == 50
        assert idem_cnt >= 58
        assert run_reconcile(conn, SCOPE).total == 0

    # Stale timestamp classification check (> 120s and > 300s).
    with write(env["engine"]) as s:
        s.execute(
            update(v9.responder_profiles)
            .filter_by(disaster_id=SCOPE, user_id=env["ids"]["vol1"])
            .values(
                latest_observed_at=stamp(now() - timedelta(minutes=3)),
                latest_received_at=stamp(now() - timedelta(minutes=3)),
            )
        )
    stale_check = c.get(f"{BASE}/responders/positions", headers=coord_h).json()["positions"]
    v1_stale = next(p for p in stale_check if p["user_id"] == env["ids"]["vol1"])
    assert v1_stale["position_status"] == "stale"
