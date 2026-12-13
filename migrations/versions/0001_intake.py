"""Scope, SOS intake, processing, grouping and audit."""

from alembic import op

from backend.persistence import v1

revision = "0001"
down_revision = None


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v1.TABLES, v1.IMMUTABLE)
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_job_input BEFORE UPDATE OF disaster_id, job_id, event_id, "
        "job_type, input_version, created_at ON jobs "
        "BEGIN SELECT RAISE(ABORT, 'immutable job input'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_job_history BEFORE DELETE ON jobs "
        "BEGIN SELECT RAISE(ABORT, 'preserve processing history'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_job_fence BEFORE UPDATE ON jobs "
        "WHEN NEW.claim_version < OLD.claim_version OR NEW.attempt_count < OLD.attempt_count "
        "OR OLD.status = 'completed' "
        "BEGIN SELECT RAISE(ABORT, 'invalid job transition'); END"
    )


def downgrade():
    raise RuntimeError("Forward-only history. Restore a verified backup to a separate location.")
