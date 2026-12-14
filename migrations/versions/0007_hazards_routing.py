"""Add versioned road graph, hazard observations/state history, and safe routing persistence."""

from alembic import op

from backend.persistence import v1, v7

revision = "0007"
down_revision = "0006"


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v7.TABLES, v7.IMMUTABLE)


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
