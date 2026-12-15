"""Frozen schema 0004. Candidate references become foreign keys only after authorization."""

from sqlalchemy import CheckConstraint, Index, UniqueConstraint

from .v1 import number, ref, scoped, state, text_col

events = scoped(
    "sos_events",
    "event_id",
    ref("reports", "event_id"),
    text_col("fingerprint"),
    CheckConstraint("length(fingerprint)=64"),
    text_col("candidate_id", optional=True),
    number("event_version", 1),
    text_col("parent_id", optional=True),
    ref("reports", "parent_id", "event_id"),
    text_col("root_id", optional=True),
    ref("reports", "root_id", "event_id"),
    state("ready", "pending_dependency", "review", "rejected"),
    text_col("reason", optional=True),
    number("late"),
    CheckConstraint("late in (0,1) AND event_version<=32"),
    CheckConstraint("candidate_id IS NULL OR candidate_id<>event_id"),
    CheckConstraint("parent_id IS NULL OR parent_id=candidate_id"),
    CheckConstraint("(candidate_id IS NULL)=(event_version=1)"),
    CheckConstraint("status!='ready' OR root_id IS NOT NULL"),
    Index("ix_sos_dependencies", "status", "disaster_id", "candidate_id"),
    Index("ix_sos_children", "disaster_id", "parent_id"),
    Index("ix_sos_chain", "disaster_id", "root_id"),
)

transitions = scoped(
    "incident_transitions",
    "request_id",
    text_col("incident_id"),
    ref("incidents", "incident_id"),
    number("version", 1),
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("previous_state"),
    state(
        "reported",
        "assessing_needs",
        "response_pending",
        "response_in_progress",
        "partially_fulfilled",
        "resolved",
        "manual_review",
        "cancelled",
    ),
    text_col("needs_json"),
    text_col("evidence_json"),
    text_col("reason"),
    text_col("fingerprint"),
    text_col("recorded_at"),
    UniqueConstraint("disaster_id", "incident_id", "version"),
)

TABLES = (events, transitions)
IMMUTABLE = (transitions,)
