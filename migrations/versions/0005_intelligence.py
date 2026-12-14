"""Add versioned intelligence provenance, human overrides, silent-zone telemetry/assessments, and plan staleness."""

from alembic import op

from backend.persistence import v1, v5

revision = "0005"
down_revision = "0004"


def upgrade():
    connection = op.get_bind()
    v1.create_tables(connection, v5.TABLES, v5.IMMUTABLE)
    # Historical report intelligence records cannot be deleted or rewritten, only marked superseded.
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_report_intel_cols BEFORE UPDATE OF "
        "disaster_id,job_id,event_id,incident_id,input_version,incident_version,"
        "evidence_revision,result_schema_version,snapshot_fingerprint,nlp_version,"
        "evidence_version,priority_version,urgency_score,confidence_score,priority_score,"
        "score_min,score_max,people_estimate,emergency_review,requires_review,"
        "proposed_group_id,output_json,computed_at ON report_intelligence "
        "BEGIN SELECT RAISE(ABORT,'immutable intelligence provenance'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_report_intel_state BEFORE UPDATE OF status ON report_intelligence "
        "WHEN OLD.status = 'superseded' AND NEW.status <> 'superseded' "
        "BEGIN SELECT RAISE(ABORT,'cannot unsupersede intelligence provenance'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER preserve_report_intel BEFORE DELETE ON report_intelligence "
        "BEGIN SELECT RAISE(ABORT,'preserve intelligence history'); END"
    )
    # Silent-zone assessments are immutable except marking stale 0 -> 1.
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_zone_assessment_cols BEFORE UPDATE OF "
        "disaster_id,assessment_id,zone_id,zone_version,evidence_revision,"
        "result_schema_version,algorithm_version,snapshot_fingerprint,observed_at,"
        "classification,estimated_risk,confidence,reason_codes_json,recommended_action,"
        "freshness,outreach_candidate,suspected_unmet_demand,output_json,computed_at "
        "ON zone_assessments "
        "BEGIN SELECT RAISE(ABORT,'immutable silent-zone assessment'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER protect_zone_assessment_stale BEFORE UPDATE OF stale ON zone_assessments "
        "WHEN OLD.stale = 1 AND NEW.stale <> 1 "
        "BEGIN SELECT RAISE(ABORT,'cannot unmark stale zone assessment'); END"
    )
    connection.exec_driver_sql(
        "CREATE TRIGGER preserve_zone_assessments BEFORE DELETE ON zone_assessments "
        "BEGIN SELECT RAISE(ABORT,'preserve silent-zone assessments'); END"
    )


def downgrade():
    raise RuntimeError("Forward-only. Restore a verified backup to a separate path.")
