"""Tests for previously unseen arbitrary SOS texts and new field evidence observations (Stage 2A/2B)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from intelligence import fuse_evidence, review_sos
from intelligence.interfaces import EvidenceSignal, SosInput, StructuredLocation
from intelligence.sos import extract_sos


def test_unseen_sos_multineed_negation_and_missing_counts():
    unseen_text = (
        "Overflowing canal submerged six houses by the bus stand. "
        "Two seniors need insulin and fresh drinking water, though no rescue boat is required yet. "
        "Cell coverage is cutting out intermittently."
    )
    review = review_sos(SosInput(unseen_text, "en-IN"))
    analysis = review.extraction.analysis

    assert {"medical", "water"} <= set(analysis.needs)
    assert "rescue" not in analysis.needs
    assert "connectivity_loss" in review.extraction.categories
    assert analysis.people_estimate is None  # "six houses" must not fabricate headcount
    assert "people_estimate" in review.extraction.unknown_fields
    assert all(unseen_text[f.start:f.end] == f.snippet for f in review.extraction.findings)
    assert review.requires_review


def test_unseen_sos_partial_typos_and_uncertain_headcount():
    # Two clauses: confirmed medical typo request + conditional headcount/embankment clause
    unseen_split = "Need medcal help near the primary school. Maybe 12 villagers trapped if embankment breaks."
    split_review = review_sos(SosInput(unseen_split, "en-IN"))
    assert "medical" in split_review.extraction.analysis.needs
    assert split_review.extraction.analysis.people_estimate is None  # "Maybe 12" must stay uncertain

    # Single conditional clause conservatively holds needs back as unconfirmed
    unseen_conditional = "Need medcal help near the primary school if embankment breaks, maybe 12 villagers trapped."
    cond_review = review_sos(SosInput(unseen_conditional, "en-IN"))
    assert cond_review.extraction.analysis.needs == ("unknown",)
    assert cond_review.extraction.analysis.people_estimate is None
    assert cond_review.requires_review


def test_new_field_evidence_preserves_conflicts_and_correlation():
    now = datetime(2026, 12, 14, 11, 30, tzinfo=UTC)
    signals = (
        EvidenceSignal(uuid4(), "citizen", now - timedelta(minutes=15), "tower-south", True),
        EvidenceSignal(uuid4(), "citizen", now - timedelta(minutes=10), "tower-south", True),
        EvidenceSignal(uuid4(), "field_team", now - timedelta(minutes=5), "team-alpha", False),
        EvidenceSignal(uuid4(), "hazard_feed", now - timedelta(hours=18), "gauge-04", True),
    )
    fusion = fuse_evidence(signals, as_of=now)
    assert fusion.contradictory is True
    assert fusion.fresh_supporting_sources == 1  # two citizen signals share "tower-south"
    assert len(fusion.stale_ids) == 1
    assert 0 < fusion.assessment.confidence < 0.7


def test_unseen_total_population_and_overlapping_subsets_without_summing():
    text = (
        "Ten residents are cut off at the annex, including three seniors and two children. "
        "Two people require insulin urgently and one person needs medical care."
    )
    details = extract_sos(SosInput(text, "en-IN"))
    assert details.method == "sos-en-v2"
    assert details.analysis.people_estimate == 10  # Never 10+3+2+2+1=18
    assert "people" not in details.contradictions
    assert "people_estimate" not in details.unknown_fields
    assert {"rescue", "medical"} <= set(details.analysis.needs)
    medical_counts = [f.quantity.count for f in details.findings if f.field in {"medical", "medicine"}]
    assert 2 in medical_counts and 1 in medical_counts


def test_unseen_rescue_headcount_preserves_smaller_medical_subset():
    text = "Twelve stranded on the terrace. Four children, three seniors, and two people need oxygen."
    details = extract_sos(SosInput(text, "en-IN"))
    assert details.analysis.people_estimate == 12
    assert "people" not in details.contradictions
    assert "rescue" in details.analysis.needs
    assert "medical" in details.analysis.needs


def test_unseen_conflicting_totals_and_impossible_subsets():
    conflicting = extract_sos(
        SosInput("Nine villagers waiting at the depot. Fourteen residents waiting outside.", "en-IN")
    )
    assert "people" in conflicting.contradictions
    assert conflicting.analysis.people_estimate is None
    assert "people_estimate" in conflicting.unknown_fields

    impossible_subset = extract_sos(
        SosInput("Three people trapped by water. Six people require medical assistance.", "en-IN")
    )
    assert "people" in impossible_subset.contradictions
    assert impossible_subset.analysis.people_estimate is None


def test_unseen_approximate_and_unknown_populations():
    approx = extract_sos(SosInput("Approximately fifteen villagers stranded on the bund.", "en-IN"))
    assert approx.analysis.people_estimate is None
    assert "people_estimate" in approx.unknown_fields
    assert any("ambiguous" in r.lower() for r in approx.review_reasons)

    mixed_approx = extract_sos(
        SosInput("Around ten people trapped. Four people require oxygen.", "en-IN")
    )
    assert mixed_approx.analysis.people_estimate is None

    two_subsets_no_total = extract_sos(
        SosInput("Two people need insulin. Three people need antibiotics.", "en-IN")
    )
    assert two_subsets_no_total.analysis.people_estimate is None
    assert "people_estimate" in two_subsets_no_total.unknown_fields


def test_unseen_adequacy_temporary_sufficiency_and_exhaustion():
    details = extract_sos(
        SosInput(
            "We have sufficient food for now, and medicine is temporarily adequate. "
            "However our drinking water is completely exhausted and bottled water is scarce.",
            "en-IN",
        )
    )
    assert details.analysis.needs == ("water",)
    assert "food" not in details.unknown_fields
    assert "medicine" not in details.unknown_fields
    assert "water_quantity" in details.unknown_fields  # Never fabricate litre/bottle counts
    assert "Check uncertain food" not in details.review_reasons
    assert "Check uncertain water" not in details.review_reasons
    assert "Check uncertain medicine" not in details.review_reasons

    low_food = extract_sos(SosInput("Food is not sufficient for tonight and drinking water is finished.", "en-IN"))
    assert set(low_food.analysis.needs) == {"food", "water"}
    assert "water_quantity" in low_food.unknown_fields
    assert "food_quantity" in low_food.unknown_fields


@pytest.mark.parametrize(
    "text,expected_needs,expected_absent",
    [
        (
            "Food supply is adequate at the moment, water is running low, and shelter is unavailable.",
            {"water", "shelter"},
            {"food"},
        ),
        (
            "Do not need food right now; no lack of shelter; water has been exhausted.",
            {"water"},
            {"food", "shelter"},
        ),
        (
            "No scarcity of water, though dry rations are depleted.",
            {"food"},
            {"water"},
        ),
    ],
)
def test_unseen_contrasting_conditions_and_negations(text, expected_needs, expected_absent):
    details = extract_sos(SosInput(text, "en-IN"))
    assert set(details.analysis.needs) == expected_needs
    for item in expected_absent:
        assert item not in details.analysis.needs
        assert item not in details.unknown_fields


def test_unseen_contradictory_supply_and_road_observations():
    details = extract_sos(
        SosInput(
            "We have sufficient rations for now. Actually food has run out. "
            "Bypass road is clear. Bypass road is washed away.",
            "en-IN",
        )
    )
    assert set(details.contradictions) == {"food", "road_hazard"}
    assert details.requires_review


def test_unseen_structured_vs_missing_location_preserves_verification_boundary():
    missing = extract_sos(SosInput("Water is exhausted for trapped family.", "en-IN"))
    assert missing.location_status == "unknown"
    assert not missing.device_location_present
    assert not missing.reported_incident_location_present
    assert not missing.verified_location
    assert "location" in missing.unknown_fields
    assert "Confirm location with the reporting channel" in missing.review_reasons

    gps_only = extract_sos(
        SosInput(
            "Drinking water is exhausted.",
            "en-IN",
            structured_location=StructuredLocation(
                has_coordinates=True,
                accuracy_m=14.0,
                source="gps",
                coordinates=(12.9716, 77.5946),
            ),
        )
    )
    assert gps_only.location_status == "device_gps_only"
    assert gps_only.device_location_present is True
    assert gps_only.reported_incident_location_present is False
    assert gps_only.verified_location is False
    assert "location" not in gps_only.unknown_fields
    assert "reported_incident_location" in gps_only.unknown_fields
    assert any("does not prove incident location" in r for r in gps_only.analysis.reasons)
    # Precise handset coordinates must never leak into narrative reasons or snippets.
    assert all("12.9716" not in r and "77.5946" not in r for r in gps_only.analysis.reasons)
    # Structured location never inflates urgency signal.
    assert gps_only.analysis.urgency_signal == missing.analysis.urgency_signal or (
        gps_only.analysis.urgency_signal == pytest.approx(0.6)
    )

    gps_and_landmark = extract_sos(
        SosInput(
            "Drinking water is exhausted.",
            "en-IN",
            structured_location=StructuredLocation(
                has_coordinates=True,
                accuracy_m=240.0,
                source="gps",
                landmark="Harbor Gate",
            ),
        )
    )
    assert gps_and_landmark.location_status == "reported_and_device_location"
    assert gps_and_landmark.device_location_present is True
    assert gps_and_landmark.reported_incident_location_present is True
    assert gps_and_landmark.verified_location is False
    assert "location" not in gps_and_landmark.unknown_fields
    assert "reported_incident_location" not in gps_and_landmark.unknown_fields
    assert any("Low GPS precision" in r for r in gps_and_landmark.review_reasons)
