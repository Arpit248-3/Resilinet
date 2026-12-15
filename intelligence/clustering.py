"""Explainable, conservative mass-SOS candidate clustering (advisory only).

Groups redundant nearby emergency reports describing the same physical incident so
coordinators can review and link them faster without losing individual SOS provenance
or inflating affected-population totals.

Important epistemic boundaries:
- Output is strictly ADVISORY (`advisory_only = True`) and requires human confirmation.
- Coordinates and timestamps never prove physical causality or merge raw reports.
- Population counts from overlapping reports are NEVER blindly summed (max/range kept).
- Bounded diameter + time span prevent transitive spatial chaining across km.
"""

from __future__ import annotations

import math
import re
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .classifier import load_classifier, terms, vector
from .interfaces import SosInput
from .sos import extract_sos

CLUSTER_VERSION = "candidate-cluster-v1"
DEFAULT_PAIR_THRESHOLD = 0.56
HARD_MAX_DISTANCE_M = 2500.0
HARD_MAX_TIME_GAP_S = 12 * 3600.0
PREFERRED_RADIUS_M = 750.0
PREFERRED_TIME_WINDOW_S = 4 * 3600.0
LAT_LON_GRID_DEG = 0.025  # ~2.7 km grid cell for fast candidate pruning

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "near", "have", "has",
    "are", "was", "were", "been", "being", "need", "needs", "urgent", "help",
    "please", "people", "persons", "residents", "villagers", "water", "food",
})


@dataclass(frozen=True)
class ClusterReport:
    event_id: str
    text: str
    captured_at: datetime
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    zone_id: str | None = None
    landmark: str | None = None
    needs: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    people_estimate: int | None = None
    source_key: str | None = None


@dataclass(frozen=True)
class PairScore:
    compatible: bool
    similarity: float
    distance_m: float | None
    time_gap_s: float
    spatial_score: float | None
    temporal_score: float
    category_score: float
    semantic_score: float
    landmark_score: float | None
    missing_features: tuple[str, ...]
    reasons: tuple[str, ...]
    veto_reason: str | None = None


@dataclass(frozen=True)
class CandidateCluster:
    cluster_id: str
    algorithm_version: str
    advisory_only: bool
    anchor_event_id: str
    event_ids: tuple[str, ...]
    report_count: int
    independent_source_count: int
    cohesion_score: float
    max_diameter_m: float | None
    max_time_span_s: float
    shared_categories: tuple[str, ...]
    shared_needs: tuple[str, ...]
    shared_landmarks: tuple[str, ...]
    conservative_people_estimate: int | None
    reported_people_min: int | None
    reported_people_max: int | None
    population_note: str
    missing_feature_warnings: tuple[str, ...]
    explanation: tuple[str, ...]


@dataclass(frozen=True)
class ClusteringResult:
    algorithm_version: str
    advisory_only: bool
    input_report_count: int
    clusters: tuple[CandidateCluster, ...]
    singleton_event_ids: tuple[str, ...]
    chaining_vetoes: int
    elapsed_ms: float


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_r = 6_371_000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * earth_r * math.atan2(math.sqrt(h), math.sqrt(max(0.0, 1.0 - h)))


def _valid_coords(lat: float | None, lon: float | None) -> bool:
    return (
        lat is not None
        and lon is not None
        and math.isfinite(lat)
        and math.isfinite(lon)
        and -90.0 <= lat <= 90.0
        and -180.0 <= lon <= 180.0
    )


def _normalize_source_key(raw: str | None, fallback_id: str) -> str:
    clean = (raw or "").strip().casefold()
    if clean in {"", "unknown", "anonymous", "unverified", "guest"}:
        return f"anon:{fallback_id}"
    return clean


@dataclass(frozen=True)
class _PreparedReport:
    raw: ClusterReport
    has_coords: bool
    claims: frozenset[str]
    needs: frozenset[str]
    tokens: frozenset[str]
    tfidf: dict[str, float]
    landmarks: frozenset[str]
    people: int | None
    source_key: str


def _prepare(report: ClusterReport, idf: dict[str, float]) -> _PreparedReport:
    if report.captured_at.utcoffset() != timedelta(0):
        raise ValueError(f"Report {report.event_id} captured_at must be aware UTC")

    needs = set(report.needs)
    cats = set(report.categories)
    people = report.people_estimate
    landmark_tokens: set[str] = set()

    if not needs or not cats or people is None or not report.landmark:
        details = extract_sos(SosInput(text=report.text, locale="en"))
        if not needs:
            needs.update(details.analysis.needs)
        if not cats:
            cats.update(details.categories)
        if people is None:
            people = details.analysis.people_estimate
        for f in details.findings:
            if f.field == "location" and f.status == "reported":
                landmark_tokens.update(
                    w for w in re.findall(r"[a-z0-9]+", f.snippet.lower()) if len(w) >= 3
                )

    if report.landmark:
        landmark_tokens.update(
            w for w in re.findall(r"[a-z0-9]+", report.landmark.lower()) if len(w) >= 3
        )
    landmark_tokens -= _STOPWORDS
    landmark_tokens -= {"near", "beside", "behind", "outside", "opposite", "front", "location"}

    words = terms(report.text)
    tok_set = frozenset(w for w in words if len(w) >= 3 and w not in _STOPWORDS)
    vec = vector(words, idf) if words else {}

    claims = frozenset((cats | needs) - {"unknown"})
    clean_needs = frozenset(needs - {"unknown"})
    return _PreparedReport(
        raw=report,
        has_coords=_valid_coords(report.latitude, report.longitude),
        claims=claims,
        needs=clean_needs,
        tokens=tok_set,
        tfidf=vec,
        landmarks=frozenset(landmark_tokens),
        people=people if people is not None and people > 0 else None,
        source_key=_normalize_source_key(report.source_key, report.event_id),
    )


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return max(0.0, min(1.0, sum(val * b.get(k, 0.0) for k, val in a.items())))


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _score_pair(a: _PreparedReport, b: _PreparedReport) -> PairScore:
    gap_s = abs((a.raw.captured_at - b.raw.captured_at).total_seconds())
    missing: list[str] = []
    reasons: list[str] = []

    if gap_s > HARD_MAX_TIME_GAP_S:
        return PairScore(
            compatible=False,
            similarity=0.0,
            distance_m=None,
            time_gap_s=gap_s,
            spatial_score=None,
            temporal_score=0.0,
            category_score=0.0,
            semantic_score=0.0,
            landmark_score=None,
            missing_features=(),
            reasons=("Time gap exceeds 12-hour incident window",),
            veto_reason="time_window_exceeded",
        )
    temporal = max(0.0, 1.0 - (gap_s / (HARD_MAX_TIME_GAP_S)))
    if gap_s <= PREFERRED_TIME_WINDOW_S:
        temporal = 0.75 + 0.25 * (1.0 - gap_s / PREFERRED_TIME_WINDOW_S)

    distance_m: float | None = None
    spatial_score: float | None = None
    if a.has_coords and b.has_coords:
        distance_m = _haversine_m(
            float(a.raw.latitude),
            float(a.raw.longitude),
            float(b.raw.latitude),
            float(b.raw.longitude),
        )
        max_acc = max(a.raw.accuracy_m or 0.0, b.raw.accuracy_m or 0.0)
        # Wide GPS uncertainty widens allowance mildly while reducing spatial confidence
        acc_slack = min(450.0, 0.4 * max_acc)
        if distance_m > HARD_MAX_DISTANCE_M + acc_slack:
            return PairScore(
                compatible=False,
                similarity=0.0,
                distance_m=round(distance_m, 1),
                time_gap_s=gap_s,
                spatial_score=0.0,
                temporal_score=round(temporal, 3),
                category_score=0.0,
                semantic_score=0.0,
                landmark_score=None,
                missing_features=(),
                reasons=(f"Distance {distance_m:.0f} m exceeds corridor clustering cutoff",),
                veto_reason="spatial_distance_exceeded",
            )
        effective_dist = max(0.0, distance_m - 0.25 * max_acc)
        spatial_score = math.exp(-effective_dist / PREFERRED_RADIUS_M)
        if max_acc > 150.0:
            spatial_score *= 0.88
            reasons.append(f"GPS uncertainty ±{round(max_acc)} m accounted for in proximity weight")
        reasons.append(f"Spatial separation {distance_m:.0f} m")
    else:
        missing.append("coordinates")
        if a.raw.zone_id and b.raw.zone_id and a.raw.zone_id != b.raw.zone_id:
            return PairScore(
                compatible=False,
                similarity=0.0,
                distance_m=None,
                time_gap_s=gap_s,
                spatial_score=0.0,
                temporal_score=round(temporal, 3),
                category_score=0.0,
                semantic_score=0.0,
                landmark_score=None,
                missing_features=("coordinates",),
                reasons=("Explicit zones differ and coordinates are absent",),
                veto_reason="different_zones",
            )
        reasons.append("GPS coordinates missing on at least one report (certainty reduced)")

    cat_score = _jaccard(a.claims, b.claims)
    if not a.claims or not b.claims:
        missing.append("categories")
        cat_score = 0.25
    elif cat_score == 0.0:
        reasons.append("Emergency claims/needs do not overlap")

    cos_sim = _cosine(a.tfidf, b.tfidf)
    tok_jac = _jaccard(a.tokens, b.tokens)
    semantic_score = 0.55 * cos_sim + 0.45 * tok_jac
    if semantic_score >= 0.3:
        reasons.append(f"Lexical/TF-IDF similarity {semantic_score:.2f}")

    landmark_score: float | None = None
    if a.landmarks and b.landmarks:
        landmark_score = _jaccard(a.landmarks, b.landmarks)
        if landmark_score > 0:
            reasons.append("Shared landmark terms")
        else:
            reasons.append("Distinct landmark phrases named")
    else:
        missing.append("landmarks")

    # Weighted explainable fusion without letting missing features fabricate certainty
    if spatial_score is not None:
        base = 0.40 * spatial_score + 0.16 * temporal + 0.22 * cat_score + 0.22 * semantic_score
        if landmark_score is not None:
            base = 0.88 * base + 0.12 * landmark_score
    else:
        # Without coordinates, require strong landmark or zone + claim alignment and cap certainty
        zone_bonus = 0.18 if (a.raw.zone_id and a.raw.zone_id == b.raw.zone_id) else 0.0
        lm_part = landmark_score if landmark_score is not None else 0.0
        base = min(
            0.78,
            0.22 * temporal + 0.28 * cat_score + 0.30 * semantic_score + 0.24 * lm_part + zone_bonus,
        )

    return PairScore(
        compatible=base >= DEFAULT_PAIR_THRESHOLD,
        similarity=round(max(0.0, min(1.0, base)), 4),
        distance_m=round(distance_m, 1) if distance_m is not None else None,
        time_gap_s=round(gap_s, 1),
        spatial_score=round(spatial_score, 4) if spatial_score is not None else None,
        temporal_score=round(temporal, 4),
        category_score=round(cat_score, 4),
        semantic_score=round(semantic_score, 4),
        landmark_score=round(landmark_score, 4) if landmark_score is not None else None,
        missing_features=tuple(sorted(set(missing))),
        reasons=tuple(reasons),
        veto_reason=None,
    )


def cluster_sos_reports(
    reports: Iterable[ClusterReport],
    *,
    similarity_threshold: float = DEFAULT_PAIR_THRESHOLD,
    max_cluster_diameter_m: float = 1800.0,
) -> ClusteringResult:
    """Group nearby corroborating SOS messages into bounded advisory candidate clusters."""
    started = time.perf_counter()
    raw_list = list(reports)
    if not raw_list:
        return ClusteringResult(
            algorithm_version=CLUSTER_VERSION,
            advisory_only=True,
            input_report_count=0,
            clusters=(),
            singleton_event_ids=(),
            chaining_vetoes=0,
            elapsed_ms=0.0,
        )

    idf = load_classifier().idf
    # Deterministic chronological sort guarantees identical clustering order across runs
    prepared = sorted(
        (_prepare(r, idf) for r in raw_list),
        key=lambda p: (p.raw.captured_at, p.raw.event_id),
    )

    # Spatial grid index speeds up mass-SOS fan-out while no-coord reports inspect zone/all bucket
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    unmapped_indices: list[int] = []
    for idx, p in enumerate(prepared):
        if p.has_coords:
            gx = math.floor(float(p.raw.latitude) / LAT_LON_GRID_DEG)
            gy = math.floor(float(p.raw.longitude) / LAT_LON_GRID_DEG)
            grid[(gx, gy)].append(idx)
        else:
            unmapped_indices.append(idx)

    assigned = [False] * len(prepared)
    clusters: list[CandidateCluster] = []
    singletons: list[str] = []
    chaining_vetoes = 0

    for i, anchor in enumerate(prepared):
        if assigned[i]:
            continue
        assigned[i] = True
        member_indices = [i]
        pair_scores: list[PairScore] = []

        if anchor.has_coords:
            gx = math.floor(float(anchor.raw.latitude) / LAT_LON_GRID_DEG)
            gy = math.floor(float(anchor.raw.longitude) / LAT_LON_GRID_DEG)
            cand_indices = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    cand_indices.extend(grid.get((gx + dx, gy + dy), ()))
            cand_indices.extend(unmapped_indices)
            cand_indices = sorted(set(cand_indices))
        else:
            cand_indices = list(range(i + 1, len(prepared)))

        for j in cand_indices:
            if j <= i or assigned[j]:
                continue
            cand = prepared[j]
            anchor_score = _score_pair(anchor, cand)
            if anchor_score.distance_m is not None and anchor_score.distance_m > max_cluster_diameter_m:
                chaining_vetoes += 1
                continue
            if not anchor_score.compatible or anchor_score.similarity < similarity_threshold:
                continue

            # Anti-chaining guard: candidate must stay compatible & within diameter vs ALL existing members
            diameter_ok = True
            member_sims = [anchor_score.similarity]
            for existing_idx in member_indices[1:]:
                existing = prepared[existing_idx]
                between = _score_pair(existing, cand)
                if between.veto_reason is not None or (
                    between.distance_m is not None and between.distance_m > max_cluster_diameter_m
                ):
                    diameter_ok = False
                    chaining_vetoes += 1
                    break
                if (
                    abs((existing.raw.captured_at - cand.raw.captured_at).total_seconds())
                    > HARD_MAX_TIME_GAP_S
                ):
                    diameter_ok = False
                    chaining_vetoes += 1
                    break
                member_sims.append(between.similarity)

            if not diameter_ok:
                continue

            mean_sim = sum(member_sims) / len(member_sims)
            if mean_sim >= similarity_threshold * 0.9:
                assigned[j] = True
                member_indices.append(j)
                pair_scores.append(anchor_score)

        if len(member_indices) == 1:
            singletons.append(anchor.raw.event_id)
            continue

        members = [prepared[k] for k in member_indices]
        coords_members = [m for m in members if m.has_coords]
        max_diam: float | None = None
        if len(coords_members) >= 2:
            dists = [
                _haversine_m(
                    float(coords_members[a_i].raw.latitude),
                    float(coords_members[a_i].raw.longitude),
                    float(coords_members[b_i].raw.latitude),
                    float(coords_members[b_i].raw.longitude),
                )
                for a_i in range(len(coords_members))
                for b_i in range(a_i + 1, len(coords_members))
            ]
            max_diam = round(max(dists), 1)

        times = [m.raw.captured_at for m in members]
        time_span = round((max(times) - min(times)).total_seconds(), 1)
        unique_sources = len({m.source_key for m in members})
        cohesion = round(
            sum(ps.similarity for ps in pair_scores) / max(1, len(pair_scores)), 4
        )
        shared_cats = tuple(sorted({c for m in members for c in m.claims}))
        shared_needs = tuple(sorted({n for m in members for n in m.needs}))
        shared_landmarks = tuple(
            sorted(
                {lm for m in members for lm in m.landmarks if sum(1 for x in members if lm in x.landmarks) >= 2}
            )
        )
        peoples = [m.people for m in members if m.people is not None]
        missing_warnings = tuple(
            sorted({mf for ps in pair_scores for mf in ps.missing_features})
        )
        explanation = [
            f"{len(members)} reports grouped around anchor {anchor.raw.event_id[:8]} "
            f"from {unique_sources} distinct source key(s).",
            f"Mean cohesion score {cohesion:.2f} within {time_span / 60.0:.0f} min"
            + (f" and max diameter {max_diam:.0f} m." if max_diam is not None else " (partial coordinates)."),
        ]
        if len(members) > unique_sources:
            explanation.append(
                "Note: Multiple reports share a source key and do not represent independent corroboration."
            )
        if missing_warnings:
            explanation.append(
                f"Missing fields ({', '.join(missing_warnings)}) reduced clustering certainty."
            )

        clusters.append(
            CandidateCluster(
                cluster_id=f"cluster-{anchor.raw.event_id[:8]}",
                algorithm_version=CLUSTER_VERSION,
                advisory_only=True,
                anchor_event_id=anchor.raw.event_id,
                event_ids=tuple(m.raw.event_id for m in members),
                report_count=len(members),
                independent_source_count=unique_sources,
                cohesion_score=cohesion,
                max_diameter_m=max_diam,
                max_time_span_s=time_span,
                shared_categories=shared_cats,
                shared_needs=shared_needs,
                shared_landmarks=shared_landmarks,
                conservative_people_estimate=max(peoples) if peoples else None,
                reported_people_min=min(peoples) if peoples else None,
                reported_people_max=max(peoples) if peoples else None,
                population_note=(
                    "Conservative envelope shown (max reported, never summed across reports)."
                    if peoples
                    else "No explicit affected-population figure reported."
                ),
                missing_feature_warnings=missing_warnings,
                explanation=tuple(explanation),
            )
        )

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return ClusteringResult(
        algorithm_version=CLUSTER_VERSION,
        advisory_only=True,
        input_report_count=len(raw_list),
        clusters=tuple(clusters),
        singleton_event_ids=tuple(singletons),
        chaining_vetoes=chaining_vetoes,
        elapsed_ms=elapsed_ms,
    )
