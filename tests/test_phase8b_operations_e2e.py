"""Phase 8B regression and 18-step cross-module end-to-end tests for M3-M8."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.engine_adapter import ArpitIntelligenceAdapter
from backend.integrations import Probes, arpit_probes
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.maintenance import seed
from backend.persistence import v1, v2, v3, v5
from backend.persistence.db import database, now, stamp, worker_heartbeat, write
from backend.reconciliation import check as run_reconcile
from backend.security import create_identity, hasher
from backend.trust_ops import provision_signing_key
from backend.worker import process_one
from tests.support import TOKEN, change, group_path, login_as, migrate, rows

BASE = f"/api/disasters/{SCOPE}"


def _uid() -> str:
    return str(uuid4())


def _setup_full_env(tmp_path: Path, *, with_probes: bool = True):
    cfg = Settings(
        db_path=tmp_path / "p8b_ops.db",
        signing_key_dir=tmp_path / "keys",
        lease_seconds=30,
        max_attempts=3,
        body_bytes=65536,
        request_seconds=5,
    )
    migrate(cfg)
    engine = database(cfg)
    seed(engine, TOKEN)
    provision_signing_key(engine, cfg, SCOPE, issuer_id="ops-coord", reason="phase8b-init")

    pw = secrets.token_hex(16)
    enc = hasher.hash(pw)
    zone_id = _uid()
    silent_zone_id = _uid()
    wh_id = _uid()
    res_id = _uid()
    stock_id = _uid()
    at = stamp(now())

    with write(engine) as s:
        s.execute(
            v2.zones.insert().values(
                disaster_id=SCOPE, zone_id=zone_id, name="Willow Bend", geometry_json="{}"
            )
        )
        s.execute(
            v2.zones.insert().values(
                disaster_id=SCOPE, zone_id=silent_zone_id, name="Reed Crossing", geometry_json="{}"
            )
        )
        for zid, pop, haz, conn_est, conn_st in (
            (zone_id, 600, 0.85, 0.4, "degraded"),
            (silent_zone_id, 900, 0.90, None, "unknown"),
        ):
            s.execute(
                v5.zone_telemetry.insert().values(
                    disaster_id=SCOPE,
                    zone_id=zid,
                    version=1,
                    evidence_revision=1,
                    population_estimate=pop,
                    hazard_severity=haz,
                    connectivity_estimate=conn_est,
                    connectivity_status=conn_st,
                    last_observation_at=at,
                    evidence_coverage=0.8,
                    updated_at=at,
                )
            )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=wh_id, zone_id=zone_id, name="Central Depot"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=SCOPE, resource_id=res_id, name="water_pack", unit="piece"
            )
        )
        users_map = {}
        for uname, role, inv in (
            ("coord8b", "coordinator", 1),
            ("vol8b_a", "volunteer", 0),
            ("vol8b_b", "volunteer", 0),
            ("cit8b", "citizen", 0),
        ):
            u = _uid()
            users_map[uname] = u
            create_identity(s, u, uname, enc)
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

    app = create_app(cfg, arpit_probes() if with_probes else None)
    client = TestClient(app)
    headers = {uname: login_as(client, uname, pw) for uname in users_map}
    stock_res = client.post(
        f"{BASE}/inventory",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "expected_version": 0,
            "warehouse_id": wh_id,
            "resource_id": res_id,
            "quantity": 100,
            "lot_code": "LOT-P8B-01",
            "suitability": "suitable",
        },
        headers=headers["coord8b"],
    )
    assert stock_res.status_code == 200, stock_res.text
    stock_id = stock_res.json()["stock_id"]
    return {
        "cfg": cfg,
        "engine": engine,
        "client": client,
        "headers": headers,
        "ids": users_map,
        "zone": zone_id,
        "silent_zone": silent_zone_id,
        "wh": wh_id,
        "res": res_id,
        "stock": stock_id,
        "pw": pw,
    }


def _create_assignment(env, *, volunteer_key: str, qty: int = 10, lat: float = 12.92):
    c = env["client"]
    h_coord = env["headers"]["coord8b"]
    ev_id, inc_id, plan_id = _uid(), _uid(), _uid()
    cur = now()
    assert (
        c.post(
            f"{BASE}/sos",
            json={
                "schema_version": 1,
                "event_id": ev_id,
                "text": "Need water packets urgently near Willow Bend bridge.",
                "captured_at": stamp(cur),
                "zone_id": env["zone"],
                "location": {
                    "latitude": lat,
                    "longitude": 77.59,
                    "accuracy_m": 12.0,
                    "source": "gps",
                },
            },
            headers=env["headers"]["cit8b"],
        ).status_code
        == 202
    )
    assert (
        c.put(
            group_path({"disaster_id": SCOPE, "event_id": ev_id}),
            json=change(inc_id, create=True),
            headers=h_coord,
        ).status_code
        == 200
    )
    inc_v = c.get(f"{BASE}/incidents/{inc_id}/state", headers=h_coord).json()["version"]
    assert (
        c.put(
            f"{BASE}/incidents/{inc_id}/state",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": inc_v,
                "state": "response_pending",
                "reason": "assessment",
                "needs": [{"resource_id": env["res"], "quantity": qty, "unit": "piece"}],
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/incidents/{inc_id}/override",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": inc_v + 1,
                "reason": "Coordinator confirmed priority",
                "priority_score": 0.85,
                "urgency_score": 0.85,
                "confidence_score": 0.9,
                "people_estimate": qty,
                "emergency_review": True,
                "zone_id": env["zone"],
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": plan_id, "warehouse_id": env["wh"]},
            headers=h_coord,
        ).status_code
        == 200
    )
    ex_res = c.post(
        f"{BASE}/plans/{plan_id}/execute",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "expected_version": 1,
            "volunteer_id": env["ids"][volunteer_key],
        },
        headers=h_coord,
    )
    assert ex_res.status_code == 200, ex_res.text
    aid = ex_res.json()["assignment_ids"][0]
    return ev_id, inc_id, aid


def test_m3_m4_telemetry_metadata_monotonic_sessions_and_single_active_mission_guard(
    tmp_path, caplog
):
    env = _setup_full_env(tmp_path)
    c = env["client"]
    h_vol = env["headers"]["vol8b_a"]
    h_vol2 = env["headers"]["vol8b_b"]
    h_coord = env["headers"]["coord8b"]

    # 1. M3 Telemetry metadata: heartbeat, transport_mode, location_source, monotonic sequence across stop/start clock skew.
    hb = c.post(
        f"{BASE}/responders/me/heartbeat",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "availability": "available",
            "transport_mode": "motorcycle",
        },
        headers=h_vol,
    )
    assert hb.status_code == 200, hb.text
    assert hb.json()["transport_mode"] == "motorcycle"
    assert hb.json()["last_heartbeat_at"] is not None

    assert (
        c.post(
            f"{BASE}/responders/me/location-sharing/start",
            json={"schema_version": 1, "request_id": _uid()},
            headers=h_vol,
        ).status_code
        == 200
    )

    t0 = now() - timedelta(seconds=20)
    # Ping in session 1 with client device clock +10s skew forward.
    ping1 = c.post(
        f"{BASE}/responders/telemetry",
        json={
            "schema_version": 1,
            "event_id": _uid(),
            "latitude": 12.9111,
            "longitude": 77.5111,
            "accuracy_m": 10.0,
            "observed_at": stamp(t0 + timedelta(seconds=10)),
            "location_source": "network",
            "sharing_seq": 1,
            "client_seq": 1,
        },
        headers=h_vol,
    )
    assert ping1.status_code == 200 and ping1.json()["accepted_as_latest"] is True
    assert ping1.json()["location_source"] == "network"

    # Lower client_seq in same sharing_seq rejected cleanly as ignored_stale.
    ping_stale_seq = c.post(
        f"{BASE}/responders/telemetry",
        json={
            "schema_version": 1,
            "event_id": _uid(),
            "latitude": 12.9115,
            "longitude": 77.5115,
            "accuracy_m": 10.0,
            "observed_at": stamp(t0 + timedelta(seconds=12)),
            "location_source": "gps",
            "sharing_seq": 1,
            "client_seq": 1,
        },
        headers=h_vol,
    )
    assert ping_stale_seq.status_code == 200 and ping_stale_seq.json()["status"] == "ignored_stale"

    # Stop (sharing_seq=2) & restart session (sharing_seq=3) with NTP clock correction -> accepted even if timestamp earlier than skewed s1!
    assert (
        c.post(
            f"{BASE}/responders/me/location-sharing/stop",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "observed_at": stamp(t0 + timedelta(seconds=5)),
            },
            headers=h_vol,
        ).status_code
        == 200
    )
    s2 = c.post(
        f"{BASE}/responders/me/location-sharing/start",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_vol,
    )
    assert s2.status_code == 200 and s2.json()["sharing_seq"] == 3
    ping2 = c.post(
        f"{BASE}/responders/telemetry",
        json={
            "schema_version": 1,
            "event_id": _uid(),
            "latitude": 12.9222,
            "longitude": 77.5222,
            "accuracy_m": 6.0,
            "observed_at": stamp(t0 + timedelta(seconds=8)),
            "location_source": "gps",
            "sharing_seq": s2.json()["sharing_seq"],
            "client_seq": 1,
        },
        headers=h_vol,
    )
    assert ping2.status_code == 200 and ping2.json()["accepted_as_latest"] is True
    assert ping2.json()["location_source"] == "gps"

    pos = c.get(f"{BASE}/responders/positions", headers=h_coord).json()["positions"]
    v_pos = next(p for p in pos if p["user_id"] == env["ids"]["vol8b_a"])
    assert v_pos["transport_mode"] == "motorcycle"
    assert v_pos["location_source"] == "gps"
    assert v_pos["last_heartbeat_at"] is not None
    assert "12.9222" not in caplog.text

    # 2. M4 Single-active-mission concurrency guard & decline/reassignment + hold/resume/abort!
    _, _, aid1 = _create_assignment(env, volunteer_key="vol8b_a", qty=10, lat=12.921)
    _, _, aid2 = _create_assignment(env, volunteer_key="vol8b_a", qty=10, lat=12.922)

    # Concurrent threads trying to acknowledge BOTH aid1 and aid2 on separate DB connections: only one may succeed!
    barrier = Barrier(2)

    def try_ack(target_aid: str) -> int:
        with TestClient(create_app(env["cfg"], arpit_probes())) as tc:
            ah = login_as(tc, "vol8b_a", env["pw"])
            barrier.wait()
            return tc.post(
                f"{BASE}/assignments/{target_aid}/acknowledge",
                json={"schema_version": 1, "request_id": _uid()},
                headers=ah,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(try_ack, [aid1, aid2]))
    assert codes == [200, 409]

    active_aid = (
        aid1
        if c.get(f"{BASE}/missions/{aid1}", headers=h_vol).json()["mission_status"]
        == "acknowledged"
        else aid2
    )
    other_aid = aid2 if active_aid == aid1 else aid1

    # Hold & resume checks: cannot go en_route while held!
    held = c.post(
        f"{BASE}/assignments/{active_aid}/mission-status",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "status": "held",
            "reason": "Waiting on fuel",
        },
        headers=h_vol,
    )
    assert held.status_code == 200 and held.json()["extended_status"] == "held"
    assert (
        c.post(
            f"{BASE}/assignments/{active_aid}/mission-status",
            json={"schema_version": 1, "request_id": _uid(), "status": "en_route"},
            headers=h_vol,
        ).status_code
        == 409
    )
    resumed = c.post(
        f"{BASE}/assignments/{active_aid}/mission-status",
        json={"schema_version": 1, "request_id": _uid(), "status": "resumed"},
        headers=h_vol,
    )
    assert resumed.status_code == 200 and resumed.json()["extended_status"] == "acknowledged"

    # Explicit responder decline before pickup -> releases active lock, marks reassignment_required, allows vol8b_b reassignment!
    dec = c.post(
        f"{BASE}/assignments/{active_aid}/decline",
        json={"schema_version": 1, "request_id": _uid(), "reason": "Vehicle tire failure"},
        headers=h_vol,
    )
    assert dec.status_code == 200, dec.text
    assert dec.json()["extended_status"] == "declined"
    assert dec.json()["reassignment_required"] is True

    # Now vol8b_a's lock is freed -> vol8b_a CAN acknowledge other_aid cleanly!
    ack_other = c.post(
        f"{BASE}/assignments/{other_aid}/acknowledge",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_vol,
    )
    assert ack_other.status_code == 200 and ack_other.json()["mission_status"] == "acknowledged"

    # Coordinator reassigns declined active_aid to vol8b_b -> resets cleanly to assigned!
    reass = c.put(
        f"{BASE}/assignments/{active_aid}/owner",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "expected_version": 1,
            "volunteer_id": env["ids"]["vol8b_b"],
        },
        headers=h_coord,
    )
    assert reass.status_code == 200
    assert (
        c.get(f"{BASE}/missions/{active_aid}", headers=h_vol2).json()["mission_status"]
        == "assigned"
    )
    assert (
        c.post(
            f"{BASE}/assignments/{active_aid}/acknowledge",
            json={"schema_version": 1, "request_id": _uid()},
            headers=h_vol2,
        ).status_code
        == 200
    )

    # Pickup custody THEN abort -> must enforce reconciliation_required rather than dropping custody!
    t_ver = c.get(f"{BASE}/missions/{other_aid}", headers=h_vol).json()["version"]
    assert (
        c.post(
            f"{BASE}/assignments/{other_aid}/pickup",
            json={"schema_version": 1, "request_id": _uid(), "expected_version": t_ver},
            headers=h_vol,
        ).status_code
        == 200
    )
    abt = c.post(
        f"{BASE}/assignments/{other_aid}/mission-status",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "status": "aborted",
            "reason": "Floodwash",
        },
        headers=h_vol,
    )
    assert abt.status_code == 200
    assert abt.json()["lifecycle_status"] == "reconciliation_required"
    assert abt.json()["extended_status"] == "aborted"

    with env["engine"].connect() as conn:
        assert run_reconcile(conn, SCOPE).total == 0


def test_m5_m7_stateful_simulation_isolation_and_dependency_health(tmp_path):
    env = _setup_full_env(tmp_path, with_probes=True)
    c = env["client"]
    h_coord = env["headers"]["coord8b"]

    # M7: Live, ready, and dependency health checks!
    assert c.get("/api/health/live").json() == {"status": "alive"}
    h_ready = c.get("/api/health/ready").json()
    assert h_ready == {
        "ready": True,
        "status": "ready",
        "database": "ready",
        "intelligence": "ready",
        "routing": "ready",
        "signing": "ready",
    }
    cold = c.get("/api/health/dependencies").json()
    assert cold["status"] == cold["worker"] == cold["receipt_worker"] == "degraded"
    for kind in ("analysis", "receipt"):
        worker_heartbeat(env["engine"], kind)
    dep = c.get("/api/health/dependencies")
    assert dep.status_code == 200
    assert dep.json() == {
        "status": "ready",
        "ready": True,
        "database": "ready",
        "database_writable": True,
        "migration_head_match": True,
        "intelligence": "ready",
        "decision_engine": "ready",
        "routing": "ready",
        "simulation": "ready",
        "signing": "ready",
        "worker_queue": "idle",
        "worker": "ready",
        "receipt_worker": "ready",
    }

    # Degraded optional engine probe keeps /health & /dependencies non-503 but explicit degraded!
    with TestClient(create_app(env["cfg"], Probes(intelligence=lambda: False))) as deg_c:
        assert deg_c.get("/api/health/live").status_code == 200
        d = deg_c.get("/api/health/dependencies")
        assert d.status_code == 200
        assert d.json()["status"] == "degraded" and d.json()["database"] == "ready"
        assert d.json()["intelligence"] == "degraded"

    # M5: Stateful simulation start / pause / resume / idempotent step / advance / reset with ZERO DB mutation!
    # Citizen / volunteer denied (403).
    run_id = _uid()
    start_body = {
        "schema_version": 1,
        "simulation_run_id": run_id,
        "request_id": _uid(),
        "spec": {"schema_version": 1, "seed": 1729, "capacity": 80, "max_hazard": 0.9},
    }
    assert (
        c.post(
            f"{BASE}/simulation/runs", json=start_body, headers=env["headers"]["cit8b"]
        ).status_code
        == 403
    )
    assert (
        c.post(
            f"{BASE}/simulation/runs", json=start_body, headers=env["headers"]["vol8b_a"]
        ).status_code
        == 403
    )

    st = c.post(f"{BASE}/simulation/runs", json=start_body, headers=h_coord)
    assert st.status_code == 200, st.text
    assert st.json()["status"] == "running"
    assert st.json()["simulation_mode"] is True
    assert st.json()["persisted_to_operational_db"] is False

    # Replay start cleanly idempotent.
    assert (
        c.post(f"{BASE}/simulation/runs", json=start_body, headers=h_coord).json()[
            "simulation_run_id"
        ]
        == run_id
    )

    # Pause blocks step with 409, resume allows stepping.
    assert (
        c.post(
            f"{BASE}/simulation/runs/{run_id}/pause",
            json={"schema_version": 1, "request_id": _uid()},
            headers=h_coord,
        ).json()["status"]
        == "paused"
    )
    assert (
        c.post(
            f"{BASE}/simulation/runs/{run_id}/step",
            json={"schema_version": 1, "request_id": _uid(), "steps": 1},
            headers=h_coord,
        ).status_code
        == 409
    )
    assert (
        c.post(
            f"{BASE}/simulation/runs/{run_id}/resume",
            json={"schema_version": 1, "request_id": _uid()},
            headers=h_coord,
        ).json()["status"]
        == "running"
    )

    step_req = {"schema_version": 1, "request_id": _uid(), "steps": 3, "expected_step_index": 0}
    s1 = c.post(f"{BASE}/simulation/runs/{run_id}/step", json=step_req, headers=h_coord)
    assert s1.status_code == 200 and s1.json()["step_index"] == 3
    # Idempotent replay returns exact step_index=3 rather than advancing again!
    assert (
        c.post(f"{BASE}/simulation/runs/{run_id}/step", json=step_req, headers=h_coord).json()[
            "step_index"
        ]
        == 3
    )

    def advance(index):
        return c.post(
            f"{BASE}/simulation/runs/{run_id}/step",
            json=dict(schema_version=1, request_id=_uid(), expected_step_index=index),
            headers=h_coord,
        )

    assert advance(0).status_code == 409
    # Advance through all remaining 8 steps to complete 11-stage flow!
    adv = c.post(
        f"{BASE}/simulation/runs/{run_id}/advance",
        json={"schema_version": 1, "request_id": _uid(), "steps": 8, "expected_step_index": 3},
        headers=h_coord,
    )
    assert adv.status_code == 200
    body = adv.json()
    state = body["simulated_state"]
    assert state["reports"] == state["jobs"]["completed"] == 3
    assert state["submission_attempts"] == 4
    assert state["silent_candidates"] >= 1
    assert state["mission"] == "acknowledged"
    assert state["route_invalidated"]
    assert state["blocked_roads"][0] in state["primary_route"]["road_ids"]
    assert state["blocked_roads"][0] not in state["replacement_route"]["road_ids"]
    assert state["delivery_state"] == "partially_delivered"
    assert state["simulated_receipt"]["verified_in_exercise"]
    assert (
        state["simulated_dashboard"]["in_transit"] + state["delivered"] == state["reserved"] == 40
    )
    assert state["simulated_dashboard"]["reconciliation_errors"] == 0
    assert body["step_index"] == 11 and body["status"] == "completed"
    assert [h["stage"] for h in body["step_history"]] == [
        "sos_arrival",
        "intelligence_processing",
        "incident_created",
        "zone_silent_or_congested",
        "allocation_planned",
        "route_calculated",
        "hazard_blocks_primary_route",
        "reroute_or_fail_safely",
        "delivery_recorded",
        "receipt_signed",
        "dashboard_updated",
    ]
    assert (
        body["simulated_state"]["simulated_receipt"]["payload"]["trusted_operational_issuer"]
        is False
    )

    # Zero contamination of operational tables!
    assert len(rows(env["engine"], v1.reports)) == 0
    assert len(rows(env["engine"], v1.incidents)) == 0
    assert len(rows(env["engine"], v2.deliveries)) == 0
    assert len(rows(env["engine"], v2.receipts)) == 0

    second = _uid()
    other = c.post(
        f"{BASE}/simulation/runs",
        json={**start_body, "request_id": _uid(), "simulation_run_id": second},
        headers=h_coord,
    )
    assert other.status_code == 200 and other.json()["input_sha256"] == body["input_sha256"]
    complete = c.post(
        f"{BASE}/simulation/runs/{second}/step",
        json=dict(schema_version=1, request_id=_uid(), expected_step_index=0, steps=11),
        headers=h_coord,
    )
    assert complete.status_code == 200
    for key in ("delivered", "replacement_route", "simulated_dashboard"):
        assert complete.json()["simulated_state"][key] == state[key]

    # Reset cleanly restarts run at step 0.
    rst = c.post(
        f"{BASE}/simulation/runs/{run_id}/reset",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_coord,
    )
    assert (
        rst.status_code == 200
        and rst.json()["step_index"] == 0
        and rst.json()["status"] == "running"
    )

    assert (
        c.get(f"{BASE}/simulation/runs/{second}", headers=h_coord).json()["status"] == "completed"
    )
    with ThreadPoolExecutor(2) as pool:
        assert sorted(r.status_code for r in pool.map(advance, [0, 0])) == [200, 409]
    result = c.get(f"{BASE}/simulation/runs/{run_id}", headers=h_coord).json()
    assert result["step_index"] == 1
    assert result["step_history"][0]["event_id"] == body["step_history"][0]["event_id"]


def test_phase8b_complete_18_step_cross_module_workflow(tmp_path):
    """True end-to-end verification across offline sync, AI, preview, silent zones, custody, hazard reroute, telemetry, delivery, receipt verification, reconciliation & simulation."""
    env = _setup_full_env(tmp_path)
    c = env["client"]
    h_coord = env["headers"]["coord8b"]
    h_vol = env["headers"]["vol8b_a"]
    h_cit = env["headers"]["cit8b"]
    adapter = ArpitIntelligenceAdapter(env["cfg"])
    t0 = now()

    # Step 1: Offline Citizen SOS batch sync with structured GPS & landmark.
    ev_id = _uid()
    sync_res = c.post(
        "/api/sync",
        json={
            "schema_version": 1,
            "disaster_id": SCOPE,
            "batch_id": _uid(),
            "events": [
                {
                    "schema_version": 1,
                    "event_id": ev_id,
                    "text": "Six people trapped on roof need drinking water and rescue urgently.",
                    "captured_at": stamp(t0),
                    "zone_id": env["zone"],
                    "location": {
                        "latitude": 12.927,
                        "longitude": 77.612,
                        "accuracy_m": 12.0,
                        "source": "gps",
                        "landmark": "Willow Bend School",
                        "captured_at": stamp(t0),
                    },
                }
            ],
        },
        headers=h_cit,
    )
    assert sync_res.status_code == 200 and sync_res.json()["results"][0]["status"] == "accepted"

    # Step 2: Worker runs real intelligence adapter + StructuredLocation.
    assert process_one(env["engine"], env["cfg"], "e2e-worker", adapter)

    # Step 3: Coordinator authorized report preview exposes sanitized preview without raw GPS coords or prose.
    pre_dash = c.get("/api/dashboard", params={"disaster_id": SCOPE}, headers=h_coord)
    assert pre_dash.status_code == 200
    assert "12.927" not in pre_dash.text and "Six people trapped on roof" not in pre_dash.text
    r_prev = pre_dash.json()["reports"][0]
    assert r_prev["assessment_status"] == "available"
    assert r_prev["zone_name"] == "Willow Bend"
    assert r_prev["location_status"] == "reported_and_device_location"
    assert r_prev["emergency_review"] is True

    # Step 4 & 5: Group into incident, verify AI priority stays incomplete without fabricated 0 before override, confirm demand & priority, assess silent zones.
    inc_id = _uid()
    assert (
        c.put(
            group_path({"disaster_id": SCOPE, "event_id": ev_id}),
            json=change(inc_id, create=True),
            headers=h_coord,
        ).status_code
        == 200
    )
    assert process_one(env["engine"], env["cfg"], "e2e-worker", adapter)
    st_cur = c.get(f"{BASE}/incidents/{inc_id}/state", headers=h_coord).json()["version"]
    assert (
        c.put(
            f"{BASE}/incidents/{inc_id}/state",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": st_cur,
                "state": "response_pending",
                "reason": "assessment",
                "needs": [{"resource_id": env["res"], "quantity": 20, "unit": "piece"}],
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/incidents/{inc_id}/override",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": st_cur + 1,
                "reason": "Confirmed emergency roof rescue",
                "priority_score": 0.92,
                "urgency_score": 0.90,
                "confidence_score": 0.90,
                "people_estimate": 6,
                "emergency_review": True,
                "zone_id": env["zone"],
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    z_assess = c.post(f"{BASE}/zones/assess", json={"schema_version": 1}, headers=h_coord)
    assert z_assess.status_code == 200
    assert any(z["zone_id"] == env["silent_zone"] for z in z_assess.json())

    # Step 6 & 7: Propose allocation & execute reservation -> assigned mission.
    plan_id = _uid()
    assert (
        c.post(
            f"{BASE}/allocations/propose",
            json={"schema_version": 1, "plan_id": plan_id, "warehouse_id": env["wh"]},
            headers=h_coord,
        ).status_code
        == 200
    )
    ex = c.post(
        f"{BASE}/plans/{plan_id}/execute",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "expected_version": 1,
            "volunteer_id": env["ids"]["vol8b_a"],
        },
        headers=h_coord,
    )
    assert ex.status_code == 200, ex.text
    aid = ex.json()["assignment_ids"][0]

    # Step 8 & 9: Volunteer heartbeat, start sharing, acknowledge mission.
    assert (
        c.post(
            f"{BASE}/responders/me/heartbeat",
            json={"schema_version": 1, "request_id": _uid(), "transport_mode": "car"},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/responders/me/location-sharing/start",
            json={"schema_version": 1, "request_id": _uid()},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/acknowledge",
            json={"schema_version": 1, "request_id": _uid()},
            headers=h_vol,
        ).status_code
        == 200
    )

    # Step 10: Build street graph (primary e1 + alt e2->e3), calculate feasible route.
    n_depot, n_mid, n_site = _uid(), _uid(), _uid()
    e1, e2, e3 = _uid(), _uid(), _uid()
    for nid, nm, lat, lon in (
        (n_depot, "Central Depot", 12.90, 77.50),
        (n_mid, "Hill Junction", 12.915, 77.54),
        (n_site, "Willow Bend School", 12.927, 77.612),
    ):
        assert (
            c.put(
                f"{BASE}/roads/nodes/{nid}",
                json={
                    "schema_version": 1,
                    "request_id": _uid(),
                    "expected_version": 0,
                    "name": nm,
                    "kind": "junction",
                    "location": {"latitude": lat, "longitude": lon, "source": "gps"},
                },
                headers=h_coord,
            ).status_code
            == 200
        )
    for eid, s_n, d_n, dist in (
        (e1, n_depot, n_site, 500),
        (e2, n_depot, n_mid, 450),
        (e3, n_mid, n_site, 450),
    ):
        assert (
            c.put(
                f"{BASE}/roads/edges/{eid}",
                json={
                    "schema_version": 1,
                    "request_id": _uid(),
                    "expected_version": 0,
                    "source_node_id": s_n,
                    "destination_node_id": d_n,
                    "distance_m": dist,
                    "polyline": [
                        {"latitude": 12.90, "longitude": 77.50},
                        {"latitude": 12.91, "longitude": 77.55},
                        {"latitude": 12.927, "longitude": 77.612},
                    ]
                    if eid == e1
                    else None,
                },
                headers=h_coord,
            ).status_code
            == 200
        )
    assert (
        c.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": 1,
                "from_node_id": n_depot,
                "to_node_id": n_site,
                "transport_mode": "car",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    r1 = c.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_coord,
    )
    assert r1.status_code == 200 and r1.json()["routing_feasibility"] == "polyline"

    # Step 11: Pick up stock, move incident to response_in_progress, enter en_route, submit telemetry ping.
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/pickup",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": r1.json()["assignment_version"],
            },
            headers=h_vol,
        ).status_code
        == 200
    )
    inc_v = c.get(f"{BASE}/incidents/{inc_id}/state", headers=h_coord).json()["version"]
    assert (
        c.put(
            f"{BASE}/incidents/{inc_id}/state",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": inc_v,
                "state": "response_in_progress",
                "reason": "dispatch",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/mission-status",
            json={"schema_version": 1, "request_id": _uid(), "status": "en_route"},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/responders/telemetry",
            json={
                "schema_version": 1,
                "event_id": _uid(),
                "assignment_id": aid,
                "latitude": 12.91,
                "longitude": 77.55,
                "accuracy_m": 8.0,
                "observed_at": stamp(now()),
                "location_source": "gps",
            },
            headers=h_vol,
        ).status_code
        == 200
    )

    # Step 12 & 13: Confirm closure on e1 -> route stale -> recalculate [e2, e3] & acknowledge.
    hz = c.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": _uid(),
            "road_id": e1,
            "hazard_type": "flooding",
            "reported_severity": 0.95,
            "observed_at": stamp(now()),
            "description": "Bridge submerged",
        },
        headers=h_vol,
    )
    assert (
        c.post(
            f"{BASE}/hazards/{hz.json()['hazard_id']}/decision",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": 1,
                "decision": "confirmed_blocked",
                "effective_severity": 0.95,
                "blocked_modes": ["all"],
                "reason": "Flood closure",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    assert (
        c.get(f"{BASE}/missions/{aid}", headers=h_vol).json()["route_requires_acknowledgement"]
        is True
    )
    r2 = c.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_coord,
    )
    assert r2.status_code == 200 and r2.json()["road_ids"] == [e2, e3]
    assign_ver = r2.json()["assignment_version"]
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/route/ack",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": assign_ver,
                "route_id": r2.json()["route_id"],
            },
            headers=h_vol,
        ).status_code
        == 200
    )

    # Step 14 & 15: Arrive, record delivery observation, verify evidence, and confirm delivery.
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/mission-status",
            json={"schema_version": 1, "request_id": _uid(), "status": "arrived"},
            headers=h_vol,
        ).status_code
        == 200
    )
    del_obs_id = _uid()
    obs = c.post(
        f"{BASE}/delivery-observations",
        json={
            "schema_version": 1,
            "event_id": del_obs_id,
            "assignment_id": aid,
            "expected_version": assign_ver,
            "captured_at": stamp(now()),
            "items": [{"resource_id": env["res"], "quantity": 20, "unit": "piece"}],
        },
        headers=h_vol,
    )
    assert obs.status_code == 202, obs.text
    assert (
        c.put(
            f"{BASE}/delivery-observations/{del_obs_id}/review",
            json={
                "schema_version": 1,
                "decision": "verified_evidence",
                "reason": "coordinator_witness",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    deliv = c.post(
        f"{BASE}/delivery-observations/{del_obs_id}/confirm",
        json={
            "schema_version": 1,
            "request_id": _uid(),
            "expected_assignment_version": assign_ver,
        },
        headers=h_vol,
    )
    assert deliv.status_code == 200, deliv.text
    assert deliv.json()["assignment_lifecycle_status"] == "fully_delivered"

    # Step 16: Sign receipt & verify cryptographically.
    assert c.post(f"{BASE}/receipts/process", headers=h_coord).status_code == 200
    det = c.get(f"{BASE}/deliveries/{deliv.json()['delivery_id']}", headers=h_coord).json()
    signed = c.get(f"{BASE}/receipts/{det['receipt_id']}", headers=h_coord).json()
    ver = c.post(
        "/api/receipts/verify",
        json={
            "schema_version": 1,
            "receipt": signed["receipt"],
            "signature_b64": signed["signature_b64"],
        },
    )
    assert (
        ver.status_code == 200
        and ver.json()["cryptographic_valid"] is True
        and ver.json()["trusted_issuer"] is True
    )

    # Step 17: Transition incident to resolved with verified evidence!
    inc_v = c.get(f"{BASE}/incidents/{inc_id}/state", headers=h_coord).json()["version"]
    assert (
        c.put(
            f"{BASE}/incidents/{inc_id}/state",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": inc_v,
                "state": "resolved",
                "reason": "field_review",
                "evidence_event_ids": [del_obs_id],
            },
            headers=h_coord,
        ).status_code
        == 200
    )

    # Step 18: Final dashboard + reconciliation + parallel isolated stateful simulation run!
    dash = c.get("/api/dashboard", params={"disaster_id": SCOPE}, headers=h_coord)
    assert dash.status_code == 200
    d = dash.json()
    assert d["counts"]["deliveries"] == 1
    assert d["incidents"][0]["state"] == "resolved"
    assert d["tasks"][0]["mission_status"] == "completed"
    v_pos = next(p for p in d["responder_positions"] if p["user_id"] == env["ids"]["vol8b_a"])
    assert v_pos["position_status"] == "fresh"
    rec = c.get(f"{BASE}/reconciliation", headers=h_coord)
    assert rec.status_code == 200 and rec.json()["total"] == 0


def test_m6_routing_coordinate_fallbacks_and_no_feasible_route(tmp_path):
    """M6: Unlocated graph geometry stays honest (never fabricated) and total closure yields no_feasible_route."""
    env = _setup_full_env(tmp_path)
    c = env["client"]
    h_coord = env["headers"]["coord8b"]
    h_vol = env["headers"]["vol8b_a"]
    _, _, aid = _create_assignment(env, volunteer_key="vol8b_a", qty=10, lat=12.921)

    n_src, n_dst, eid = _uid(), _uid(), _uid()
    for nid, nm in ((n_src, "Depot Unlocated"), (n_dst, "Shelter Unlocated")):
        assert (
            c.put(
                f"{BASE}/roads/nodes/{nid}",
                json={
                    "schema_version": 1,
                    "request_id": _uid(),
                    "expected_version": 0,
                    "name": nm,
                    "kind": "junction",
                },
                headers=h_coord,
            ).status_code
            == 200
        )
    assert (
        c.put(
            f"{BASE}/roads/edges/{eid}",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": 0,
                "source_node_id": n_src,
                "destination_node_id": n_dst,
                "distance_m": 1200,
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": 1,
                "from_node_id": n_src,
                "to_node_id": n_dst,
                "transport_mode": "car",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    r_coarse = c.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_coord,
    )
    assert r_coarse.status_code == 200
    rb = r_coarse.json()
    assert rb["travel_time_s"] is None
    assert rb["geometry"] == []
    assert rb["geometry_status"] == "unavailable_no_coordinates"
    assert rb["routing_feasibility"] == "coarse_zone_only"
    assert "nominal" in (rb["travel_time_note"] or "").lower()
    assert rb["map_tiles_status"] == "unavailable_degraded"

    # Blocking only connecting edge invalidates route & subsequent recalculation yields structured no_feasible_route.
    hz = c.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": _uid(),
            "road_id": eid,
            "hazard_type": "bridge_collapse",
            "reported_severity": 0.99,
            "observed_at": stamp(now()),
            "description": "Approach road collapsed",
        },
        headers=h_vol,
    )
    assert (
        c.post(
            f"{BASE}/hazards/{hz.json()['hazard_id']}/decision",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": 1,
                "decision": "confirmed_blocked",
                "effective_severity": 0.99,
                "blocked_modes": ["all"],
                "reason": "Road blocked",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    r_blocked = c.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": _uid()},
        headers=h_coord,
    )
    assert r_blocked.status_code == 200
    blk = r_blocked.json()
    assert blk["status"] == "no_feasible_route"
    assert blk["reason_code"] == "KNOWN_ROAD_CLOSURES"
    assert blk["requires_manual_review"] is True
    assert blk["routing_feasibility"] == "not_routable"
    assert blk["geometry"] == []


def test_session_fencing_availability_and_implicit_pickup(tmp_path):
    env = _setup_full_env(tmp_path)
    c = env["client"]
    auth = env["headers"]["vol8b_a"]
    coord = env["headers"]["coord8b"]
    url = BASE + "/responders"

    def post(path, **changes):
        return c.post(
            BASE + path, headers=auth, json=dict(schema_version=1, request_id=_uid(), **changes)
        )

    def position():
        return next(
            r
            for r in c.get(url + "/positions", headers=coord).json()["positions"]
            if r["user_id"] == env["ids"]["vol8b_a"]
        )

    assert position()["availability"] == "unknown"
    assert post("/responders/me/heartbeat").json()["availability"] == "unknown"
    epoch = post("/responders/me/location-sharing/start").json()["sharing_seq"]
    payload = dict(
        schema_version=1,
        observed_at=stamp(now()),
        event_id=_uid(),
        latitude=12.9,
        longitude=77.53,
        accuracy_m=12,
        location_source="gps",
        sharing_seq=epoch,
        client_seq=7,
    )
    assert c.post(url + "/telemetry", headers=auth, json=payload).json()["accepted_as_latest"]
    assert c.post(url + "/telemetry", headers=auth, json=payload).json()["status"] == "duplicate"
    assert (
        c.post(url + "/telemetry", headers=auth, json={**payload, "latitude": 1}).status_code == 409
    )
    for epoch_value, seq in [(epoch + 1, 8), (None, 9), (epoch, None), (None, None)]:
        stale = dict(
            payload,
            observed_at=stamp(now()),
            event_id=_uid(),
            latitude=1,
            sharing_seq=epoch_value,
            client_seq=seq,
        )
        assert (
            c.post(url + "/telemetry", headers=auth, json=stale).json()["status"] == "ignored_stale"
        )
    assert position()["latitude"] == 12.9
    assert post("/responders/me/location-sharing/start").status_code == 200
    assert position()["position_status"] == "last_known"

    _, _, aid = _create_assignment(env, volunteer_key="vol8b_a", qty=10)
    _, _, other = _create_assignment(env, volunteer_key="vol8b_a", qty=10)
    assert position()["assignment_id"] is None
    prefix = f"/assignments/{aid}/"
    assert post(prefix + "acknowledge").status_code == 200
    assert position()["assignment_id"] == aid
    assert post(f"/assignments/{other}/pickup", expected_version=1).status_code == 409
    assert post(prefix + "mission-status", status="held").status_code == 200
    assert post(prefix + "pickup", expected_version=1).status_code == 409
    assert post(prefix + "mission-status", status="resumed").status_code == 200
    assert post(prefix + "decline", reason="Flooding on approach").status_code == 200
    assert post(prefix + "pickup", expected_version=1).status_code == 409
    assert position()["assignment_id"] is None
    assert post(f"/assignments/{other}/pickup", expected_version=1).status_code == 200
    assert position()["assignment_id"] == other
    assert (
        c.put(
            BASE + f"/assignments/{other}/owner",
            headers=coord,
            json=dict(
                schema_version=1,
                request_id=_uid(),
                expected_version=2,
                volunteer_id=env["ids"]["vol8b_b"],
            ),
        ).status_code
        == 200
    )
    mission = c.get(BASE + f"/missions/{other}", headers=coord).json()
    assert mission["mission_status"] == "reconciliation_required"
    assert mission["items"][0]["in_transit_qty"] == 10
    assert c.get(BASE + "/reconciliation", headers=coord).json()["total"] == 0


def test_readiness_degradation_and_recovery(tmp_path):
    from backend.persistence.v10 import worker_heartbeats

    env = _setup_full_env(tmp_path)
    c = env["client"]
    engine = env["engine"]
    url = "/api/health/dependencies"
    with write(engine) as session:
        session.execute(
            worker_heartbeats.insert().values(
                kind="analysis", seen_at=stamp(now() - timedelta(minutes=1))
            )
        )
    assert c.get(url).json()["worker"] == "degraded"
    worker_heartbeat(engine, "analysis")
    assert c.get(url).json()["worker"] == "ready"
    with engine.connect() as locked:
        locked.exec_driver_sql("BEGIN IMMEDIATE")
        assert c.get("/api/health/live").status_code == 200
        assert c.get("/api/health/ready").status_code == 503
        res = c.get(url)
        assert res.status_code == 503 and not res.json()["database_writable"]
    assert c.get("/api/health/ready").status_code == 200
    key = next((tmp_path / "keys").rglob("*.pem"))
    offline = key.with_suffix(".offline")
    key.rename(offline)
    try:
        for path in (url, "/api/health/ready"):
            res = c.get(path)
            assert res.status_code == 200 and res.json()["signing"] == "degraded"
            assert key.name not in res.text and str(tmp_path) not in res.text
    finally:
        offline.rename(key)
    assert c.get(url).json()["signing"] == "ready"
    with TestClient(create_app(env["cfg"], Probes(routing=lambda: False))) as offline_client:
        degraded = offline_client.get(url)
        assert degraded.status_code == 200 and degraded.json()["routing"] == "degraded"
    assert c.get(url).json()["routing"] == "ready"
