"""Add structured citizen GPS metadata, responder availability/missions/telemetry, and street edge geometry."""

from alembic import op

from backend.persistence import v1, v9

revision = "0009"
down_revision = "0008"


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v9.TABLES, v9.IMMUTABLE)
    # Protect recorded telemetry points against in-place mutation while allowing bounded retention deletes.
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_responder_telemetry_events_UPDATE "
        "BEFORE UPDATE ON responder_telemetry_events "
        "BEGIN SELECT RAISE(ABORT, 'append-only telemetry history'); END"
    )


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
