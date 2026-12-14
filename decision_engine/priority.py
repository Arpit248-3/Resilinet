"""Proposal P in points. Only complete assessments project to the frozen ratio port."""

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal
from uuid import UUID

from ._validation import count, identifier, ratio, validate_village
from .interfaces import Priority, PriorityInput

PRIORITY_VERSION = "proposal-priority-v1"
WAIT_CAP_MINUTES = 24 * 60
EMERGENCY_URGENCY = 80
# Integer percentages keep the proposal coefficients exact until presentation.
_WEIGHTS = (("U", "urgency", 30), ("V", "vulnerability", 25), ("I", "isolation", 15),
            ("D", "unmet demand", 15), ("H", "hazard exposure", 10), ("W", "waiting time", 5))


@dataclass(frozen=True, kw_only=True)
class PriorityContext:
    """One scoped, unresolved need. Counts must use the same cohort and demand unit."""

    village_id: UUID
    vulnerable_people: int | None = None
    requested_units: int | None = None
    fulfilled_units: int | None = None
    life_threatening: bool | None = None
    source_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class PriorityCase:
    """Local nullable inputs. Never coerce missing observations into v1 numbers."""

    context: PriorityContext
    urgency_signal: float | None = None
    people_at_risk: int | None = None
    connectivity_estimate: float | None = None
    hazard_severity: float | None = None
    waiting_minutes: int | None = None

    @classmethod
    def from_contract(cls, assessment: PriorityInput,
                      context: PriorityContext | None = None) -> "PriorityCase":
        village = assessment.village
        validate_village(village)
        if context is not None and context.village_id != village.id:
            raise ValueError("Priority context belongs to another village")
        return cls(
            context=context or PriorityContext(village_id=village.id),
            urgency_signal=assessment.urgency_signal,
            people_at_risk=assessment.people_at_risk,
            connectivity_estimate=village.connectivity_estimate,
            hazard_severity=village.hazard_severity,
            waiting_minutes=assessment.waiting_minutes,
        )


@dataclass(frozen=True)
class Factor:
    code: str
    name: str
    value: float | None
    weight: float
    contribution: float | None
    provenance: str
    missing_inputs: tuple[str, ...]


@dataclass(frozen=True)
class PriorityReview:
    village_id: UUID
    source_ref: str | None
    factors: tuple[Factor, ...]
    score: float | None
    score_range: tuple[float, float]
    category: Literal["incomplete", "critical", "high", "moderate", "low"]
    missing_inputs: tuple[str, ...]
    emergency_review: bool
    recommended_action: str
    reasons: tuple[str, ...]
    evidence_confidence: float | None
    version: str = PRIORITY_VERSION

    def to_contract(self) -> Priority:
        if self.score is None:
            raise IncompletePriority(self)
        return Priority(self.score / 100, self.reasons)


class IncompletePriority(ValueError):
    """Catch at the adapter boundary. Preserve the review even when no point score exists."""

    def __init__(self, review: PriorityReview):
        self.review = review
        super().__init__(review.recommended_action + " Missing " + ", ".join(review.missing_inputs))


def _derive(case: PriorityCase) -> tuple[tuple[Fraction | None, str, tuple[str, ...]], ...]:
    c = case.context
    identifier(c.village_id)
    if c.life_threatening is not None and type(c.life_threatening) is not bool:
        raise ValueError("life_threatening must be a boolean or None")
    count("people_at_risk", case.people_at_risk)
    count("vulnerable_people", c.vulnerable_people)
    count("requested_units", c.requested_units)
    count("fulfilled_units", c.fulfilled_units)
    count("waiting_minutes", case.waiting_minutes)
    urgency = ratio("urgency_signal", case.urgency_signal)
    hazard = ratio("hazard_severity", case.hazard_severity)
    connectivity = ratio("connectivity_estimate", case.connectivity_estimate)

    vulnerability = demand = None
    if c.vulnerable_people is not None and case.people_at_risk is not None:
        if c.vulnerable_people > case.people_at_risk:
            raise ValueError("Vulnerable count exceeds people at risk")
        if case.people_at_risk:
            vulnerability = Fraction(c.vulnerable_people, case.people_at_risk)
    if c.requested_units is not None and c.fulfilled_units is not None:
        if c.fulfilled_units > c.requested_units:
            raise ValueError("Fulfillment exceeds the scoped request")
        if c.requested_units:
            demand = Fraction(c.requested_units - c.fulfilled_units, c.requested_units)
        else:
            demand = Fraction(0)  # Both counts explicitly supplied as zero.

    wait = case.waiting_minutes
    waiting = None if wait is None else Fraction(min(wait, WAIT_CAP_MINUTES), WAIT_CAP_MINUTES)
    isolation = None if connectivity is None else 1 - connectivity
    v_missing = tuple(name for name, absent in (
        ("people_at_risk", case.people_at_risk is None),
        ("positive cohort size", case.people_at_risk == 0),
        ("vulnerable_people", c.vulnerable_people is None),
    ) if absent)
    d_missing = tuple(name for name, value in (("requested_units", c.requested_units),
                                               ("fulfilled_units", c.fulfilled_units)) if value is None)
    return (
        (urgency, f"urgency_signal={case.urgency_signal}", ("urgency_signal",) if urgency is None else ()),
        (vulnerability, f"distinct vulnerable_people={c.vulnerable_people} of people_at_risk={case.people_at_risk}", v_missing),
        (isolation, f"complement of connectivity_estimate={case.connectivity_estimate}",
         ("connectivity_estimate",) if connectivity is None else ()),
        (demand, f"requested_units={c.requested_units}, verified fulfilled_units={c.fulfilled_units}", d_missing),
        (hazard, f"hazard_severity={case.hazard_severity}", ("hazard_severity",) if hazard is None else ()),
        (waiting, f"waiting_minutes={wait}, capped at {WAIT_CAP_MINUTES}", ("waiting_minutes",) if wait is None else ()),
    )


def assess_priority(case: PriorityCase, *, evidence_confidence: float | None = None) -> PriorityReview:
    """Recompute from one immutable snapshot. Evidence is display metadata only."""
    ratio("evidence_confidence", evidence_confidence)
    inputs = _derive(case)
    factors = []
    lower = Fraction(0)
    unresolved = 0
    for (code, name, percent), (value, provenance, missing) in zip(_WEIGHTS, inputs, strict=True):
        if value is None:
            unresolved += percent
            points = contribution = None
        else:
            points = float(100 * value)
            contribution = float(percent * value)
            lower += percent * value
        factors.append(Factor(code, name, points, percent / 100, contribution, provenance, missing))

    missing = tuple(key for factor in factors for key in factor.missing_inputs)
    bounds = float(lower), float(lower + unresolved)
    score = None if missing else bounds[0]
    if missing:
        category = "incomplete"
    elif lower >= 80:
        category = "critical"
    elif lower >= 60:
        category = "high"
    elif lower >= 40:
        category = "moderate"
    else:
        category = "low"

    triggers = []
    if case.context.life_threatening is True:
        triggers.append("Explicit life-threatening report")
    if factors[0].value is not None and factors[0].value >= EMERGENCY_URGENCY:
        triggers.append(f"Urgency reached {EMERGENCY_URGENCY}/100")
    if triggers:
        action = "Immediate emergency review by a human coordinator, independent of ranking."
    elif missing:
        action = "Check for immediate danger and verify missing inputs before ranking."
    elif category in {"critical", "high"}:
        action = "Request prompt coordinator review of current need and access constraints."
    else:
        action = "Review unmet needs and schedule reassessment with the coordinator."
    reasons = [action, *triggers]
    if case.context.life_threatening is None:
        reasons.append("Life threat status unknown. Screen explicitly for immediate danger.")
    if missing:
        reasons.append(f"Incomplete score in [{bounds[0]:.4f}, {bounds[1]:.4f}]. Verify " + ", ".join(missing))
    else:
        reasons.append(f"Proposal score {score:.4f}/100, {category}.")
    for factor in factors:
        if factor.value is None:
            reasons.append(f"{factor.code} {factor.name} unavailable, weight {factor.weight:.0%}.")
        else:
            reasons.append(f"{factor.code} {factor.name} {factor.value:.2f} at {factor.weight:.0%}"
                           f" contributes {factor.contribution:.2f} points.")
    return PriorityReview(case.context.village_id, case.context.source_ref, tuple(factors), score,
                          bounds, category, missing, bool(triggers), action, tuple(reasons),
                          evidence_confidence)
