import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import permutations
from pathlib import Path
from uuid import UUID

import pytest

from intelligence.evidence import Observation, assess_evidence, compare_reports, fuse_evidence
from intelligence.interfaces import EvidenceAssessment, EvidenceSignal, SosInput

NOW = datetime(2026, 12, 14, 9, tzinfo=UTC)
BASE = EvidenceSignal(UUID(int=1), "citizen", NOW, "household", True)
OTHER = replace(BASE, id=UUID(int=2), independent_source_key="boat crew")
REPORT = Observation(BASE.id, SosInput("Rescue needed at the east gate", "en"), NOW,
                     UUID(int=99), "voice-a")
SECOND = replace(REPORT, id=OTHER.id, independent_source_key="voice-b")


def fuse(*signals):
    result = fuse_evidence(signals, as_of=NOW)
    assert result.originals == signals
    assert 0 <= result.assessment.confidence <= 1
    assert type(result.assessment) is EvidenceAssessment
    assert result.assessment == assess_evidence(signals, as_of=NOW)
    return result


def test_exact_replay_and_distinct_correlated_observations():
    original = fuse(BASE)
    replay = fuse(BASE, BASE)
    related = fuse(BASE, replace(BASE, id=OTHER.id, source="field_team"))
    independent = fuse(BASE, OTHER)
    assert replay.replayed_ids == (BASE.id,)
    assert related.correlated_ids == (BASE.id, OTHER.id)
    assert original.assessment.confidence == replay.assessment.confidence == related.assessment.confidence
    assert independent.assessment.confidence > original.assessment.confidence
    assert independent.corroborated and not related.corroborated
    assert not independent.requires_review


def test_collision_excludes_all_versions_in_any_order():
    changed = replace(BASE, supports_claim=False)
    for signals in permutations((changed, BASE, OTHER)):
        result = fuse(*signals)
        assert result.collision_ids == (BASE.id,)
        assert result.supporting_ids == (OTHER.id,)
        assert result.assessment.confidence == fuse(OTHER).assessment.confidence
        assert result.requires_review


def test_opposition_preserved_even_with_same_source():
    same_source = replace(BASE, id=UUID(int=3), supports_claim=False)
    both = fuse(BASE, OTHER, same_source)
    assert both.contradictory and both.requires_review
    assert both.assessment.confidence < fuse(BASE, OTHER).assessment.confidence
    assert both.dissenting_ids == (same_source.id,)


@pytest.mark.parametrize("key", ["unknown", "anonymous", " ", "unverified"])
def test_unknown_authorship_never_adds_a_vote(key):
    other = replace(OTHER, independent_source_key=key)
    assert fuse(BASE, other).assessment.confidence == fuse(BASE).assessment.confidence
    assert not fuse(other, replace(BASE, independent_source_key="")).corroborated


def test_cutoff_and_decay():
    old = replace(OTHER, observed_at=NOW - timedelta(hours=12))
    future = replace(BASE, observed_at=NOW + timedelta(microseconds=1))
    result = fuse(old, BASE, future)
    assert result.stale_ids == (old.id,)
    assert result.future_ids == (future.id,) and not result.collision_ids
    assert not result.corroborated
    assert result.support_weight == 1.25
    assert fuse(old).assessment.confidence < fuse(BASE).assessment.confidence
    assert fuse().requires_review and fuse().assessment.confidence == 0
    assert fuse(future).assessment.confidence == 0


def test_timestamp_and_stance_validation():
    with pytest.raises(ValueError, match="UTC"):
        fuse(replace(BASE, observed_at=NOW.replace(tzinfo=None)))
    with pytest.raises(ValueError, match="UTC"):
        assess_evidence((), as_of=NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="boolean"):
        fuse(replace(BASE, supports_claim="false"))


def test_flood_fixture_with_disagreement():
    path = Path(__file__).parents[2] / "datasets/flood-v1-context.json"
    rows = json.loads(path.read_text())["evidence_signals"]
    signals = tuple(EvidenceSignal(UUID(r["id"]), r["source"], datetime.fromisoformat(r["observed_at"]),
                                   r["independent_source_key"], r["supports_claim"]) for r in rows)
    result = fuse(*signals)
    assert result.corroborated and result.contradictory and result.requires_review
    assert result.correlated_ids == (signals[0].id, signals[1].id)
    assert result.dissenting_ids == result.stale_ids == (signals[3].id,)
    assert result.opposition_weight == .0625
    assert result.assessment == fuse(*reversed(signals)).assessment
    assert result.assessment.confidence < fuse(*signals[:3]).assessment.confidence
    assert all("synthetic-household" not in r for r in result.assessment.reasons)


def compare(other):
    return compare_reports(REPORT, other, as_of=NOW)


def test_same_content_different_ids_remain_separate():
    assert compare(REPORT).relation == "exact_replay"
    assert compare(replace(REPORT, report=SECOND.report, village_id=None)).relation == "id_collision"
    result = compare(SECOND)
    assert result.originals == (REPORT, SECOND)
    assert result.relation == "possible_same_incident" and result.corroborated
    assert result.matching_claims == ("rescue",)
    assert not compare(replace(SECOND, independent_source_key=None)).corroborated
    assert not compare(replace(SECOND, independent_source_key="voice-a")).corroborated


def test_denial_is_not_an_independent_vote():
    result = compare(replace(SECOND, report=SosInput("No rescue required", "en-IN")))
    assert result.contradictory_claims == ("rescue",)
    assert result.requires_review and not result.corroborated


def test_differing_quantities_need_review_even_when_need_matches():
    a = replace(REPORT, report=SosInput("We need 25 litres of water", "en"))
    b = replace(SECOND, report=SosInput("Send 10 liters of water", "en"))
    result = compare_reports(a, b, as_of=NOW)
    assert result.matching_claims == ("water",)
    assert result.contradictory_claims == ("water_quantity",)
    assert result.requires_review and not result.corroborated
    other_units = replace(b, report=SosInput("Send 10 bottles of water", "en"))
    assert not compare_reports(a, other_units, as_of=NOW).contradictory_claims


def test_location_time_and_category_boundaries():
    assert compare(replace(SECOND, village_id=None)).relation == "insufficient_context"
    assert compare(replace(SECOND, village_id=UUID(int=999))).relation == "separate"
    assert compare(replace(SECOND, observed_at=NOW - timedelta(hours=3))).relation == "separate"
    assert compare(replace(SECOND, observed_at=NOW + timedelta(minutes=1))).relation == "after_cutoff"
    assert compare(replace(SECOND, report=SosInput("Our food ran out", "en"))).relation == "separate"
    assert compare(replace(SECOND, report=SosInput("We are stranded", "en"))).corroborated
    old = compare_reports(REPORT, SECOND, as_of=NOW + timedelta(days=1))
    assert old.stale_ids and not old.corroborated


def test_explicit_coordinates_precede_coarse_village_match():
    a = replace(REPORT, coordinates=(12.91, 77.52))
    b = replace(SECOND, coordinates=(12.911, 77.52))
    result = compare_reports(a, b, as_of=NOW)
    assert 110 < result.distance_m < 112 and result.corroborated
    far = replace(b, coordinates=(13, 77.52))
    assert compare_reports(a, far, as_of=NOW).relation == "separate"
    with pytest.raises(ValueError):
        replace(a, coordinates=(float("nan"), 0))
