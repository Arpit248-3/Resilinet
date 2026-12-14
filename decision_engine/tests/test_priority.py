"""Synthetic factor and fairness regressions. No real incident records."""

import inspect
from dataclasses import asdict, replace
from uuid import UUID

import pytest

from decision_engine import (
    IncompletePriority,
    Phase2Engine,
    PriorityCase,
    PriorityContext,
    assess_priority,
)
from decision_engine.interfaces import Priority, PriorityInput, PriorityScorer, VillageSnapshot

ID = UUID(int=33)
CONTEXT = PriorityContext(village_id=ID, vulnerable_people=90, requested_units=100,
                          fulfilled_units=20, source_ref="synthetic-A")
A = PriorityCase(context=CONTEXT, urgency_signal=.95, people_at_risk=100,
                 connectivity_estimate=.05, hazard_severity=.90, waiting_minutes=864)
B = PriorityCase(context=replace(CONTEXT, vulnerable_people=45, fulfilled_units=60,
                                 source_ref="synthetic-B"),
                 urgency_signal=.75, people_at_risk=100, connectivity_estimate=.70,
                 hazard_severity=.55, waiting_minutes=1296)
ZERO = PriorityCase(context=replace(CONTEXT, vulnerable_people=0, fulfilled_units=100),
                    urgency_signal=0, people_at_risk=100, connectivity_estimate=1,
                    hazard_severity=0, waiting_minutes=0)


@pytest.mark.parametrize("case,values,contributions,score,category", [
    (A, (95, 90, 95, 80, 90, 60), (28.5, 22.5, 14.25, 12, 9, 3), 89.25, "critical"),
    (B, (75, 45, 30, 40, 55, 90), (22.5, 11.25, 4.5, 6, 5.5, 4.5), 54.25, "moderate"),
])
def test_proposal_examples(case, values, contributions, score, category):
    review = assess_priority(case)
    assert tuple(f.code for f in review.factors) == tuple("UVIDHW")
    assert tuple(f.value for f in review.factors) == values
    assert tuple(f.weight for f in review.factors) == (.30, .25, .15, .15, .10, .05)
    assert tuple(f.contribution for f in review.factors) == contributions
    assert all(f.provenance and not f.missing_inputs for f in review.factors)
    assert review.source_ref == case.context.source_ref
    assert review.score == score and review.score_range == (score, score)
    assert review.category == category and not review.missing_inputs
    assert review.to_contract().score == score / 100
    assert review.reasons and review.recommended_action


@pytest.mark.parametrize("changed,expected", [
    (replace(ZERO, urgency_signal=1), 30),
    (replace(ZERO, context=replace(ZERO.context, vulnerable_people=100)), 25),
    (replace(ZERO, connectivity_estimate=0), 15),
    (replace(ZERO, context=replace(ZERO.context, fulfilled_units=0)), 15),
    (replace(ZERO, hazard_severity=1), 10),
    (replace(ZERO, waiting_minutes=1440), 5),
])
def test_one_factor_at_a_time_preserves_proposal_weights(changed, expected):
    assert assess_priority(ZERO).score == 0
    assert assess_priority(changed).score == expected


def test_maximum_and_waiting_saturation():
    maximum = replace(A, context=replace(CONTEXT, vulnerable_people=100, fulfilled_units=0),
                      urgency_signal=1, hazard_severity=1, connectivity_estimate=0,
                      waiting_minutes=2**63 - 1)
    assert assess_priority(maximum).score == 100
    assert assess_priority(maximum).to_contract().score == 1
    assert assess_priority(replace(maximum, waiting_minutes=1440)).score == 100
    assert assess_priority(replace(ZERO, context=replace(ZERO.context, requested_units=0,
                                                         fulfilled_units=0))).score == 0


def test_severe_low_confidence_is_never_demoted():
    low = assess_priority(A, evidence_confidence=.001)
    high = assess_priority(A, evidence_confidence=.999)
    assert low.emergency_review and "Immediate" in low.recommended_action
    assert replace(low, evidence_confidence=high.evidence_confidence) == high
    assert low.to_contract() == high.to_contract() == assess_priority(A).to_contract()


def test_explicit_life_threat_overrides_low_or_incomplete_ranking():
    context = replace(ZERO.context, life_threatening=True)
    low = assess_priority(replace(ZERO, context=context), evidence_confidence=0)
    assert low.emergency_review and low.score == 0 and low.category == "low"
    unknown = assess_priority(PriorityCase(context=PriorityContext(village_id=ID, life_threatening=True)))
    assert unknown.emergency_review and unknown.score_range == (0, 100)
    assert unknown.category == "incomplete" and unknown.score is None
    assert "emergency review" in unknown.recommended_action


def test_missing_vulnerability_keeps_emergency_flag_and_range():
    case = replace(A, context=replace(CONTEXT, vulnerable_people=None))
    review = assess_priority(case)
    assert review.score is None and review.score_range == (66.75, 91.75)
    assert review.category == "incomplete" and review.emergency_review
    assert review.missing_inputs == ("vulnerable_people",)
    assert review.factors[1].contribution is None and review.factors[1].value is None
    with pytest.raises(IncompletePriority) as caught:
        review.to_contract()
    assert caught.value.review == review


def test_absent_and_zero_data_remain_distinct():
    unknown = assess_priority(PriorityCase(context=PriorityContext(village_id=ID)))
    assert unknown.score_range == (0, 100)
    assert set(unknown.missing_inputs) == {
        "urgency_signal", "vulnerable_people", "people_at_risk", "connectivity_estimate",
        "requested_units", "fulfilled_units", "hazard_severity", "waiting_minutes",
    }
    assert all(f.contribution is None for f in unknown.factors)
    assert assess_priority(replace(ZERO, people_at_risk=0)).score_range == (0, 25)
    assert assess_priority(replace(ZERO, context=replace(ZERO.context, fulfilled_units=None))).score_range == (0, 15)


def test_dynamic_reassessment_is_pure():
    initial = replace(ZERO, context=replace(ZERO.context, fulfilled_units=0))
    before = asdict(initial)
    r1 = assess_priority(initial)
    r2 = assess_priority(replace(initial, hazard_severity=.8, connectivity_estimate=.4, waiting_minutes=720))
    r3 = assess_priority(replace(initial, context=replace(initial.context, fulfilled_units=40)))
    assert (r1.score, r2.score, r3.score) == (15, 34.5, 9)
    assert asdict(initial) == before and assess_priority(initial) == r1


def test_frozen_contract_and_village_scope():
    raw = PriorityInput(VillageSnapshot(ID, 450, .90, .05, 3), .95, 100, 864)
    engine: PriorityScorer = Phase2Engine(CONTEXT)
    assert inspect.signature(Phase2Engine.calculate_priority) == inspect.signature(PriorityScorer.calculate_priority)
    result = engine.calculate_priority(raw)
    assert type(result) is Priority and result == assess_priority(A).to_contract()
    with pytest.raises(IncompletePriority) as caught:
        Phase2Engine().calculate_priority(raw)
    assert caught.value.review.score_range == (54.75, 94.75)
    assert caught.value.review.emergency_review
    with pytest.raises(ValueError, match="another village"):
        Phase2Engine(replace(CONTEXT, village_id=UUID(int=15))).calculate_priority(raw)
    # Neither a high population estimate nor a high report volume increases priority.
    assert engine.calculate_priority(replace(raw, village=replace(
        raw.village, population_estimate=90000, report_count=800))) == result


@pytest.mark.parametrize("field,value", [
    ("urgency_signal", -1), ("urgency_signal", float("nan")), ("hazard_severity", float("inf")),
    ("hazard_severity", 1.01), ("connectivity_estimate", True), ("connectivity_estimate", "0.5"),
    ("people_at_risk", -1), ("waiting_minutes", -1), ("waiting_minutes", 1.25),
    ("waiting_minutes", True), ("waiting_minutes", 2**63),
])
def test_invalid_input(field, value):
    with pytest.raises(ValueError):
        assess_priority(replace(A, **{field: value}))


@pytest.mark.parametrize("field,value", [
    ("vulnerable_people", 101), ("vulnerable_people", -1), ("life_threatening", 1),
    ("requested_units", 10), ("requested_units", 4.5), ("fulfilled_units", -3),
])
def test_inconsistent_context(field, value):
    with pytest.raises(ValueError):
        assess_priority(replace(A, context=replace(CONTEXT, **{field: value})))


def test_invalid_evidence_metadata():
    with pytest.raises(ValueError):
        assess_priority(A, evidence_confidence=float("nan"))
