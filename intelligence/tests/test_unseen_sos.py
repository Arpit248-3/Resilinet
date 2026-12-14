"""Tests for previously unseen arbitrary SOS texts and new field evidence observations (Stage 2A/2B)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from intelligence import fuse_evidence, review_sos
from intelligence.interfaces import EvidenceSignal, SosInput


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
    now = datetime(2026, 12, 14, 11, 30, tzinfo=timezone.utc)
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
