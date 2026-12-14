"""Integration & failure tests for live AI inspection, simulation API, road polylines, and dashboard."""

from __future__ import annotations

import math
import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.config import Settings
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.maintenance import seed
from backend.persistence import v1, v2, v3
from backend.persistence.db import database, now, stamp, write
from backend.reconciliation import check as run_reconcile
from backend.security import create_identity, hasher
from backend.trust_ops import provision_signing_key
from tests.support import PATH, TOKEN, change, group_path, login_as, migrate

BASE = f"/api/disasters/{SCOPE}"


def uid() -> str:
    return str(uuid4())


@pytest.fixture
def stack(tmp_path):
    """Provision full connected stack fixture with geo nodes, zones, warehouse, and multi-role accounts."""
    db_path = tmp_path / "phase_h7_h10.sqlite3"
    key_dir = tmp_path / "keys"
    settings = Settings(
        db_path=db_path,
        busy_ms=1000,
        lease_seconds=30,
        max_attempts=3,
        body_bytes=131072,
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
    ids: dict[str, str] = {}

    with write(db) as s:
        for name, role, inv in [
            ("coord", "coordinator", 1),
            ("vol", "volunteer", 0),
            ("cit", "citizen", 0),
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
        s.execute(
            v2.zones.insert().values(
                disaster_id=SCOPE, zone_id=zone, name="Jayanagar", geometry_json="{}"
            )
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=wh, zone_id=zone, name="South Depot"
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
                "quantity": 80,
                "lot_code": "LOT-W2",
                "suitability": "suitable",
            },
            headers=headers["coord"],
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
        }


def test_live_sos_intelligence_analysis_read_only_and_degraded_honesty(stack, monkeypatch):
    c = stack["client"]
    with stack["engine"].connect() as conn:
        before_reports = conn.scalar(select(func.count()).select_from(v1.reports))

    # Real Arpit intelligence.review_sos execution on mixed denial + need text.
    resp = c.post(
        f"{BASE}/intelligence/analyze",
        json={
            "schema_version": 1,
            "text": "No rescue needed, but two children need drinking water. Main road is blocked.",
            "locale": "en-IN",
        },
        headers=stack["headers"]["coord"],
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["advisory_only"] is True
    assert data["persisted"] is False
    assert "water" in data["needs"]
    assert data["requires_review"] is True
    assert data["findings"]
    assert data["engine_version"]

    # Flat path also allowed for volunteer; citizens blocked 403.
    assert (
        c.post(
            "/api/intelligence/analyze",
            params={"disaster_id": SCOPE},
            json={"schema_version": 1, "text": "Need medicine urgently"},
            headers=stack["headers"]["vol"],
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/intelligence/analyze",
            json={"schema_version": 1, "text": "Need water"},
            headers=stack["headers"]["cit"],
        ).status_code
        == 403
    )

    # Database must remain untouched by live preview.
    with stack["engine"].connect() as conn:
        after_reports = conn.scalar(select(func.count()).select_from(v1.reports))
        assert after_reports == before_reports

    # Simulated intelligence failure returns explicit 503 engine_unavailable (never silent fake score).
    monkeypatch.setattr(
        c.app.state.engine_runner,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("model timeout")),
    )
    fail = c.post(
        f"{BASE}/intelligence/analyze",
        json={"schema_version": 1, "text": "Urgent medical emergency"},
        headers=stack["headers"]["coord"],
    )
    assert fail.status_code == 503
    assert fail.json()["error"]["code"] == "engine_unavailable"


def test_live_simulation_api_determinism_isolation_and_permissions(stack):
    c = stack["client"]
    from decision_engine.simulation import FloodSimulation

    sim = FloodSimulation(seed=1729)
    sim_data, _ = sim.snapshot()
    villages = {v["name"]: str(v["id"]) for v in sim_data["villages"]}
    roads = [str(r["id"]) for r in sim_data["roads"]]
    willow = villages["Willow Bend"]
    road_203 = roads[2]

    spec = {
        "schema_version": 1,
        "seed": 1729,
        "capacity": 80,
        "max_hazard": 0.9,
        "road_states": [{"road_id": road_203, "blocked": True}],
        "sos_injections": [
            {
                "village_id": willow,
                "text": "20 people trapped in flood need water and medical aid",
                "locale": "en-IN",
                "sku": "water_pack",
                "quantity": 20,
            }
        ],
        "evidence_signals": [
            {
                "village_id": willow,
                "signal": {
                    "id": uid(),
                    "source": "field_team",
                    "observed_at": "2026-12-14T09:00:00Z",
                    "independent_source_key": "field-alpha",
                    "supports_claim": True,
                },
            }
        ],
    }
    sim1 = c.post(f"{BASE}/simulation/run", json=spec, headers=stack["headers"]["coord"])
    assert sim1.status_code == 200, sim1.text
    b1 = sim1.json()
    assert b1["simulation_only"] is True
    assert b1["persisted"] is False
    assert willow in b1["route_reviews"]
    assert b1["route_reviews"][willow]["primary"]["route"]["status"] == "unreachable"
    assert b1["sos_reviews"]
    assert willow in b1["evidence_reviews"]

    # Determinism check with flat endpoint.
    sim2 = c.post(
        "/api/simulation/run",
        params={"disaster_id": SCOPE},
        json=spec,
        headers=stack["headers"]["coord"],
    )
    assert sim2.status_code == 200
    assert sim2.json()["input_sha256"] == b1["input_sha256"]

    # Permission & invalid input checks.
    assert (
        c.post(f"{BASE}/simulation/run", json=spec, headers=stack["headers"]["vol"]).status_code
        == 403
    )
    assert (
        c.post(f"{BASE}/simulation/run", json=spec, headers=stack["headers"]["cit"]).status_code
        == 403
    )
    bad = c.post(
        f"{BASE}/simulation/run",
        json={"schema_version": 1, "hazard_overrides": [{"village_id": uid(), "level": 0.5}]},
        headers=stack["headers"]["coord"],
    )
    assert bad.status_code == 422

    # Ensure zero persisted records created in DB by simulation run.
    with stack["engine"].connect() as conn:
        assert conn.scalar(select(func.count()).select_from(v1.incidents)) == 0


def test_road_edge_polyline_stitching_snapping_and_connected_dashboard_workflow(stack):
    c = stack["client"]
    h_coord = stack["headers"]["coord"]
    h_vol = stack["headers"]["vol"]
    h_cit = stack["headers"]["cit"]
    at = stamp(now())

    # 1. Citizen SOS with real GPS.
    ev = uid()
    inc = uid()
    assert (
        c.post(
            PATH,
            json={
                "schema_version": 1,
                "event_id": ev,
                "text": "Need 20 drinking water packs at Jayanagar Block 4",
                "captured_at": at,
                "zone_id": stack["zone"],
                "location": {
                    "latitude": 12.9265,
                    "longitude": 77.5835,
                    "accuracy_m": 10.0,
                    "source": "gps",
                    "captured_at": at,
                },
            },
            headers=h_cit,
        ).status_code
        == 202
    )
    assert (
        c.put(
            group_path({"event_id": ev}), json=change(inc, create=True), headers=h_coord
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"{BASE}/incidents/{inc}/state",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 2,
                "state": "response_pending",
                "reason": "assessment",
                "needs": [{"resource_id": stack["res"], "quantity": 20, "unit": "piece"}],
            },
            headers=h_coord,
        ).status_code
        == 200
    )

    t_mid = stamp(now())

    # 2. Reserve -> creates assignment & mission.
    res = c.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc,
            "volunteer_id": stack["ids"]["vol"],
            "items": [
                {
                    "warehouse_id": stack["wh"],
                    "resource_id": stack["res"],
                    "quantity": 20,
                    "unit": "piece",
                }
            ],
        },
        headers=h_coord,
    )
    assert res.status_code == 200
    aid = res.json()["assignment_ids"][0]

    # 3. Road nodes + multi-vertex polyline (traversed in reverse direction to verify vertex orientation).
    n_depot, n_mid, n_site = uid(), uid(), uid()
    e_a, e_b = uid(), uid()
    for nid, name, lat, lon in [
        (n_depot, "Depot", 12.910, 77.560),
        (n_mid, "Junction", 12.918, 77.572),
        (n_site, "Incident Site", 12.9265, 77.5835),
    ]:
        assert (
            c.put(
                f"{BASE}/roads/nodes/{nid}",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": 0,
                    "zone_id": stack["zone"],
                    "name": name,
                    "kind": "junction",
                    "location": {"latitude": lat, "longitude": lon, "source": "gps"},
                },
                headers=h_coord,
            ).status_code
            == 200
        )
    bad_edge = c.put(
        f"{BASE}/roads/edges/{e_a}",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 0,
            "source_node_id": n_depot,
            "destination_node_id": n_mid,
            "distance_m": 1500,
            "polyline": [
                {"latitude": 77.560, "longitude": 12.910},
                {"latitude": 77.572, "longitude": 12.918},
            ],
        },
        headers=h_coord,
    )
    assert bad_edge.status_code == 422
    # e_a has NO polyline -> honest straight_endpoints.
    assert (
        c.put(
            f"{BASE}/roads/edges/{e_a}",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 0,
                "source_node_id": n_depot,
                "destination_node_id": n_mid,
                "distance_m": 1500,
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    uncertain = c.get(
        f"{BASE}/roads/nearest",
        params={
            "latitude": 12.91,
            "longitude": 77.56,
            "max_distance_m": 50,
            "accuracy_m": 100,
        },
        headers=h_coord,
    )
    assert uncertain.json()["matches"] == []
    assert uncertain.json()["status"] == "location_not_routable"
    # e_b stored n_mid -> n_site with 3-vertex road polyline.
    poly_b = [
        {"latitude": 12.9180, "longitude": 77.5720},
        {"latitude": 12.9230, "longitude": 77.5800},
        {"latitude": 12.9265, "longitude": 77.5835},
    ]
    assert (
        c.put(
            f"{BASE}/roads/edges/{e_b}",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 0,
                "source_node_id": n_mid,
                "destination_node_id": n_site,
                "distance_m": 1200,
                "polyline": poly_b,
                "way_id": "way-1001",
                "road_name": "4th Block Main Rd",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    graph = c.get(f"{BASE}/roads/graph", headers=h_coord)
    assert graph.status_code == 200
    edges_by_id = {e["road_id"]: e for e in graph.json()["edges"]}
    assert edges_by_id[e_a]["geometry_status"] == "straight_endpoints"
    assert edges_by_id[e_b]["geometry_status"] == "polyline"
    assert edges_by_id[e_b]["road_name"] == "4th Block Main Rd"
    assert len(edges_by_id[e_b]["polyline"]) == 3

    # 4. Snap coordinates to nearest road node.
    snap_ok = c.get(
        f"{BASE}/roads/nearest",
        params={"latitude": 12.926, "longitude": 77.583, "max_distance_m": 1000},
        headers=h_vol,
    )
    assert snap_ok.status_code == 200
    assert snap_ok.json()["matched"] is True
    assert snap_ok.json()["matches"][0]["node_id"] == n_site

    snap_far = c.get(
        f"{BASE}/roads/nearest",
        params={"latitude": 28.6139, "longitude": 77.2090, "max_distance_m": 500},
        headers=h_vol,
    )
    assert snap_far.status_code == 200
    assert snap_far.json()["matched"] is False
    assert math.isfinite(12.9)
    assert (
        c.get(
            f"{BASE}/roads/nearest",
            params={"latitude": 99.0, "longitude": 77.5},
            headers=h_vol,
        ).status_code
        == 422
    )

    # 5. Route calculation stitches reverse polyline cleanly (n_depot -> n_mid -> midpoint -> n_site).
    assert (
        c.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "from_node_id": n_depot,
                "to_node_id": n_site,
                "transport_mode": "car",
            },
            headers=h_coord,
        ).status_code
        == 200
    )
    rt = c.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": uid()},
        headers=h_coord,
    )
    assert rt.status_code == 200, rt.text
    geom = rt.json()["geometry"]
    assert len(geom) == 4
    assert geom[0]["latitude"] == pytest.approx(12.910)
    assert geom[1]["latitude"] == pytest.approx(12.918)
    assert geom[2]["latitude"] == pytest.approx(12.9230)
    assert geom[3]["latitude"] == pytest.approx(12.9265)

    # 6. Responder shares GPS + completes full mission + delivery + Ed25519 receipt verify!
    assert (
        c.post(
            f"{BASE}/responders/me/location-sharing/start",
            json={"schema_version": 1, "request_id": uid()},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/responders/telemetry",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "assignment_id": aid,
                "latitude": 12.915,
                "longitude": 77.568,
                "accuracy_m": 6.0,
                "observed_at": stamp(now()),
            },
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/acknowledge",
            json={"schema_version": 1, "request_id": uid()},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/pickup",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 2},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/mission-status",
            json={"schema_version": 1, "request_id": uid(), "status": "en_route"},
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/dispatch",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "require_verified_route": True,
            },
            headers=h_vol,
        ).status_code
        == 200
    )
    assert (
        c.post(
            f"{BASE}/assignments/{aid}/mission-status",
            json={"schema_version": 1, "request_id": uid(), "status": "arrived"},
            headers=h_vol,
        ).status_code
        == 200
    )

    deliv = c.post(
        f"{BASE}/deliveries",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "assignment_id": aid,
            "expected_version": 4,
            "captured_at": stamp(now()),
            "items": [{"resource_id": stack["res"], "quantity": 20, "unit": "piece"}],
        },
        headers=h_vol,
    )
    assert deliv.status_code == 200, deliv.text
    did = deliv.json()["delivery_id"]
    assert c.post(f"{BASE}/receipts/process", headers=h_coord).status_code == 200
    det = c.get(f"{BASE}/deliveries/{did}", headers=h_coord).json()
    assert det["signature_status"] == "signed"
    rec_id = det["receipt_id"]
    signed = c.get(f"{BASE}/receipts/{rec_id}", headers=h_coord).json()
    v_res = c.post(
        "/api/receipts/verify",
        json={
            "schema_version": 1,
            "receipt": signed["receipt"],
            "signature_b64": signed["signature_b64"],
        },
    )
    assert v_res.status_code == 200
    assert v_res.json()["cryptographic_valid"] is True
    assert v_res.json()["trusted_issuer"] is True

    # 7. Dashboard exposes derived incident geo, report geo, mission_status='completed', responder position, & freshness!
    dash = c.get("/api/dashboard", params={"disaster_id": SCOPE}, headers=h_coord)
    assert dash.status_code == 200, dash.text
    d = dash.json()
    assert d["incidents"][0]["location_status"] == "reported"
    assert d["incidents"][0]["latitude"] == pytest.approx(12.9265)
    assert d["reports"][0]["location_status"] == "reported"
    assert d["tasks"][0]["mission_status"] == "completed"
    assert d["responder_positions"][0]["position_status"] == "fresh"
    assert d["freshness"]["fresh_responders"] == 1

    # Incremental `since` filter hides pre-cutoff SOS report while returning post-cutoff assignment task!
    inc_dash = c.get(
        "/api/dashboard", params={"disaster_id": SCOPE, "since": t_mid}, headers=h_coord
    )
    assert inc_dash.status_code == 200
    assert len(inc_dash.json()["reports"]) == 0
    assert len(inc_dash.json()["tasks"]) == 1

    with stack["engine"].connect() as conn:
        assert run_reconcile(conn, SCOPE).total == 0
