"""Frozen schema 0005. Versioned intelligence provenance, overrides, silent zones, and plan staleness."""

from sqlalchemy import CheckConstraint, Column, Float, Index, Integer, UniqueConstraint

from .v1 import number, ref, scoped, state, text_col

report_intelligence = scoped(
    "report_intelligence",
    "job_id",
    ref("jobs", "job_id"),
    text_col("event_id"),
    ref("reports", "event_id"),
    text_col("incident_id", optional=True),
    ref("incidents", "incident_id"),
    number("input_version", 1),
    number("incident_version", 0),
    number("evidence_revision", 0),
    number("result_schema_version", 1),
    text_col("snapshot_fingerprint"),
    CheckConstraint("length(snapshot_fingerprint)=64"),
    text_col("nlp_version"),
    text_col("evidence_version"),
    text_col("priority_version"),
    Column(
        "urgency_score",
        Float,
        CheckConstraint("urgency_score IS NULL OR urgency_score BETWEEN 0 AND 1"),
    ),
    Column(
        "confidence_score",
        Float,
        CheckConstraint("confidence_score IS NULL OR confidence_score BETWEEN 0 AND 1"),
    ),
    Column(
        "priority_score",
        Float,
        CheckConstraint("priority_score IS NULL OR priority_score BETWEEN 0 AND 1"),
    ),
    Column("score_min", Float, CheckConstraint("score_min IS NULL OR score_min BETWEEN 0 AND 1")),
    Column("score_max", Float, CheckConstraint("score_max IS NULL OR score_max BETWEEN 0 AND 1")),
    Column(
        "people_estimate",
        Integer,
        CheckConstraint("people_estimate IS NULL OR people_estimate >= 0"),
    ),
    Column(
        "emergency_review", Integer, CheckConstraint("emergency_review IN (0,1)"), nullable=False
    ),
    Column("requires_review", Integer, CheckConstraint("requires_review IN (0,1)"), nullable=False),
    text_col("proposed_group_id", optional=True),
    ref("incidents", "proposed_group_id", "incident_id"),
    state("active", "superseded"),
    text_col("output_json"),
    text_col("computed_at"),
    Index("ix_report_intel_incident", "disaster_id", "incident_id", "status"),
    Index("ix_report_intel_event", "disaster_id", "event_id", "computed_at"),
)

human_overrides = scoped(
    "human_overrides",
    "override_id",
    text_col("request_id"),
    state("incident", "zone", name="target_kind"),
    text_col("target_id"),
    number("entity_version", 1),
    number("evidence_revision", 0),
    text_col("original_job_id", optional=True),
    ref("jobs", "original_job_id", "job_id"),
    text_col("original_assessment_json", optional=True),
    text_col("actor_id"),
    ref("memberships", "actor_id", "user_id"),
    text_col("reason"),
    text_col("override_json"),
    text_col("source_evidence_json"),
    text_col("recorded_at"),
    UniqueConstraint("disaster_id", "request_id"),
    Index("ix_override_target", "disaster_id", "target_kind", "target_id", "recorded_at"),
)

incident_intelligence_state = scoped(
    "incident_intelligence_state",
    "incident_id",
    ref("incidents", "incident_id"),
    text_col("zone_id", optional=True),
    ref("zones", "zone_id"),
    number("incident_version", 1),
    number("evidence_revision", 1),
    text_col("active_job_id", optional=True),
    ref("jobs", "active_job_id", "job_id"),
    number("active_fence", 0),
    text_col("active_snapshot_fingerprint", optional=True),
    Column(
        "urgency_score",
        Float,
        CheckConstraint("urgency_score IS NULL OR urgency_score BETWEEN 0 AND 1"),
    ),
    Column(
        "confidence_score",
        Float,
        CheckConstraint("confidence_score IS NULL OR confidence_score BETWEEN 0 AND 1"),
    ),
    Column(
        "priority_score",
        Float,
        CheckConstraint("priority_score IS NULL OR priority_score BETWEEN 0 AND 1"),
    ),
    Column(
        "people_estimate",
        Integer,
        CheckConstraint("people_estimate IS NULL OR people_estimate >= 0"),
    ),
    Column(
        "emergency_review", Integer, CheckConstraint("emergency_review IN (0,1)"), nullable=False
    ),
    Column("requires_review", Integer, CheckConstraint("requires_review IN (0,1)"), nullable=False),
    Column("stale", Integer, CheckConstraint("stale IN (0,1)"), nullable=False),
    text_col("assessment_json"),
    text_col("override_id", optional=True),
    ref("human_overrides", "override_id"),
    Column("override_stale", Integer, CheckConstraint("override_stale IN (0,1)"), nullable=False),
    text_col("updated_at"),
)

zone_telemetry = scoped(
    "zone_telemetry",
    "zone_id",
    ref("zones", "zone_id"),
    number("version", 1),
    number("evidence_revision", 1),
    Column(
        "population_estimate",
        Integer,
        CheckConstraint("population_estimate IS NULL OR population_estimate > 0"),
    ),
    Column(
        "hazard_severity",
        Float,
        CheckConstraint("hazard_severity IS NULL OR hazard_severity BETWEEN 0 AND 1"),
    ),
    Column(
        "connectivity_estimate",
        Float,
        CheckConstraint("connectivity_estimate IS NULL OR connectivity_estimate BETWEEN 0 AND 1"),
    ),
    state("unknown", "confirmed_loss", "degraded", "connected", name="connectivity_status"),
    text_col("last_observation_at", optional=True),
    Column(
        "evidence_coverage",
        Float,
        CheckConstraint("evidence_coverage IS NULL OR evidence_coverage BETWEEN 0 AND 1"),
    ),
    text_col("updated_at"),
)

zone_assessments = scoped(
    "zone_assessments",
    "assessment_id",
    text_col("zone_id"),
    ref("zones", "zone_id"),
    number("zone_version", 1),
    number("evidence_revision", 1),
    number("result_schema_version", 1),
    text_col("algorithm_version"),
    text_col("snapshot_fingerprint"),
    CheckConstraint("length(snapshot_fingerprint)=64"),
    text_col("observed_at"),
    text_col("classification"),
    state("urgent", "high", "standard", "routine", "unknown", name="estimated_risk"),
    Column(
        "confidence", Float, CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1")
    ),
    text_col("reason_codes_json"),
    text_col("recommended_action"),
    state("fresh", "unknown", "stale", name="freshness"),
    Column(
        "outreach_candidate",
        Integer,
        CheckConstraint("outreach_candidate IN (0,1)"),
        nullable=False,
    ),
    Column(
        "suspected_unmet_demand",
        Integer,
        CheckConstraint("suspected_unmet_demand IN (0,1)"),
        nullable=False,
    ),
    Column("stale", Integer, CheckConstraint("stale IN (0,1)"), nullable=False),
    text_col("output_json"),
    text_col("computed_at"),
    Index("ix_zone_assessments_zone", "disaster_id", "zone_id", "stale", "computed_at"),
)

allocation_plan_states = scoped(
    "allocation_plan_states",
    "plan_id",
    ref("allocation_plans", "plan_id"),
    number("plan_version", 1),
    Column("stale", Integer, CheckConstraint("stale IN (0,1)"), nullable=False),
    text_col("stale_reason", optional=True),
    text_col("snapshot_fingerprint"),
    CheckConstraint("length(snapshot_fingerprint)=64"),
    text_col("algorithm_version"),
    text_col("proposal_json"),
    text_col("updated_at"),
)

TABLES = (
    report_intelligence,
    human_overrides,
    incident_intelligence_state,
    zone_telemetry,
    zone_assessments,
    allocation_plan_states,
)
IMMUTABLE = (human_overrides,)
