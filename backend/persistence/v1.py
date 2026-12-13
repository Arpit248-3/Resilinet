"""Frozen 0001 schema. Add future changes in new revisions."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
)

metadata = MetaData()


def text_col(name, *, optional=False):
    return Column(name, Text, nullable=optional)


def number(name, minimum=0, default=None):
    return Column(
        name,
        Integer,
        CheckConstraint(f"typeof({name})='integer' AND {name}>={minimum}"),
        nullable=False,
        server_default=default,
    )


def version():
    return number("version", 1, "1")


def state(*values, name="status"):
    return Column(name, Text, CheckConstraint(f"{name} IN {values!r}"), nullable=False)


def scoped(name, key, *columns):
    return Table(
        name,
        metadata,
        Column(
            "disaster_id",
            Text,
            ForeignKey("disasters.disaster_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        Column(key, Text, primary_key=True),
        *columns,
    )


def ref(table, column, target=None):
    return ForeignKeyConstraint(
        ["disaster_id", column],
        [f"{table}.disaster_id", f"{table}.{target or column}"],
        ondelete="RESTRICT",
    )


disasters = Table(
    "disasters",
    metadata,
    Column("disaster_id", Text, primary_key=True),
    text_col("name"),
    state("active", "closed"),
    version(),
    text_col("updated_at"),
)

users = Table(
    "users",
    metadata,
    Column("user_id", Text, primary_key=True),
    Column("token_hash", Text, unique=True, nullable=False),
    state("active", "inactive"),
    version(),
)

memberships = scoped(
    "memberships",
    "user_id",
    ForeignKeyConstraint(["user_id"], ["users.user_id"]),
    state("reporter", "operator", name="role"),
    state("active", "inactive"),
    version(),
)

devices = scoped(
    "devices",
    "device_id",
    text_col("user_id"),
    ref("memberships", "user_id"),
    state("active", "revoked"),
    version(),
)

reports = scoped(
    "reports",
    "event_id",
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("original_json"),
    text_col("occurred_at", optional=True),
    text_col("captured_at"),
    text_col("received_at"),
    Column("clock_suspect", Integer, CheckConstraint("clock_suspect IN (0,1)"), nullable=False),
    Column("latitude", Float),
    Column("longitude", Float),
    Column("accuracy_m", Float),
    CheckConstraint("(latitude IS NULL) = (longitude IS NULL)"),
    CheckConstraint("latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"),
    CheckConstraint("accuracy_m BETWEEN 0 AND 1000000"),
    Index("ix_reports_received", "disaster_id", "received_at"),
)

incidents = scoped(
    "incidents",
    "incident_id",
    state("open", "closed"),
    version(),
    text_col("updated_at"),
    Index("ix_incidents_status", "disaster_id", "status"),
)

links = scoped(
    "report_links",
    "change_id",
    text_col("event_id"),
    ref("reports", "event_id"),
    text_col("incident_id", optional=True),
    ref("incidents", "incident_id"),
    text_col("user_id"),
    ref("memberships", "user_id"),
    version(),
    text_col("changed_at"),
    Column("created_incident", Integer, nullable=False),
    UniqueConstraint("disaster_id", "event_id", "version"),
    Index("ix_report_group", "disaster_id", "incident_id"),
)

jobs = scoped(
    "jobs",
    "job_id",
    text_col("event_id"),
    ref("reports", "event_id"),
    Column("job_type", Text, CheckConstraint("job_type='analyze_sos'"), nullable=False),
    number("input_version", 1),
    state("pending", "processing", "completed", "retryable_failure", "manual_review"),
    number("attempt_count", 0, "0"),
    number("max_attempts", 1),
    text_col("next_retry_at"),
    text_col("lease_until", optional=True),
    number("claim_version", 0, "0"),
    text_col("worker_id", optional=True),
    text_col("last_error_code", optional=True),
    text_col("created_at"),
    text_col("completed_at", optional=True),
    CheckConstraint("attempt_count<=max_attempts"),
    CheckConstraint("(status='processing')=(lease_until IS NOT NULL)"),
    CheckConstraint("status!='processing' OR worker_id IS NOT NULL"),
    CheckConstraint("(status='completed')=(completed_at IS NOT NULL)"),
    UniqueConstraint("disaster_id", "event_id", "job_type", "input_version"),
    Index("ix_jobs_due", "status", "next_retry_at"),
    Index("ix_jobs_expired", "status", "lease_until"),
)

analyses = scoped(
    "report_analyses",
    "job_id",
    ref("jobs", "job_id"),
    text_col("result_json"),
    text_col("processed_at"),
    Column("priority", Float, CheckConstraint("priority BETWEEN 0 AND 100")),
    Column("confidence", Float, CheckConstraint("confidence BETWEEN 0 AND 1")),
)

assessments = scoped(
    "incident_assessments",
    "assessment_id",
    text_col("incident_id"),
    ref("incidents", "incident_id"),
    version(),
    text_col("job_id"),
    ref("report_analyses", "job_id"),
    text_col("processed_at"),
    UniqueConstraint("disaster_id", "incident_id", "version"),
    UniqueConstraint("disaster_id", "job_id"),
)

audit = scoped(
    "audit_events",
    "audit_id",
    text_col("action"),
    text_col("entity_id"),
    text_col("user_id", optional=True),
    ref("memberships", "user_id"),
    text_col("correlation_id"),
    text_col("recorded_at"),
    Index("ix_audit_time", "disaster_id", "recorded_at"),
)

TABLES = tuple(metadata.sorted_tables)
IMMUTABLE = (reports, links, analyses, assessments, audit)


def create_tables(connection, tables, immutable):
    for table in tables:
        table.create(connection)
    for table in immutable:
        for verb in ("UPDATE", "DELETE"):
            connection.exec_driver_sql(
                f"CREATE TRIGGER protect_{table.name}_{verb} BEFORE {verb} ON {table.name} "
                "BEGIN SELECT RAISE(ABORT, 'append-only history'); END"
            )
