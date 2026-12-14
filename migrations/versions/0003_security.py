"""Add scoped grants, session revocation, guest status and review ledgers."""

from alembic import op

from backend.persistence import v1, v3

revision = "0003"
down_revision = "0002"


def upgrade():
    v1.create_tables(op.get_bind(), v3.TABLES, v3.IMMUTABLE)


def downgrade():
    raise RuntimeError("Forward-only migrations. Restore to an isolated path.")
