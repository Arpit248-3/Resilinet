"""Add delivery lifecycle records, persistent Ed25519 key registry, signing jobs, receipts, and corrections."""

from alembic import op

from backend.persistence import v1, v8

revision = "0008"
down_revision = "0007"


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v8.TABLES, v8.IMMUTABLE)


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
