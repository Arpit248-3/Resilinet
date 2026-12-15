"""Development only. Synthetic scenario in a fresh migrated database."""

import argparse
import os
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from backend.config import DEMO_USER, Settings
from backend.engine_adapter import ArpitIntelligenceAdapter
from backend.integrations import arpit_probes
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as D
from backend.maintenance import seed
from backend.persistence import v1, v2, v3
from backend.persistence.db import database, now, stamp, write
from backend.security import create_identity, hasher
from backend.trust_ops import provision_signing_key
from backend.worker import process_one

BASE = f"/api/disasters/{D}"
ZONES = ["Willow Bend", "Reed Crossing", "Mill Bank"]


def uid(name):
    return str(uuid5(UUID(D), name))


def command(version):
    return dict(schema_version=1, request_id=str(uuid4()), expected_version=version)


def require_exercise(settings):
    if settings.environment != "development":
        raise ValueError("Exercise mode requires a separate development environment")


def build():
    settings = Settings()
    require_exercise(settings)
    app = create_app(settings, arpit_probes())
    app.mount(
        "/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend/dist", html=True)
    )
    return app


def prepare(settings, password, volunteer_password, *, base_only=False, replay_first=False):
    from fastapi.testclient import TestClient

    require_exercise(settings)
    if (
        not settings.signing_key_dir
        or len(volunteer_password) < 32
        or volunteer_password == password
    ):
        raise ValueError(
            "Provide a separate signing directory and two distinct random exercise passwords"
        )
    engine = database(settings)
    with engine.connect() as c:
        if c.scalar(select(v1.disasters.c.disaster_id)):
            raise ValueError("Use a fresh migrated database for the exercise")
    seed(engine, password)
    encoded = hasher.hash(volunteer_password)
    with write(engine) as s:
        create_identity(s, uid("field"), "field", encoded)
        s.execute(
            v1.memberships.insert().values(
                disaster_id=D, user_id=uid("field"), role="reporter", status="active"
            )
        )
        for user, role in [(DEMO_USER, "coordinator"), (uid("field"), "volunteer")]:
            s.execute(
                v3.grants.insert().values(
                    disaster_id=D,
                    user_id=user,
                    role=role,
                    inventory_write=int(role == "coordinator"),
                )
            )
        for zone in ZONES:
            s.execute(
                v2.zones.insert().values(
                    disaster_id=D, zone_id=uid(zone), name=zone, geometry_json="{}"
                )
            )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=D,
                warehouse_id=uid("depot"),
                zone_id=uid(ZONES[2]),
                name="Mill Bank depot",
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=D, resource_id=uid("water"), name="Water packs", unit="piece"
            )
        )
    provision_signing_key(engine, settings, D)
    with TestClient(create_app(settings)) as client:
        token = client.post("/api/auth/login", json=dict(username="demo", password=password))
        token.raise_for_status()
        client.headers["Authorization"] = "Bearer " + token.json()["access_token"]

        def send(method, path, **data):
            r = client.request(method, BASE + path, json=data)
            if not r.is_success:
                raise RuntimeError(path, r.status_code, r.text)
            return r.json()

        send(
            "POST",
            "/inventory",
            **command(0),
            warehouse_id=uid("depot"),
            resource_id=uid("water"),
            quantity=40,
            unit="piece",
        )
        for i, zone in enumerate(ZONES):
            send(
                "PUT",
                f"/zones/{uid(zone)}/telemetry",
                **command(1),
                population_estimate=[450, 2100, 180][i],
                hazard_severity=[0.6, 0.95, 0.05][i],
                connectivity_estimate=[0.6, 0.01, 0.95][i],
                connectivity_status=["degraded", "confirmed_loss", "connected"][i],
                last_observation_at=stamp(now()),
                evidence_coverage=[0.8, 0.1, 0.9][i],
            )
        sim = dict(simulation_mode=True, scenario_id="flood-drill")
        for key, kind, index, x, y in [
            ("depot", "depot", 2, 12.9, 77.5),
            ("ford", "junction", 1, 12.91, 77.51),
            ("ridge", "junction", 2, 12.92, 77.52),
            ("willow", "village", 0, 12.93, 77.53),
        ]:
            send(
                "PUT",
                f"/roads/nodes/{uid(key)}",
                **command(0),
                name=key.title(),
                kind=kind,
                zone_id=uid(ZONES[index]),
                location=dict(latitude=x, longitude=y, source="manual"),
                **sim,
            )
        for a, b, length in [
            ("depot", "ford", 100),
            ("ford", "willow", 100),
            ("depot", "ridge", 250),
            ("ridge", "willow", 250),
        ]:
            send(
                "PUT",
                f"/roads/edges/{uid(a + '-' + b)}",
                **command(0),
                source_node_id=uid(a),
                destination_node_id=uid(b),
                distance_m=length,
                baseline_hazard_severity=0.1,
                allowed_modes=["car", "truck"],
                **sim,
            )
        if not base_only:
            incident = uid("willow-incident")
            for i, (age, people, description) in enumerate(
                [
                    (1, 12, "Twelve people stranded at Willow Bend. Need water and rescue."),
                    (
                        3,
                        20,
                        "Twenty people at Willow Bend need clean water. No rescue boat needed.",
                    ),
                    (1500, 8, "Eight people waiting for drinking water at Willow Bend."),
                ]
            ):
                event = uid("sos" + str(i))
                auth = client.headers.pop("Authorization")
                capability = {"X-Report-Capability": os.urandom(32).hex()}
                payload = dict(
                    schema_version=1,
                    event_id=event,
                    captured_at=stamp(now() - timedelta(minutes=age)),
                    text=description,
                    affected_people=people,
                )
                r = client.post(BASE + "/sos", headers=capability, json=payload)
                if replay_first and i == 0:
                    r.raise_for_status()
                    r = client.post(BASE + "/sos", headers=capability, json=payload)
                client.headers["Authorization"] = auth
                r.raise_for_status()
                send(
                    "PUT",
                    f"/reports/{event}/incident",
                    schema_version=1,
                    change_id=uid("link" + str(i)),
                    expected_version=0,
                    incident_id=incident,
                    create_incident=i == 0,
                )
            analyzer = ArpitIntelligenceAdapter(settings)
            for _ in range(3):
                if not process_one(engine, settings, "exercise", analyzer):
                    raise RuntimeError("Missing analysis job")
            phase = client.get(BASE + f"/incidents/{incident}/state").json()
            phase = send(
                "PUT",
                f"/incidents/{incident}/state",
                **command(phase["version"]),
                state="response_pending",
                reason="assessment",
                needs=[dict(resource_id=uid("water"), quantity=60, unit="piece")],
            )
            send(
                "POST",
                f"/incidents/{incident}/override",
                **command(phase["version"]),
                zone_id=uid(ZONES[0]),
                reason="Exercise coordinator prioritised conflicting field estimates",
                urgency_score=0.95,
                confidence_score=0.35,
                priority_score=0.9,
                emergency_review=True,
            )
            send("POST", "/zones/assess", schema_version=1)
        client.post("/api/auth/logout").raise_for_status()
    return engine


def ensure(settings, password, volunteer_password):
    """Seed only an empty demo. Validate existing identities and keys without rewriting them."""
    from backend.security import verify_password
    from backend.trust_ops import resolve_active_signing_key

    require_exercise(settings)
    engine = database(settings)
    with engine.connect() as conn:
        scopes = conn.scalars(select(v1.disasters.c.disaster_id)).all()
        if scopes:
            if scopes != [D]:
                raise ValueError("Unrelated database. Choose a new demo directory.")
            for actor, secret in ((DEMO_USER, password), (uid("field"), volunteer_password)):
                stored = conn.scalar(
                    select(v3.credentials.c.password_hash).filter_by(user_id=actor)
                )
                if not stored or not verify_password(stored, secret):
                    raise ValueError("Use the original demo credentials or a fresh directory.")
            resolve_active_signing_key(conn, settings, D)
            if not conn.scalar(select(v1.reports.c.event_id).filter_by(disaster_id=D)):
                raise ValueError("Incomplete demo. Choose a fresh directory.")
            return
    prepare(settings, password, volunteer_password).dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-only", action="store_true")
    parser.add_argument("--ensure", action="store_true")
    args = parser.parse_args()
    credentials = (os.environ["RESILINET_DEMO_TOKEN"], os.environ["RESILINET_FIELD_PASSWORD"])
    if args.ensure:
        ensure(Settings(), *credentials)
    else:
        prepare(Settings(), *credentials, base_only=args.base_only)
    print("Synthetic exercise ready", D)
