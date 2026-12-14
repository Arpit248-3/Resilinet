"""Backfill canonical identities without changing original reports, jobs or incident versions."""

from datetime import datetime

from alembic import op
from sqlalchemy import select

from backend.canonical import event_values
from backend.persistence import v1, v4
from backend.schemas import SOS

revision = "0004"
down_revision = "0003"


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v4.TABLES, v4.IMMUTABLE)
    for page in connection.execute(select(v1.reports)).partitions(200):
        connection.execute(
            v4.events.insert(),
            [
                event_values(
                    row.disaster_id,
                    SOS.model_validate_json(row.original_json),
                    datetime.fromisoformat(row.received_at),
                )
                for row in page
            ],
        )
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_sos_identity BEFORE UPDATE OF disaster_id,event_id,"
        "candidate_id,fingerprint,event_version,late ON sos_events "
        "BEGIN SELECT RAISE(ABORT,'immutable SOS identity'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER preserve_sos_identity BEFORE DELETE ON sos_events "
        "BEGIN SELECT RAISE(ABORT,'preserve SOS identity'); END"
    )


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
