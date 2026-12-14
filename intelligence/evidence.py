"""Explainable single-claim fusion and conservative pairwise incident matching."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import asin, cos, fsum, radians, sin, sqrt
from typing import Literal
from uuid import UUID

from .interfaces import EvidenceAssessment, EvidenceSignal, SosInput
from .sos import SosDetails, extract_sos

FUSION_VERSION = "source-decay-v1"
HALF_LIFE = timedelta(hours=6)
STALE_AFTER = timedelta(hours=12)
NEAR_TIME = timedelta(hours=2)
NEAR_METRES = 500


def _age(observed_at: datetime, as_of: datetime) -> timedelta:
    if any(t.utcoffset() != timedelta(0) for t in (observed_at, as_of)):
        raise ValueError("Use aware UTC timestamps")
    return as_of - observed_at


def _key(raw: str | None) -> str | None:
    value = (raw or "").strip()
    return None if value.casefold() in {"", "unknown", "anonymous", "unverified"} else value


@dataclass(frozen=True)
class FusionDetails:
    assessment: EvidenceAssessment
    originals: tuple[EvidenceSignal, ...]
    replayed_ids: tuple[UUID, ...]
    collision_ids: tuple[UUID, ...]
    future_ids: tuple[UUID, ...]
    stale_ids: tuple[UUID, ...]
    correlated_ids: tuple[UUID, ...]
    supporting_ids: tuple[UUID, ...]
    dissenting_ids: tuple[UUID, ...]
    fresh_supporting_sources: int
    support_weight: float
    opposition_weight: float
    review_reasons: tuple[str, ...]
    method: str = FUSION_VERSION
    limitations: str = "Heuristic claim support. Requires a scoped claim and trustworthy source grouping."

    @property
    def corroborated(self) -> bool:
        return self.fresh_supporting_sources >= 2

    @property
    def contradictory(self) -> bool:
        return bool(self.supporting_ids and self.dissenting_ids)

    @property
    def requires_review(self) -> bool:
        return bool(self.review_reasons)


def fuse_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> FusionDetails:
    """All input observations must address one claim at one scoped location."""
    _age(as_of, as_of)
    by_id: dict[UUID, list[EvidenceSignal]] = defaultdict(list)
    future: set[UUID] = set()
    for signal in signals:
        if type(signal.supports_claim) is not bool:
            raise ValueError("Expected boolean supports_claim")
        if _age(signal.observed_at, as_of) < timedelta(0):
            future.add(signal.id)
        else:
            by_id[signal.id].append(signal)

    replayed, collisions, stale = set(), set(), set()
    supporting, dissenting = set(), set()
    sources: dict[str | None, list[UUID]] = defaultdict(list)
    weights: dict[bool, dict[str | None, float]] = {True: {}, False: {}}
    fresh: set[str] = set()
    for event_id, group in by_id.items():
        variants = set(group)
        if len(variants) < len(group):
            replayed.add(event_id)
        if len(variants) > 1:
            collisions.add(event_id)
            continue  # Changing the original under the same ID is never a vote.
        signal = group[0]
        age = _age(signal.observed_at, as_of)
        source = _key(signal.independent_source_key)
        sources[source].append(event_id)
        if age >= STALE_AFTER:
            stale.add(event_id)
        elif source and signal.supports_claim:
            fresh.add(source)
        (supporting if signal.supports_claim else dissenting).add(event_id)
        votes = weights[signal.supports_claim]
        votes[source] = max(votes.get(source, 0.0), 2 ** -(age / HALF_LIFE))

    def total(votes: dict[str | None, float]) -> float:
        # Unknown authors may overlap every known source. Never add them as a new vote.
        known = fsum(value for source, value in votes.items() if source is not None)
        return max(known, votes.get(None, 0.0))

    support, opposition = total(weights[True]), total(weights[False])
    confidence = support / (1.0 + support + opposition)
    correlated = {event_id for key, ids in sources.items() if key and len(ids) > 1 for event_id in ids}
    flags = []
    if collisions:
        flags.append("Conflicting versions of the same event ID excluded")
    if future:
        flags.append("Observations after cutoff excluded")
    if None in sources:
        flags.append("Source independence unknown")
    if stale:
        flags.append(f"{len(stale)} stale observations discounted")
    if supporting and dissenting:
        flags.append("Contradictory observations retained")
    if len(fresh) < 2:
        flags.append("Insufficient fresh independent corroboration")
    if not supporting and not dissenting:
        flags.append("No eligible observations")
    reasons = (
        f"{len(supporting)} supporting and {len(dissenting)} dissenting events",
        f"{len(replayed)} repeated IDs counted once at most. {len(correlated)} events share source keys.",
        f"{len(fresh)} fresh independent supporting sources. Strongest weight per source and stance.",
        f"Six-hour half-life. Support {support:.4f}, opposition {opposition:.4f}.",
        "Heuristic support divided by one plus support and opposition. No severity input.",
        *flags,
    )
    return FusionDetails(
        EvidenceAssessment(confidence, reasons), signals,
        tuple(sorted(replayed)), tuple(sorted(collisions)), tuple(sorted(future)),
        tuple(sorted(stale)), tuple(sorted(correlated)), tuple(sorted(supporting)),
        tuple(sorted(dissenting)), len(fresh), support, opposition, tuple(flags),
    )


def assess_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> EvidenceAssessment:
    return fuse_evidence(signals, as_of=as_of).assessment


@dataclass(frozen=True)
class Observation:
    """A local view of a report within one incident. Coordinates must be supplied externally."""

    id: UUID
    report: SosInput
    observed_at: datetime
    village_id: UUID | None = None
    independent_source_key: str | None = None
    coordinates: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if self.coordinates is not None:
            lat, lon = self.coordinates
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Invalid latitude or longitude")


@dataclass(frozen=True)
class ReportComparison:
    originals: tuple[Observation, Observation]
    relation: Literal["exact_replay", "id_collision", "possible_same_incident",
                      "separate", "insufficient_context", "after_cutoff"]
    source_relation: Literal["shared", "independent", "unknown"]
    matching_claims: tuple[str, ...]
    contradictory_claims: tuple[str, ...]
    stale_ids: tuple[UUID, ...]
    distance_m: float | None
    elapsed: timedelta
    reasons: tuple[str, ...]

    @property
    def corroborated(self) -> bool:
        return (self.relation == "possible_same_incident" and self.source_relation == "independent"
                and bool(self.matching_claims) and not self.stale_ids and not self.contradictory_claims)

    @property
    def requires_review(self) -> bool:
        return self.relation not in {"exact_replay", "separate"} and not self.corroborated


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(radians, a)
    lat2, lon2 = map(radians, b)
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * asin(sqrt(min(1.0, h)))


def _claims(details: SosDetails) -> tuple[set[str], set[str]]:
    excluded = {"people", "children", "elderly", "location", "distress", *details.contradictions}
    yes = {f.field for f in details.findings if f.status == "reported"}
    no = {f.field for f in details.findings if f.status == "denied"}
    return yes - excluded, no - excluded


def _amounts(details: SosDetails) -> dict[tuple[str, str], int]:
    """Compare only explicit counts in the same unit. Never convert or sum supplies."""
    return {(f.field, f.quantity.unit): f.quantity.count for f in details.findings
            if f.status == "reported" and f.field not in details.contradictions
            and f.quantity.count is not None and f.quantity.unit is not None}


def compare_reports(a: Observation, b: Observation, *, as_of: datetime) -> ReportComparison:
    """Find candidates within one supplied incident, never merge or discard reports."""
    ages = [_age(row.observed_at, as_of) for row in (a, b)]
    stale = tuple(sorted({row.id for row, age in zip((a, b), ages, strict=True) if age >= STALE_AFTER}))
    elapsed = abs(a.observed_at - b.observed_at)
    distance = _distance(a.coordinates, b.coordinates) if a.coordinates and b.coordinates else None
    same_village = a.village_id == b.village_id if a.village_id and b.village_id else None
    near = distance <= NEAR_METRES if distance is not None else same_village
    key_a, key_b = _key(a.independent_source_key), _key(b.independent_source_key)
    sources = "unknown" if None in (key_a, key_b) else "shared" if key_a == key_b else "independent"
    matches, conflicts = set(), set()
    reasons = [f"Source independence {sources}"]
    if min(ages) < timedelta(0):
        relation = "after_cutoff"
        reasons.append("At least one observation is after the cutoff")
    elif a.id == b.id:
        relation = "exact_replay" if a == b else "id_collision"
        reasons.append("Same event identifier with " + ("identical" if a == b else "different") + " fields")
    elif near is False or elapsed > NEAR_TIME:
        relation = "separate"
        reasons.append("Outside the location or time window")
    elif near is None:
        relation = "insufficient_context"
        reasons.append("No comparable coordinates or village identifiers")
    else:
        first, second = extract_sos(a.report), extract_sos(b.report)
        yes_a, no_a = _claims(first)
        yes_b, no_b = _claims(second)
        matches = yes_a & yes_b
        conflicts = (yes_a & no_b) | (yes_b & no_a)
        reasons.append("Within two hours and " + ("500 metres" if distance is not None else "same village"))
        if matches or conflicts:
            relation = "possible_same_incident"
            amounts_a, amounts_b = _amounts(first), _amounts(second)
            for field, unit in amounts_a.keys() & amounts_b.keys():
                if amounts_a[field, unit] != amounts_b[field, unit]:
                    conflicts.add(field + "_quantity")
            if matches:
                reasons.append("Shared positive claims: " + ", ".join(sorted(matches)))
            if conflicts:
                reasons.append("Check conflicting claims or changed counts for " + ", ".join(sorted(conflicts)))
        elif yes_a and yes_b:
            relation = "separate"
            reasons.append("No shared emergency category")
        else:
            relation = "insufficient_context"
            reasons.append("Insufficient explicit claims")
    if stale:
        reasons.append("Stale observation cannot corroborate a current report")
    return ReportComparison((a, b), relation, sources, tuple(sorted(matches)), tuple(sorted(conflicts)),
                            stale, distance, elapsed, tuple(reasons))
