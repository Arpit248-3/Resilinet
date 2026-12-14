"""Frozen 0003. Extend existing memberships without rewriting referenced history."""

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, Table, Text

from .v1 import metadata, number, ref, scoped, state, text_col

credentials = Table(
    "credentials",
    metadata,
    Column("user_id", Text, ForeignKey("users.user_id"), primary_key=True),
    Column("username", Text, nullable=False, unique=True),
    text_col("password_hash"),
)

sessions = Table(
    "sessions",
    metadata,
    Column("session_hash", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    text_col("expires_at"),
    text_col("revoked_at", optional=True),
    Index("ix_session_user", "user_id", "expires_at"),
)

grants = scoped(
    "access_grants",
    "user_id",
    ref("memberships", "user_id"),
    state("citizen", "volunteer", "coordinator", "administrator", name="role"),
    Column("inventory_write", Integer, nullable=False),
    CheckConstraint("inventory_write=0 OR (inventory_write=1 AND role='coordinator')"),
)

capabilities = scoped(
    "guest_capabilities",
    "event_id",
    ref("reports", "event_id"),
    text_col("secret_hash"),
    text_col("expires_at"),
)

commands = scoped(
    "security_commands",
    "request_id",
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("action"),
    text_col("entity_id"),
    text_col("fingerprint"),
    text_col("result_json"),
)

changes = scoped(
    "assignment_changes",
    "request_id",
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    text_col("old_user"),
    ref("memberships", "old_user", "user_id"),
    text_col("new_user"),
    ref("memberships", "new_user", "user_id"),
    number("previous_version", 1),
    Index("ix_previous_owner", "disaster_id", "assignment_id", "old_user", "previous_version"),
)

reviews = scoped(
    "delivery_reviews",
    "event_id",
    ref("delivery_observations", "event_id"),
    state("owner", "assignment_changed", "assisted", name="reason"),
    text_col("recovery_reason", optional=True),
)
decisions = scoped(
    "evidence_decisions",
    "event_id",
    ref("delivery_reviews", "event_id"),
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("decided_at"),
    state("verified_evidence", "rejected", name="decision"),
    text_col("reason"),
)

TABLES = (credentials, sessions, grants, capabilities, commands, changes, reviews, decisions)
IMMUTABLE = (commands, changes, reviews, decisions)
