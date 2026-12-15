"""Frozen schema 0009. Structured citizen GPS metadata, responder availability/missions/telemetry, and street edge geometry."""

from sqlalchemy import CheckConstraint, Column, Float, Index, Integer, UniqueConstraint

from .v1 import number, ref, scoped, state, text_col

report_locations = scoped(
    "report_locations",
    "event_id",
    ref("reports", "event_id"),
    Column("latitude", Float),
    Column("longitude", Float),
    Column("accuracy_m", Float),
    state("gps", "manual", "network", "unknown", name="location_source"),
    text_col("location_captured_at", optional=True),
    text_col("landmark", optional=True),
    text_col("zone_id", optional=True),
    ref("zones", "zone_id"),
    text_col("recorded_at"),
    CheckConstraint("(latitude IS NULL) = (longitude IS NULL)"),
    CheckConstraint(
        "latitude IS NULL OR (latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)"
    ),
    CheckConstraint("accuracy_m IS NULL OR accuracy_m BETWEEN 0 AND 1000000"),
    Index("ix_report_loc_zone", "disaster_id", "zone_id"),
)

responder_profiles = scoped(
    "responder_profiles",
    "user_id",
    ref("memberships", "user_id"),
    state("available", "on_mission", "off_duty", name="availability"),
    text_col("availability_updated_at"),
    state("active", "stopped", "unavailable", name="sharing_status"),
    number("sharing_seq", 0, "0"),
    text_col("sharing_started_at", optional=True),
    text_col("sharing_stopped_at", optional=True),
    text_col("latest_event_id", optional=True),
    text_col("latest_assignment_id", optional=True),
    ref("assignments", "latest_assignment_id", "assignment_id"),
    Column("latest_latitude", Float),
    Column("latest_longitude", Float),
    Column("latest_accuracy_m", Float),
    text_col("latest_observed_at", optional=True),
    text_col("latest_received_at", optional=True),
    number("version", 1, "1"),
    text_col("updated_at"),
    CheckConstraint("(latest_latitude IS NULL) = (latest_longitude IS NULL)"),
    CheckConstraint(
        "latest_latitude IS NULL OR (latest_latitude BETWEEN -90 AND 90 AND latest_longitude BETWEEN -180 AND 180)"
    ),
    CheckConstraint("latest_accuracy_m IS NULL OR latest_accuracy_m BETWEEN 0 AND 1000000"),
    Index("ix_responder_sharing", "disaster_id", "sharing_status", "latest_observed_at"),
)

responder_telemetry_idempotency = scoped(
    "responder_telemetry_idempotency",
    "event_id",
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("payload_fingerprint"),
    CheckConstraint("length(payload_fingerprint)=64"),
    text_col("result_json"),
    text_col("recorded_at"),
)

responder_telemetry_events = scoped(
    "responder_telemetry_events",
    "event_id",
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("assignment_id", optional=True),
    ref("assignments", "assignment_id"),
    Column("latitude", Float, nullable=False),
    Column("longitude", Float, nullable=False),
    Column("accuracy_m", Float, nullable=False),
    Column("sharing_active", Integer, CheckConstraint("sharing_active IN (0,1)"), nullable=False),
    Column(
        "accepted_as_latest",
        Integer,
        CheckConstraint("accepted_as_latest IN (0,1)"),
        nullable=False,
    ),
    text_col("rejection_reason", optional=True),
    text_col("observed_at"),
    text_col("received_at"),
    CheckConstraint("latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"),
    CheckConstraint("accuracy_m BETWEEN 0 AND 1000000"),
    Index("ix_responder_tel_user_time", "disaster_id", "user_id", "received_at", "event_id"),
)

assignment_mission_states = scoped(
    "assignment_mission_states",
    "assignment_id",
    ref("assignments", "assignment_id"),
    text_col("owner_user_id", optional=True),
    ref("memberships", "owner_user_id", "user_id"),
    state(
        "assigned",
        "acknowledged",
        "en_route",
        "arrived",
        "completed",
        "cancelled",
        "reconciliation_required",
        name="mission_status",
    ),
    number("version", 1, "1"),
    text_col("acknowledged_at", optional=True),
    text_col("en_route_at", optional=True),
    text_col("arrived_at", optional=True),
    text_col("completed_at", optional=True),
    text_col("last_note", optional=True),
    text_col("updated_at"),
    Index("ix_mission_owner_state", "disaster_id", "owner_user_id", "mission_status"),
)

assignment_mission_events = scoped(
    "assignment_mission_events",
    "request_id",
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    text_col("actor_id"),
    ref("memberships", "actor_id", "user_id"),
    text_col("from_status"),
    state(
        "assigned",
        "acknowledged",
        "en_route",
        "arrived",
        "completed",
        "cancelled",
        "reconciliation_required",
        name="to_status",
    ),
    number("mission_version", 1),
    text_col("observed_at"),
    text_col("recorded_at"),
    text_col("note", optional=True),
    UniqueConstraint("disaster_id", "assignment_id", "mission_version"),
    Index("ix_mission_events_assign", "disaster_id", "assignment_id", "mission_version"),
)

road_edge_geometries = scoped(
    "road_edge_geometries",
    "road_id",
    ref("road_edges", "road_id"),
    text_col("polyline_json", optional=True),
    text_col("way_id", optional=True),
    text_col("road_name", optional=True),
    number("version", 1, "1"),
    text_col("updated_at"),
)

TABLES = (
    report_locations,
    responder_profiles,
    responder_telemetry_idempotency,
    responder_telemetry_events,
    assignment_mission_states,
    assignment_mission_events,
    road_edge_geometries,
)
IMMUTABLE = (report_locations, responder_telemetry_idempotency, assignment_mission_events)
