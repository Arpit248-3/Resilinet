"""Add lot inventory tracking, allocation executions, custody tracking, and immutable stock ledger."""

from alembic import op

from backend.persistence import v1, v6

revision = "0006"
down_revision = "0005"


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v6.TABLES, v6.IMMUTABLE)


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
