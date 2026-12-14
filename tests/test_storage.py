import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from backend.config import Settings
from backend.maintenance import DEMO_DISASTER, DEMO_USER, seed, snapshot
from backend.persistence import v1 as db
from backend.persistence.db import TABLES, database, now, stamp, write
from tests.support import TOKEN, migrate, rows


def test_existing_upgrade(settings, item):
    migrate(settings, "0001")
    engine = database(settings)
    with engine.begin() as conn:
        scope = DEMO_DISASTER
        at = stamp(now())
        conn.execute(
            db.disasters.insert().values(
                disaster_id=scope, name="existing", status="active", updated_at=at
            )
        )
        conn.execute(
            db.users.insert().values(user_id=DEMO_USER, status="active", token_hash="fixture")
        )
        conn.execute(
            db.memberships.insert().values(
                disaster_id=scope, user_id=DEMO_USER, role="reporter", status="active"
            )
        )
        from backend.schemas import SOS

        conn.execute(
            db.reports.insert().values(
                disaster_id=scope,
                user_id=DEMO_USER,
                event_id=item["event_id"],
                captured_at=item["captured_at"],
                received_at=at,
                original_json=SOS(**item).model_dump_json(),
                clock_suspect=0,
            )
        )
        conn.execute(
            db.jobs.insert().values(
                disaster_id=scope,
                job_id=str(uuid4()),
                event_id=item["event_id"],
                job_type="analyze_sos",
                input_version=1,
                status="pending",
                max_attempts=3,
                next_retry_at=at,
                created_at=at,
            )
        )
    before = [rows(engine, t) for t in db.TABLES]
    assert "inventory" not in inspect(engine).get_table_names()
    migrate(settings)
    migrate(settings)
    assert [rows(engine, t) for t in db.TABLES] == before
    assert set(inspect(engine).get_table_names()) == {t.name for t in TABLES} | {"alembic_version"}


def test_connections_and_fk(engine, settings):
    with engine.connect() as first, engine.connect() as second:
        assert first.connection.driver_connection is not second.connection.driver_connection
        for conn in (first, second):
            for key, value in [
                ("foreign_keys", 1),
                ("journal_mode", "wal"),
                ("synchronous", 2),
                ("busy_timeout", settings.busy_ms),
            ]:
                assert conn.exec_driver_sql("PRAGMA " + key).scalar() == value
            with pytest.raises(IntegrityError, match="FOREIGN KEY"):
                conn.execute(
                    db.memberships.insert().values(
                        disaster_id=DEMO_DISASTER,
                        user_id=str(uuid4()),
                        role="operator",
                        status="active",
                    )
                )
            conn.rollback()


def test_seed_and_rollback(engine):
    seed(engine, TOKEN)
    seed(engine, TOKEN)
    for table in [db.users, db.disasters, db.memberships]:
        assert len(rows(engine, table)) == 1
    with pytest.raises(ValueError):
        seed(engine, "x" * 40)
    with pytest.raises(RuntimeError), write(engine) as session:
        session.execute(db.users.update().values(status="inactive"))
        raise RuntimeError("rollback")
    assert rows(engine, db.users)[0].status == "active"


def test_append_only_and_duplicate(engine, accepted):
    original = rows(engine, db.reports)[0]._asdict()
    with pytest.raises(IntegrityError), write(engine) as session:
        session.execute(db.reports.insert().values(**original))
    for stmt in [
        db.reports.delete(),
        db.reports.update().values(original_json="{}"),
        db.reports.insert().prefix_with("OR REPLACE").values(**original),
        db.jobs.update().values(input_version=2),
        db.jobs.delete(),
        db.audit.delete(),
        db.disasters.delete(),
        db.jobs.update().values(status="bogus"),
    ]:
        with pytest.raises(IntegrityError), write(engine) as session:
            session.execute(stmt)
    assert rows(engine, db.reports)[0]._asdict() == original


def test_inventory_constraints(engine):
    from backend.persistence.v2 import inventory, resources, warehouses, zones

    zone, warehouse, resource = (str(uuid4()) for _ in range(3))
    scope = DEMO_DISASTER
    with write(engine) as s:
        s.execute(
            zones.insert().values(disaster_id=scope, zone_id=zone, name="A", geometry_json="{}")
        )
        s.execute(
            warehouses.insert().values(
                disaster_id=scope, warehouse_id=warehouse, zone_id=zone, name="B"
            )
        )
        s.execute(
            resources.insert().values(disaster_id=scope, resource_id=resource, name="C", unit="g")
        )
    for qty, reserved in [(-1, 0), (1, 2), (3, -1), (1.5, 0)]:
        with pytest.raises(IntegrityError), write(engine) as s:
            s.execute(
                inventory.insert().values(
                    disaster_id=scope,
                    stock_id=str(uuid4()),
                    warehouse_id=warehouse,
                    resource_id=resource,
                    on_hand=qty,
                    reserved=reserved,
                    updated_at=stamp(now()),
                )
            )
    assert not rows(engine, inventory)


def test_backup_restore_live_wal(engine, client, settings, tmp_path, item):
    from tests.support import PATH

    backup, restore = tmp_path / "backup.sqlite3", tmp_path / "restored.sqlite3"
    with engine.connect() as reader:
        reader.exec_driver_sql("BEGIN")
        assert reader.exec_driver_sql("SELECT count(*) FROM reports").scalar() == 0
        assert client.post(PATH, json=item).status_code == 202
        assert reader.exec_driver_sql("SELECT count(*) FROM reports").scalar() == 0
        assert settings.db_path.with_name(settings.db_path.name + "-wal").stat().st_size > 0
        snapshot(settings.db_path, backup)
    snapshot(backup, restore)
    with pytest.raises(FileExistsError):
        snapshot(backup, settings.db_path)
    restored = database(Settings(db_path=restore))
    for table in (db.reports, db.jobs, db.audit, db.users):
        assert rows(engine, table) == rows(restored, table)
        assert len(rows(restored, table)) == 1
    with closing(sqlite3.connect(restore)) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_query_plans(engine):
    checks = [
        ("reports WHERE disaster_id=? AND event_id=?", "sqlite_autoindex_reports"),
        ("jobs WHERE status=? AND next_retry_at<=?", "ix_jobs_due"),
        ("jobs WHERE status=? AND lease_until<=?", "ix_jobs_expired"),
        ("incidents WHERE disaster_id=? AND status=?", "ix_incidents_status"),
        ("audit_events WHERE disaster_id=? ORDER BY recorded_at", "ix_audit_time"),
        (
            "inventory WHERE disaster_id=? AND warehouse_id=? AND resource_id=?",
            "sqlite_autoindex_inventory",
        ),
        ("assignments WHERE disaster_id=? AND user_id=? AND status=?", "ix_assignments_owner"),
        ("hazards WHERE disaster_id=? AND zone_id=? AND status=?", "ix_hazards_zone"),
        ("sos_events WHERE status=? AND disaster_id=? AND candidate_id=?", "ix_sos_dependencies"),
        ("sos_events WHERE disaster_id=? AND parent_id=?", "ix_sos_children"),
        ("sos_events WHERE disaster_id=? AND root_id=?", "ix_sos_chain"),
        (
            "incident_transitions WHERE disaster_id=? AND incident_id=? AND version=?",
            "sqlite_autoindex_incident_transitions",
        ),
        (
            "report_intelligence WHERE disaster_id=? AND incident_id=? AND status=?",
            "ix_report_intel_incident",
        ),
        (
            "zone_assessments WHERE disaster_id=? AND zone_id=? AND stale=? ORDER BY computed_at",
            "ix_zone_assessments_zone",
        ),
        (
            "stock_lots WHERE disaster_id=? AND stock_id=? AND suitability=?",
            "ix_stock_lots_lookup",
        ),
        (
            "assignment_states WHERE disaster_id=? AND lifecycle_status=?",
            "ix_assignment_states_status",
        ),
        (
            "assignment_item_custody WHERE disaster_id=? AND assignment_id=?",
            "ix_custody_assignment",
        ),
        (
            "stock_ledger WHERE disaster_id=? AND stock_id=? ORDER BY recorded_at",
            "ix_stock_ledger_stock",
        ),
        (
            "road_edges WHERE disaster_id=? AND source_node_id=? AND destination_node_id=?",
            "ix_road_edges_nodes",
        ),
        (
            "authoritative_hazards WHERE disaster_id=? AND road_id=? AND operational_state=?",
            "ix_auth_hazards_road",
        ),
        (
            "hazard_reports WHERE disaster_id=? AND target_hazard_id=? ORDER BY received_at",
            "ix_hazard_reports_target",
        ),
        (
            "assignment_route_states WHERE disaster_id=? AND status=?",
            "ix_route_states_status",
        ),
        (
            "route_records WHERE disaster_id=? AND assignment_id=? ORDER BY calculated_at",
            "ix_route_records_assign",
        ),
        (
            "delivery_observation_records WHERE disaster_id=? AND assignment_id=? ORDER BY received_at",
            "ix_deliv_obs_records_assign",
        ),
        (
            "delivery_observation_states WHERE disaster_id=? AND business_status=?",
            "ix_deliv_obs_state",
        ),
        (
            "delivery_records WHERE disaster_id=? AND assignment_id=? ORDER BY validated_at",
            "ix_delivery_records_assign",
        ),
        (
            "delivery_states WHERE disaster_id=? AND signature_status=?",
            "ix_delivery_states_sig",
        ),
        (
            "signing_key_metadata WHERE disaster_id=? AND status=? ORDER BY activated_at",
            "ix_signing_keys_status",
        ),
        (
            "receipt_signing_jobs WHERE status=? AND next_retry_at<=?",
            "ix_receipt_jobs_due",
        ),
        (
            "receipt_records WHERE disaster_id=? AND assignment_id=? ORDER BY issued_at",
            "ix_receipt_records_assign",
        ),
        (
            "delivery_corrections WHERE disaster_id=? AND original_delivery_id=? ORDER BY recorded_at",
            "ix_delivery_corr_orig",
        ),
    ]
    with engine.connect() as conn:
        for fragment, index in checks:
            plan = conn.exec_driver_sql(
                "EXPLAIN QUERY PLAN SELECT * FROM " + fragment, ("x",) * fragment.count("?")
            ).all()
            assert index in str(plan)
