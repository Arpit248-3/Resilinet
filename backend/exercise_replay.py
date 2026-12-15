"""Generate a redacted event tape using the development exercise and real business services."""

from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

from alembic import command as alembic
from alembic.config import Config
from pydantic import SecretStr

from backend.config import Settings
from backend.exercise import BASE, D, command, prepare, uid
from backend.main import create_app
from backend.persistence.db import now, stamp

_migration_lock = Lock()  # Alembic uses a process-wide context proxy.


def replay(settings: Settings, seed: int) -> dict:
    from fastapi.testclient import TestClient

    with TemporaryDirectory(prefix="resilinet-drill-") as directory:
        root = Path(directory)
        isolated = settings.model_copy(
            update={
                "db_path": root / "drill.sqlite3",
                "signing_key_dir": root / "keys",
                "signing_active_key_id": None,
                "jwt_key": SecretStr(token_hex(32)),
            }
        )
        repo = Path(__file__).resolve().parents[1]
        cfg = Config(str(repo / "alembic.ini"))
        cfg.set_main_option("script_location", str(repo / "migrations").replace("%", "%%"))
        cfg.attributes["settings"] = isolated
        with _migration_lock:
            alembic.upgrade(cfg, "head")
        coord, volunteer = token_hex(32), token_hex(32)
        prepare(isolated, coord, volunteer, replay_first=True).dispose()
        with TestClient(create_app(isolated)) as client:
            return _exercise(client, coord, volunteer, seed)


def _exercise(client, coord, volunteer, seed):
    def login(name, password):
        res = client.post("/api/auth/login", json={"username": name, "password": password})
        res.raise_for_status()
        return {"Authorization": "Bearer " + res.json()["access_token"]}

    coordinator = login("demo", coord)
    field = login("field", volunteer)

    def call(path, data=None, *, method=None, actor=coordinator):
        url = path if path.startswith("/api/") else BASE + path
        response = client.request(
            method or ("GET" if data is None else "POST"), url, headers=actor, json=data
        )
        if not response.is_success:
            raise RuntimeError(path, response.status_code, response.json()["error"]["code"])
        return response.json()

    def request(**extra):
        return dict(schema_version=1, request_id=str(uuid4()), **extra)

    dashboard = "/api/dashboard?disaster_id=" + D
    start = call(dashboard)
    pid = uid("drill-plan")
    plan = call(
        "/api/allocate?disaster_id=" + D,
        dict(schema_version=1, plan_id=pid, warehouse_id=uid("depot")),
    )
    call(f"/plans/{pid}/approve", command(1))
    execution = call(f"/plans/{pid}/execute", dict(**command(2), volunteer_id=uid("field")))
    aid = execution["assignment_ids"][0]
    task = "/assignments/" + aid
    call("/responders/me/heartbeat", request(transport_mode="car"), actor=field)
    call("/responders/me/location-sharing/start", request(), actor=field)
    call(task + "/acknowledge", request(), actor=field)
    assigned = call(dashboard)

    def move(lat, lon):
        call(
            "/responders/telemetry",
            dict(
                schema_version=1,
                event_id=str(uuid4()),
                assignment_id=aid,
                latitude=lat,
                longitude=lon,
                accuracy_m=8.0,
                observed_at=stamp(now()),
                location_source="gps",
            ),
            actor=field,
        )
        return call(dashboard)["responder_positions"][0]["position_status"]

    origin = move(12.9, 77.5)
    call(
        task + "/route-target",
        dict(
            **command(1), from_node_id=uid("depot"), to_node_id=uid("willow"), transport_mode="car"
        ),
        method="PUT",
    )
    before = call(task + "/route/calculate", request())
    blocked = before["road_ids"][0]
    hazard = call(
        "/hazards/observations",
        dict(
            schema_version=1,
            event_id=str(uuid4()),
            road_id=blocked,
            hazard_type="flooding",
            reported_severity=0.95,
            observed_at=stamp(now()),
            description="Exercise bridge closure",
            simulation_mode=True,
            scenario_id="flood-drill",
        ),
        actor=field,
    )
    call(
        f"/hazards/{hazard['hazard_id']}/decision",
        dict(
            **command(1),
            decision="confirmed_blocked",
            effective_severity=0.95,
            blocked_modes=["all"],
            reason="Exercise closure",
        ),
    )
    stale = call("/missions/" + aid, actor=field)["route_requires_acknowledgement"]
    after = call(task + "/route/calculate", request())
    if not stale or not after["road_ids"] or blocked in after["road_ids"]:
        raise RuntimeError("Exercise reroute failed")
    version = after["assignment_version"]
    call(task + "/route/ack", dict(**command(version), route_id=after["route_id"]), actor=field)
    call(task + "/pickup", command(version), actor=field)
    call(task + "/mission-status", request(status="en_route"), actor=field)
    destination = move(12.93, 77.53)
    call(task + "/mission-status", request(status="arrived"), actor=field)
    qty = 1 + seed % (plan["items"][0]["quantity"] - 1)
    delivered = call(
        "/api/deliveries?disaster_id=" + D,
        dict(
            schema_version=1,
            assignment_id=aid,
            event_id=str(uuid4()),
            expected_version=version + 1,
            captured_at=stamp(now()),
            items=[dict(resource_id=uid("water"), unit="piece", quantity=qty)],
        ),
        actor=field,
    )
    call("/receipts/process", method="POST")
    detail = call("/deliveries/" + delivered["delivery_id"])
    signed = call("/receipts/" + detail["receipt_id"])
    check = call(
        "/api/receipts/verify",
        dict(schema_version=1, receipt=signed["receipt"], signature_b64=signed["signature_b64"]),
        actor={},
    )
    final = call(dashboard)
    reconciliation = call("/reconciliation")
    if not check["cryptographic_valid"] or not check["trusted_issuer"] or reconciliation["total"]:
        raise RuntimeError("Exercise reconciliation failed")

    def route(result):
        return {key: result[key] for key in ("status", "road_ids", "distance_m", "geometry_status")}

    return {
        "sos_arrival": {"reports": start["counts"]["reports"], "submission_attempts": 4},
        "intelligence_processing": {
            "jobs": start["jobs"],
            "confirmed_demand": start["demand"][0]["confirmed"],
        },
        "incident_created": {"incidents": start["counts"]["incidents"]},
        "zone_silent_or_congested": {"silent_candidates": start["counts"]["silent_candidates"]},
        "allocation_planned": {
            "reserved": assigned["inventory"][0]["reserved"],
            "mission": assigned["tasks"][0]["mission_status"],
        },
        "route_calculated": {"primary_route": route(before), "origin_fix": origin},
        "hazard_blocks_primary_route": {"blocked_roads": [blocked], "route_invalidated": stale},
        "reroute_or_fail_safely": {"replacement_route": route(after)},
        "delivery_recorded": {
            "delivery_state": delivered["assignment_lifecycle_status"],
            "delivered": qty,
            "destination_fix": destination,
        },
        "receipt_signed": {
            "simulated_receipt": {
                "payload": {"trusted_operational_issuer": False, "simulation_only": True},
                "verified_in_exercise": check["cryptographic_valid"],
            }
        },
        "dashboard_updated": {
            "simulated_dashboard": {
                "counts": final["counts"],
                "signatures": final["signatures"],
                "in_transit": final["inventory"][0]["in_transit"],
                "outstanding": final["demand"][0]["outstanding"],
                "reconciliation_errors": reconciliation["total"],
            }
        },
    }
