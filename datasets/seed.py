"""Create a fresh local flood-v1 database, or validate in memory with no path."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker

from contracts.events import event_digest

HERE = Path(__file__).resolve().parent
CONTRACTS = HERE.parent / "contracts"


def validate_flood(scenario: dict, context: dict, spec: dict) -> None:
    """Check wire shapes and cross-file references that SQLite cannot infer."""
    def check(name, value):
        schema = {"components": spec["components"], "$ref": f"#/components/schemas/{name}"}
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)

    check("FloodScenario", scenario)
    check("SigningKey", context["signing_key"])
    check("Uuid", context["incident"]["id"])
    if context["version"] != scenario["version"]:
        raise ValueError("Mismatched fixture versions")
    users = context["users"]
    roles = {user["role"]: user["id"] for user in users}
    expected = spec["components"]["schemas"]["Token"]["properties"]["role"]["enum"]
    if set(roles) != set(expected) or len(users) != len(expected):
        raise ValueError("Expected one synthetic user per role")
    for user in users:
        check("Uuid", user["id"])
    if context["signing_key"]["issuer_id"] != roles["responder"]:
        raise ValueError("Signing key must belong to the fixture responder")

    villages = {v["id"] for v in scenario["villages"]}
    nodes = villages | {scenario["depot"]["id"], scenario["shelter"]["id"]}
    if len(nodes) != len(scenario["villages"]) + 2:
        raise ValueError("Duplicate node ID")
    for road in scenario["roads"]:
        endpoints = {road["source_node_id"], road["destination_node_id"]}
        if len(endpoints) != 2 or not endpoints <= nodes:
            raise ValueError("Road must connect two distinct fixture nodes")
    reports = scenario["reports"]
    signals = context["evidence_signals"]
    for row in reports + signals + context["demands"]:
        if row["village_id"] not in villages:
            raise ValueError("Expected a village reference")
    if any(row["depot_id"] != scenario["depot"]["id"] for row in scenario["inventory"]):
        raise ValueError("Expected a depot reference")
    if any(row["reserved"] for row in scenario["inventory"]):
        raise ValueError("The exercise begins without reservations")
    skus = {row["sku"] for row in scenario["inventory"]}
    for demand in context["demands"]:
        if demand["sku"] not in skus:
            raise ValueError("Unknown demand SKU in flood-v1")
        if type(demand["quantity"]) is not int or demand["quantity"] <= 0:
            raise ValueError("Expected a positive integer demand")
    silent = villages - {r["village_id"] for r in reports}
    if silent != set(scenario["potential_silent_zone_ids"]):
        raise ValueError("Silent-zone labels disagree with report counts")
    blocked = {r["id"] for r in scenario["roads"] if r["blocked"]}
    if blocked != {r["road_id"] for r in scenario["blockage_reports"]}:
        raise ValueError("Blocked roads disagree with field observations")
    cutoff = datetime.fromisoformat(scenario["as_of"])
    for signal in signals:
        check("Uuid", signal["id"])
        check("Timestamp", signal["observed_at"])
        if not isinstance(signal["supports_claim"], bool):
            raise ValueError("Expected boolean supports_claim")
        key = signal["independent_source_key"]
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Expected a non-empty source key")
    if any(datetime.fromisoformat(r["observed_at"]) > cutoff
           for r in reports + signals + scenario["blockage_reports"]):
        raise ValueError("Observation after the exercise cutoff")


def load_flood() -> tuple[dict, dict]:
    scenario = json.loads((HERE / "flood-v1.json").read_text(encoding="utf-8"))
    context = json.loads((HERE / "flood-v1-context.json").read_text(encoding="utf-8"))
    spec = yaml.safe_load((CONTRACTS / "openapi.yaml").read_text(encoding="utf-8"))
    validate_flood(scenario, context, spec)
    return scenario, context


def seed(db: sqlite3.Connection) -> None:
    """Load both fixtures into an empty connection. No authentication credentials."""
    data, context = load_flood()
    incident = context["incident"]["id"]
    cutoff = data["as_of"]
    actors = {user["role"]: user["id"] for user in context["users"]}

    def receipt(row: dict, actor: str, kind: str, payload: dict) -> None:
        event = {
            "event_id": row["id"],
            "schema_version": 1,
            "kind": kind,
            "observed_at": row["observed_at"],
            "payload": payload,
        }
        db.execute(
            """INSERT INTO sync_events
               (event_id, incident_id, actor_id, kind, schema_version, observed_at, committed_at, event_sha256)
               VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
            (row["id"], incident, actor, kind, row["observed_at"], cutoff, event_digest(event)),
        )
        db.execute(
            """INSERT INTO audit_log (incident_id, actor_id, action, record_id, occurred_at)
               VALUES (?, ?, ?, ?, ?)""",
            (incident, actor, kind, row["id"], cutoff),
        )

    db.executescript((CONTRACTS / "schema.sql").read_text(encoding="utf-8"))
    with db:
        db.execute("INSERT INTO incidents (id, name) VALUES (:id, :name)", context["incident"])
        db.executemany(
            """INSERT INTO users (id, incident_id, username, role)
               VALUES (:id, :incident, :username, :role)""",
            (dict(user, incident=incident) for user in context["users"]),
        )
        db.execute(
            """INSERT INTO signing_keys (id, issuer_id, public_key, revoked_at)
               VALUES (:id, :issuer_id, :public_key, :revoked_at)""",
            context["signing_key"],
        )
        for kind, rows in (
            ("village", data["villages"]), ("depot", [data["depot"]]), ("shelter", [data["shelter"]])
        ):
            for row in rows:
                db.execute(
                    """INSERT INTO nodes (id, incident_id, kind, name, latitude, longitude,
                       population_estimate, hazard_severity, connectivity_estimate, capacity)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (row["id"], incident, kind, row["name"], row["location"]["latitude"],
                     row["location"]["longitude"], row.get("population_estimate"),
                     row.get("hazard_severity"), row.get("connectivity_estimate"), row.get("capacity")),
                )
        db.executemany(
            """INSERT INTO roads (id, incident_id, source_node_id, destination_node_id,
               distance_m, hazard_severity, blocked) VALUES (:id, :incident, :source_node_id,
               :destination_node_id, :distance_m, :hazard_severity, :blocked)""",
            (dict(row, incident=incident) for row in data["roads"]),
        )
        for report in data["reports"]:
            payload = {key: report[key] for key in ("village_id", "text", "locale")}
            receipt(report, actors["citizen"], "report.created", payload)
            db.execute(
                """INSERT INTO reports (id, incident_id, village_id, text, locale)
                   VALUES (:id, :incident, :village_id, :text, :locale)""",
                dict(report, incident=incident),
            )
            for status in ("triaged", "resolved"):
                if report["status"] == "received":
                    break
                db.execute("UPDATE reports SET status = ? WHERE id = ?", (status, report["id"]))
                db.execute(
                    """INSERT INTO audit_log
                       (incident_id, actor_id, action, record_id, occurred_at, reason)
                       VALUES (?, ?, ?, ?, ?, 'Synthetic review')""",
                    (incident, actors["coordinator"], f"report.{status}", report["id"], cutoff),
                )
                if status == report["status"]:
                    break
        for observation in data["blockage_reports"]:
            payload = {
                "road_id": observation["road_id"],
                "blocked": True,
                "reason": "Synthetic field observation",
            }
            receipt(observation, actors["responder"], "road.status_reported", payload)
            db.execute(
                """INSERT INTO road_reports (id, incident_id, road_id, blocked, reason)
                   VALUES (?, ?, ?, 1, ?)""",
                (observation["id"], incident, observation["road_id"], payload["reason"]),
            )
        db.executemany(
            """INSERT INTO inventory (incident_id, depot_id, sku, on_hand, reserved)
               VALUES (:incident, :depot_id, :sku, :on_hand, :reserved)""",
            (dict(row, incident=incident) for row in data["inventory"]),
        )
        db.executemany(
            """INSERT INTO demands (incident_id, village_id, sku, quantity)
               VALUES (:incident, :village_id, :sku, :quantity)""",
            (dict(row, incident=incident) for row in context["demands"]),
        )
        db.executemany(
            """INSERT INTO evidence_signals (id, incident_id, village_id, source, independent_source_key,
               observed_at, supports_claim) VALUES (:id, :incident, :village_id, :source,
               :independent_source_key, :observed_at, :supports_claim)""",
            (dict(row, incident=incident) for row in context["evidence_signals"]),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, help="New SQLite file. Existing files are refused.")
    args = parser.parse_args()
    with closing(sqlite3.connect(":memory:")) as db:
        seed(db)
        if db.execute("PRAGMA foreign_key_check").fetchall() or db.execute(
            "PRAGMA integrity_check"
        ).fetchone() != ("ok",):
            raise RuntimeError("Fixture failed SQLite integrity checks")
        if args.path:
            try:
                args.path.touch(exist_ok=False)
            except FileExistsError:
                parser.error(f"File already exists: {args.path}")
            with closing(sqlite3.connect(args.path)) as target:
                db.backup(target)
        print(f"flood-v1 validated and loaded into {args.path or 'memory'}")


if __name__ == "__main__":
    main()
