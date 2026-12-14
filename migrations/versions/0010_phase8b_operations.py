"""Add responder telemetry metadata, single-active-mission locks, extended mission lifecycle, and isolated simulation runs."""

from alembic import op

from backend.persistence import v1, v10

revision = "0010"
down_revision = "0009"


def upgrade():
    v1.create_tables(op.get_bind(), v10.TABLES, v10.IMMUTABLE)
    # Preserve pre-upgrade accepted missions. Conflicting legacy owners need review.
    op.execute("""
        INSERT INTO responder_active_missions
            (disaster_id,user_id,assignment_id,mission_status,acquired_at)
        SELECT disaster_id,owner_user_id,assignment_id,mission_status,updated_at
        FROM assignment_mission_states
        WHERE owner_user_id IS NOT NULL AND mission_status IN ('acknowledged','en_route','arrived')
    """)


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
