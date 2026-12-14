import inspect
import json
from collections import Counter
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import pytest

from decision_engine import (
    Phase2Engine,
    ReportingReference,
    ZoneObservation,
    assess_zone,
    review_zones,
)
from decision_engine.interfaces import SilentZone, SilentZoneDetector, VillageSnapshot

NOW = datetime(2026, 12, 14, 9, tzinfo=UTC)
SILENT = ZoneObservation(village_id=UUID(int=2), population_estimate=450, hazard_severity=.95,
                         connectivity_estimate=.05, report_count=0, observed_at=NOW)
REFERENCE = ReportingReference(population=2000, reports=20, source_ref="synthetic-comparable-window")


def review(**values):
    return assess_zone(replace(SILENT, **values), as_of=NOW)


def test_disconnected_zero_reports_requires_human_outreach():
    result = review()
    assert result.classification == "high_risk_disconnected_silent_zone"
    assert result.outreach_candidate and result.investigation_priority == "urgent"
    assert result.reports_per_1000 == 0
    assert result.anomaly_score is result.expected_reports is None
    assert "reference" in result.missing_information
    assert any("neither safety nor casualties" in r for r in result.reasons)
    assert "contact" in result.verification_task
    assert result.to_contract() == SilentZone(SILENT.village_id, result.reasons)


def test_low_hazard_connected_silence_is_not_declared_safe():
    result = review(hazard_severity=.2, connectivity_estimate=.9)
    assert result.classification == "low_risk_no_reports"
    assert not result.outreach_candidate and result.to_contract() is None
    assert result.investigation_priority == "routine"
    assert result.verification_task and any("neither safety nor casualties" in r for r in result.reasons)


def test_connected_high_hazard_and_normal_reporting():
    quiet = review(connectivity_estimate=.9)
    assert quiet.classification == "high_risk_connected"
    assert quiet.investigation_priority == "high" and quiet.outreach_candidate
    present = review(connectivity_estimate=.9, report_count=5)
    assert present.classification == quiet.classification
    assert not present.outreach_candidate
    assert present.freshness == "fresh" and present.verification_task


def test_unknown_connectivity_is_not_a_disconnection():
    unknown = review(connectivity_estimate=None)
    assert unknown.classification == "unknown_connectivity"
    assert "connectivity_estimate" in unknown.missing_information
    assert unknown.investigation_priority == "high" and unknown.outreach_candidate


def test_reporting_gap_is_population_normalized():
    small = review(population_estimate=400, report_count=4, reference=REFERENCE)
    large = review(population_estimate=2000, report_count=4, reference=REFERENCE)
    assert (small.reports_per_1000, large.reports_per_1000) == (10, 2)
    assert (small.expected_reports, large.expected_reports) == (4, 20)
    assert (small.anomaly_score, large.anomaly_score) == (0, 80)
    assert not small.outreach_candidate and large.outreach_candidate
    same_rate = review(population_estimate=1000, report_count=2, reference=REFERENCE)
    assert same_rate.anomaly_score == large.anomaly_score
    assert same_rate.outreach_candidate == large.outreach_candidate
    assert review(population_estimate=400, report_count=25, reference=REFERENCE).anomaly_score == 0


def test_do_not_assume_a_baseline_or_call_one_report_an_anomaly_on_its_own():
    assert review(report_count=1).anomaly_score is None
    assert not review(report_count=1).outreach_candidate
    assert review(reference=replace(REFERENCE, reports=9), population_estimate=10000).anomaly_score is None
    assert review(reference=REFERENCE, population_estimate=250).anomaly_score is None
    assert review(reference=REFERENCE, population_estimate=300).anomaly_score == 100


def test_thresholds_and_changes_without_mutation():
    before = asdict(SILENT)
    assert review(hazard_severity=.80, connectivity_estimate=.20).investigation_priority == "urgent"
    assert review(connectivity_estimate=.60).classification == "high_risk_connected"
    assert review(connectivity_estimate=.21).classification == "high_risk_limited_connectivity"
    assert review(hazard_severity=.40).classification == "monitor"
    assert not review(hazard_severity=.79).outreach_candidate
    assert review(reference=REFERENCE, population_estimate=1000, report_count=5).outreach_candidate
    assert not review(reference=REFERENCE, population_estimate=1000, report_count=6).outreach_candidate
    assert asdict(SILENT) == before


def test_stale_screen_suppresses_current_claim_but_preserves_refresh_task():
    result = review(observed_at=NOW - timedelta(hours=12), reference=REFERENCE)
    assert result.freshness == "stale" and result.classification == "stale_observations"
    assert result.anomaly_score is None and result.to_contract() is None
    assert result.investigation_priority == "high" and "Refresh" in result.verification_task
    assert review(observed_at=NOW - timedelta(hours=11, minutes=59)).outreach_candidate
    unknown = review(observed_at=None)
    assert unknown.freshness == "unknown" and "observed_at" in unknown.missing_information
    assert unknown.outreach_candidate and any("age unknown" in r for r in unknown.reasons)


@pytest.mark.parametrize("field", ["report_count", "hazard_severity", "population_estimate"])
def test_missing_core_indicators(field):
    result = review(**{field: None})
    assert result.classification == "insufficient_data"
    assert field in result.missing_information and result.verification_task
    if field == "population_estimate":
        assert result.outreach_candidate  # High hazard and zero reports remain visible.
    else:
        assert not result.outreach_candidate
    if field == "report_count":
        assert result.reports_per_1000 is None


def test_batch_and_datetime_validation():
    assert review_zones((), as_of=NOW) == ()
    with pytest.raises(ValueError, match="per village"):
        review_zones((SILENT, SILENT), as_of=NOW)
    for invalid in (NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=5)))):
        with pytest.raises(ValueError, match="UTC"):
            review_zones((), as_of=invalid)
        with pytest.raises(ValueError, match="UTC"):
            review(observed_at=invalid)
    with pytest.raises(ValueError, match="cutoff"):
        review(observed_at=NOW + timedelta(microseconds=1))


@pytest.mark.parametrize("field,value", [
    ("population_estimate", 0), ("population_estimate", -100), ("population_estimate", 1.5),
    ("report_count", -1), ("report_count", False), ("report_count", 2**63),
    ("connectivity_estimate", float("nan")), ("connectivity_estimate", 1.3),
    ("hazard_severity", float("-inf")), ("hazard_severity", True), ("village_id", "invalid"),
    ("reference", replace(REFERENCE, reports=-1)), ("reference", replace(REFERENCE, population=0)),
    ("reference", replace(REFERENCE, source_ref=" ")),
])
def test_reject_invalid_indicators(field, value):
    with pytest.raises(ValueError):
        review(**{field: value})


def test_frozen_port_on_flood_v1_without_reference_labels():
    data = json.loads((Path(__file__).parents[2] / "datasets/flood-v1.json").read_text())
    received = Counter(village for village, report_id in {
        (r["village_id"], r["id"]) for r in data["reports"]
    })
    villages = tuple(VillageSnapshot(UUID(v["id"]), v["population_estimate"], v["hazard_severity"],
                                     v["connectivity_estimate"], received[v["id"]])
                     for v in data["villages"])
    detector: SilentZoneDetector = Phase2Engine()
    assert inspect.signature(Phase2Engine.detect_silent_zones) == inspect.signature(
        SilentZoneDetector.detect_silent_zones)
    flags = detector.detect_silent_zones(villages, as_of=datetime.fromisoformat(data["as_of"]))
    assert {flag.village_id for flag in flags} == set(map(UUID, data["potential_silent_zone_ids"]))
    assert len(flags) == 2 and all(type(f) is SilentZone and f.reasons for f in flags)
    assert all(any("age unknown" in r for r in f.reasons) for f in flags)
    assert {f.village_id for f in detector.detect_silent_zones(villages[::-1], as_of=NOW)} == {
        f.village_id for f in flags
    }
