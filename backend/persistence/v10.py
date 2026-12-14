"""Frozen schema 0010. Responder telemetry metadata, extended mission lifecycle locks, and isolated simulation runs."""

from sqlalchemy import CheckConstraint, Column, Index, Integer, Table, Text

from .v1 import metadata, number, ref, scoped, state, text_col

responder_telemetry_metadata = scoped(
    "responder_telemetry_metadata",
    "user_id",
    ref("memberships", "user_id"),
    state("gps", "manual", "network", "unknown", name="latest_location_source"),
    state(
        "foot",
        "walking",
        "motorcycle",
        "car",
        "truck",
        "boat",
        "unknown",
        name="transport_mode",
    ),
    text_col("last_heartbeat_at", optional=True),
    text_col("availability_declared_at", optional=True),
    number("latest_sharing_seq", 0, "0"),
    Column(
        "latest_client_seq",
        Integer,
        CheckConstraint("latest_client_seq IS NULL OR latest_client_seq >= 0"),
    ),
    text_col("updated_at"),
)

responder_active_missions = scoped(
    "responder_active_missions",
    "user_id",
    ref("memberships", "user_id"),
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    state("acknowledged", "en_route", "arrived", "held", name="mission_status"),
    text_col("acquired_at"),
    Index("ix_active_mission_assignment", "disaster_id", "assignment_id", unique=True),
)

mission_lifecycle_extensions = scoped(
    "mission_lifecycle_extensions",
    "assignment_id",
    ref("assignments", "assignment_id"),
    state(
        "assigned",
        "acknowledged",
        "picked_up",
        "en_route",
        "arrived",
        "partially_delivered",
        "completed",
        "declined",
        "held",
        "reassignment_required",
        "aborted",
        "cancelled",
        "failed",
        "returned",
        "reconciliation_required",
        name="extended_status",
    ),
    text_col("previous_active_status", optional=True),
    text_col("reason", optional=True),
    text_col("updated_by", optional=True),
    number("version", 1, "1"),
    text_col("updated_at"),
)

simulation_runs = scoped(
    "simulation_runs",
    "simulation_run_id",
    state("running", "paused", "completed", "reset"),
    number("seed", 0),
    number("step_index", 0, "0"),
    number("max_steps", 1, "11"),
    text_col("input_sha256"),
    CheckConstraint("length(input_sha256)=64"),
    text_col("spec_json"),
    text_col("state_json"),
    text_col("step_history_json"),
    text_col("created_by"),
    ref("memberships", "created_by", "user_id"),
    text_col("created_at"),
    text_col("updated_at"),
    Index("ix_simulation_runs_status", "disaster_id", "status", "updated_at"),
)

worker_heartbeats = Table(
    "worker_heartbeats", metadata, Column("kind", Text, primary_key=True), text_col("seen_at")
)

TABLES = (
    worker_heartbeats,
    responder_telemetry_metadata,
    responder_active_missions,
    mission_lifecycle_extensions,
    simulation_runs,
)
IMMUTABLE = ()
