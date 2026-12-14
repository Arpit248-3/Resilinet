"""Inventory, assignment, hazard and delivery records."""

from alembic import op

from backend.persistence import v1, v2

revision = "0002"
down_revision = "0001"


def upgrade():
    v1.create_tables(op.get_bind(), v2.TABLES, v2.IMMUTABLE)


def downgrade():
    raise RuntimeError("Forward-only history. Restore a verified backup to a separate location.")
