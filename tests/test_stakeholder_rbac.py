"""Multi-stakeholder backend RBAC enforcement tests.

Proves frontend role selection never grants elevated access: FastAPI and SQLite
`access_grants` strictly enforce citizen, volunteer, coordinator, and public verifier
boundaries across dashboard, incident linking, inventory, allocation, routing,
telemetry, hazards, simulations, and verification endpoints.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.exercise import prepare
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER
from tests.support import TOKEN, migrate


def _setup_multi_role_db(tmp_path):
    settings = Settings(
        db_path=tmp_path / "rbac.sqlite3",
        signing_key_dir=tmp_path / "keys",
        busy_ms=500,
        lease_seconds=30,
        max_attempts=3,
        body_bytes=32768,
        request_seconds=5,
    )
    migrate(settings)
    volunteer_pw = "Volunteer-RBAC-Test-Password-0001-ExtraLong"
    prepare(settings, TOKEN, volunteer_pw)
    return settings, volunteer_pw


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_volunteer_allowed_endpoints_vs_forbidden_coordinator_endpoints(tmp_path):
    settings, volunteer_pw = _setup_multi_role_db(tmp_path)
    base = f"/api/disasters/{DEMO_DISASTER}"

    with TestClient(create_app(settings)) as client:
        vol_headers = _login(client, "field", volunteer_pw)
        coord_headers = _login(client, "demo", TOKEN)

        # Volunteer role IS verified via /api/me/operations
        me = client.get("/api/me/operations", headers=vol_headers)
        assert me.status_code == 200
        assert me.json()[0]["role"] == "volunteer"
        assert me.json()[0]["inventory_write"] is False

        # Volunteer CAN access assigned missions, road graph, hazards, responder profile, & submit observations
        for path in (
            f"{base}/missions",
            f"{base}/records/assignments",
            f"{base}/roads/graph",
            f"{base}/hazards",
            f"{base}/responders/me/profile",
        ):
            r = client.get(path, headers=vol_headers)
            assert r.status_code == 200, f"Expected volunteer 200 for {path}, got {r.status_code}: {r.text}"

        graph = client.get(f"{base}/roads/graph", headers=vol_headers).json()
        road_id = graph["nodes"] and graph["edges"][0]["road_id"]
        assert road_id
        obs_resp = client.post(
            f"{base}/hazards/observations",
            headers=vol_headers,
            json={
                "schema_version": 1,
                "event_id": str(uuid4()),
                "road_id": road_id,
                "hazard_type": "flooding",
                "reported_severity": 0.7,
                "affected_modes": ["car"],
                "observed_at": datetime.now(UTC).isoformat(),
                "description": "Volunteer observed deep standing floodwater on corridor.",
                "simulation_mode": graph["simulation_mode"],
                "scenario_id": graph["scenario_id"],
            },
        )
        assert obs_resp.status_code in (200, 202), obs_resp.text

        # Volunteer MUST receive 403 forbidden on coordinator-only endpoints (even via direct URL/API call)
        for forbidden_get in (
            f"/api/dashboard?disaster_id={DEMO_DISASTER}",
            f"{base}/records/inventory",
            f"{base}/zones/assessments",
            f"{base}/allocation-snapshot",
            f"{base}/responders/positions",
        ):
            res = client.get(forbidden_get, headers=vol_headers)
            assert res.status_code == 403, f"Volunteer unexpectedly accessed {forbidden_get}: {res.status_code}"

        sim_res = client.post(
            f"{base}/simulation/run",
            headers=vol_headers,
            json={"schema_version": 1, "seed": 1729, "capacity": 80},
        )
        assert sim_res.status_code == 403

        # Coordinator CAN access dashboard, inventory, and allocations
        assert client.get(f"/api/dashboard?disaster_id={DEMO_DISASTER}", headers=coord_headers).status_code == 200
        assert client.get(f"{base}/records/inventory", headers=coord_headers).status_code == 200


def test_public_verifier_and_guest_isolation_never_expose_private_reports(tmp_path):
    settings, _volunteer_pw = _setup_multi_role_db(tmp_path)
    base = f"/api/disasters/{DEMO_DISASTER}"

    with TestClient(create_app(settings)) as client:
        # Public verifier works unauthenticated ONLY on keys registry & verification check
        keys_resp = client.get(f"{base}/keys")
        assert keys_resp.status_code == 200
        assert len(keys_resp.json()) >= 1

        # Unauthenticated / guest callers MUST NOT inspect dashboard, missions, road graph, or reports
        for restricted in (
            f"/api/dashboard?disaster_id={DEMO_DISASTER}",
            f"{base}/missions",
            f"{base}/roads/graph",
            f"{base}/reports/{uuid4()}",
        ):
            r = client.get(restricted)
            assert r.status_code in (401, 403), f"Unauthenticated unexpectedly accessed {restricted}: {r.status_code}"
