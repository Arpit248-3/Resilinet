"""Thin integration adapter wrapping Arpit's intelligence and decision_engine modules.

No alternative intelligence or decision algorithms live here. Missing modules fail
explicitly as unavailable rather than falling back to synthetic fixture outputs.
"""

import hashlib
import math
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib import import_module
from threading import BoundedSemaphore
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StrictInt, model_validator

from backend.canonical import canonical_json
from backend.config import Settings
from backend.integrations import (
    AnalysisInput,
    EngineBusyError,
    EngineTimeoutError,
    EngineUnavailableError,
    PermanentFailure,
)
from backend.schemas import V1, Assessment, Confidence, Model

ALLOWED_NEEDS = {"rescue", "medical", "water", "food", "shelter", "unknown"}


def _load(module_name: str):
    try:
        return import_module(module_name)
    except Exception as exc:
        raise EngineUnavailableError(f"Unavailable module: {module_name}") from exc


class BoundedEngineRunner:
    """Bound concurrent engine execution; hung timed-out threads retain their slot until exit."""

    def __init__(self, concurrency: int = 4):
        self._slots = BoundedSemaphore(concurrency)
        self._pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="resilinet-ai")

    def run(self, fn, *args, timeout_seconds: float = 10.0, **kwargs):
        if not self._slots.acquire(blocking=False):
            raise EngineBusyError("Engine execution capacity saturated")
        released = False

        def task():
            nonlocal released
            try:
                return fn(*args, **kwargs)
            finally:
                if not released:
                    released = True
                    self._slots.release()

        try:
            future = self._pool.submit(task)
        except Exception:
            if not released:
                released = True
                self._slots.release()
            raise
        try:
            return future.result(timeout=timeout_seconds)
        except FuturesTimeout as exc:
            raise EngineTimeoutError("Engine execution timed out") from exc


@dataclass(frozen=True)
class PeerObservation:
    event_id: UUID
    text: str
    locale: str
    observed_at: datetime
    source_key: str
    supports_claim: bool
    incident_id: UUID | None = None
    coordinates: tuple[float, float] | None = None
    affected_people: int | None = None
    landmark: str | None = None
    location_source: str | None = None


@dataclass(frozen=True)
class ZoneContext:
    zone_id: UUID
    population_estimate: int | None
    hazard_severity: float | None
    connectivity_estimate: float | None
    connectivity_status: str
    report_count: int


@dataclass(frozen=True)
class AnalysisSnapshot:
    disaster_id: UUID
    event_id: UUID
    input_version: int
    incident_id: UUID | None
    incident_version: int
    evidence_revision: int
    as_of: datetime
    source_key: str
    coordinates: tuple[float, float] | None
    peers: tuple[PeerObservation, ...] = ()
    zone: ZoneContext | None = None
    requested_units: int | None = None
    fulfilled_units: int | None = None
    locale: str = "en-IN"
    location_source: str | None = None
    location_accuracy_m: float | None = None
    location_captured_at: datetime | None = None
    landmark: str | None = None
    location_verified: bool = False

    @property
    def fingerprint(self) -> str:
        payload = {
            "disaster_id": str(self.disaster_id),
            "event_id": str(self.event_id),
            "input_version": self.input_version,
            "incident_id": str(self.incident_id) if self.incident_id else None,
            "incident_version": self.incident_version,
            "evidence_revision": self.evidence_revision,
            "as_of": self.as_of.astimezone(UTC).isoformat(timespec="microseconds"),
            "source_key": self.source_key,
            "coordinates": list(self.coordinates) if self.coordinates else None,
            **(
                {
                    "location_source": self.location_source,
                    "location_accuracy_m": self.location_accuracy_m,
                    "location_captured_at": (
                        self.location_captured_at.astimezone(UTC).isoformat(timespec="microseconds")
                        if self.location_captured_at
                        else None
                    ),
                    "landmark": self.landmark,
                    "location_verified": self.location_verified,
                }
                if any(
                    v is not None and v is not False
                    for v in (
                        self.location_source,
                        self.location_accuracy_m,
                        self.location_captured_at,
                        self.landmark,
                        self.location_verified,
                    )
                )
                else {}
            ),
            "peers": [
                {
                    "event_id": str(p.event_id),
                    "observed_at": p.observed_at.astimezone(UTC).isoformat(timespec="microseconds"),
                    "source_key": p.source_key,
                    "supports_claim": p.supports_claim,
                    "incident_id": str(p.incident_id) if p.incident_id else None,
                    "affected_people": p.affected_people,
                }
                for p in self.peers
            ],
            "zone": (
                {
                    "zone_id": str(self.zone.zone_id),
                    "population_estimate": self.zone.population_estimate,
                    "hazard_severity": self.zone.hazard_severity,
                    "connectivity_estimate": self.zone.connectivity_estimate,
                    "connectivity_status": self.zone.connectivity_status,
                    "report_count": self.zone.report_count,
                }
                if self.zone
                else None
            ),
            "requested_units": self.requested_units,
            "fulfilled_units": self.fulfilled_units,
            "locale": self.locale,
        }
        return hashlib.sha256(canonical_json(payload)).hexdigest()


class GroupingCandidate(Model):
    peer_event_id: UUID
    incident_id: UUID | None
    relation: str
    corroborated: bool
    reasons: tuple[str, ...]


class ValidatedIntelligenceResult(V1):
    """Strict boundary model rejecting malformed, out-of-range, or privileged AI fields."""

    disaster_id: UUID
    event_id: UUID
    incident_id: UUID | None
    input_version: StrictInt = Field(ge=1)
    incident_version: StrictInt = Field(ge=0)
    evidence_revision: StrictInt = Field(ge=0)
    snapshot_fingerprint: str = Field(min_length=64, max_length=64)
    computed_at: AwareDatetime
    nlp_version: str = Field(min_length=1, max_length=64)
    evidence_version: str = Field(min_length=1, max_length=64)
    priority_version: str = Field(min_length=1, max_length=64)
    needs: tuple[str, ...] = Field(min_length=1)
    categories: tuple[str, ...]
    urgency_score: Confidence | None
    confidence_score: Confidence | None
    priority_score: Confidence | None
    score_min: Confidence | None = None
    score_max: Confidence | None = None
    people_estimate: StrictInt | None = Field(default=None, ge=0)
    emergency_review: bool = Field(strict=True)
    requires_review: bool = Field(strict=True)
    unknown_fields: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()
    review_reasons: tuple[str, ...] = ()
    missing_inputs: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    proposed_group_id: UUID | None = None
    grouping_candidates: tuple[GroupingCandidate, ...] = ()
    limitations: str = ""
    location_status: Literal[
        "unknown",
        "text_reported",
        "device_gps_only",
        "structured_landmark",
        "reported_and_device_location",
    ] = "unknown"
    device_location_present: bool = False
    reported_incident_location_present: bool = False
    verified_location: bool = False

    @model_validator(mode="after")
    def validate_semantics(self):
        if any(n not in ALLOWED_NEEDS for n in self.needs):
            raise ValueError("Unsupported extracted need")
        if (
            self.score_min is not None
            and self.score_max is not None
            and self.score_min > self.score_max
        ):
            raise ValueError("Invalid score bounds")
        return self

    def to_assessment(self) -> Assessment:
        category = ",".join(self.categories) if self.categories else self.needs[0]
        summary_parts = [f"needs={','.join(self.needs)}"]
        if self.people_estimate is not None:
            summary_parts.append(f"people_estimate={self.people_estimate}")
        if self.emergency_review:
            summary_parts.append("emergency_review=true")
        if self.requires_review:
            summary_parts.append("requires_review=true")
        summary = "; ".join(summary_parts)[:1024]
        return Assessment(
            schema_version=1,
            category=category[:64],
            summary=summary or "sos_analysis",
            confidence=self.confidence_score,
            priority=(
                round(self.priority_score * 100.0, 4) if self.priority_score is not None else None
            ),
        )


class ValidatedZoneOutput(V1):
    zone_id: UUID
    zone_version: StrictInt = Field(ge=1)
    evidence_revision: StrictInt = Field(ge=1)
    algorithm_version: str = Field(min_length=1, max_length=64)
    snapshot_fingerprint: str = Field(min_length=64, max_length=64)
    observed_at: AwareDatetime
    classification: str = Field(min_length=1, max_length=64)
    estimated_risk: Literal["urgent", "high", "standard", "routine", "unknown"]
    confidence: Confidence | None
    freshness: Literal["fresh", "unknown", "stale"]
    outreach_candidate: bool = Field(strict=True)
    suspected_unmet_demand: bool = Field(strict=True)
    reports_per_1000: float | None = Field(default=None, strict=True, ge=0)
    expected_reports: float | None = Field(default=None, strict=True, ge=0)
    anomaly_score: float | None = Field(default=None, strict=True, ge=0, le=100)
    missing_information: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = Field(min_length=1)
    recommended_action: str = Field(min_length=1, max_length=512)


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def _is_finite_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def build_structured_location(
    if_mod: Any,
    location: Any | None,
    *,
    snapshot_coords: tuple[float, float] | None = None,
    location_source: str | None = None,
    location_accuracy_m: float | None = None,
    location_captured_at: datetime | None = None,
    landmark: str | None = None,
    verified: bool = False,
    report_captured_at: datetime | None = None,
    as_of: datetime | None = None,
):
    """Map persisted/input SOS location fields into Arpit's StructuredLocation without trust inflation."""
    reasons: list[str] = []
    if (
        location is None
        and snapshot_coords is None
        and not any(
            v is not None
            for v in (location_source, location_accuracy_m, location_captured_at, landmark)
        )
    ):
        return None, ()

    raw_lat = getattr(location, "latitude", None) if location is not None else None
    raw_lon = getattr(location, "longitude", None) if location is not None else None
    if raw_lat is None and raw_lon is None and snapshot_coords is not None:
        raw_lat, raw_lon = snapshot_coords[0], snapshot_coords[1]

    raw_source = (
        (getattr(location, "source", None) if location is not None else None)
        or location_source
        or "unknown"
    )
    if raw_source not in {"gps", "manual", "network", "unknown"}:
        reasons.append("Unrecognized location source normalized to unknown")
        src = "unknown"
    else:
        src = raw_source

    raw_acc = (
        getattr(location, "accuracy_m", None)
        if location is not None and getattr(location, "accuracy_m", None) is not None
        else location_accuracy_m
    )
    acc: float | None = None
    if raw_acc is not None:
        if _is_finite_num(raw_acc) and 0.0 <= float(raw_acc) <= 1_000_000.0:
            acc = float(raw_acc)
        else:
            reasons.append("Invalid GPS accuracy metadata ignored; confirm location precision")

    coords: tuple[float, float] | None = None
    if (raw_lat is None) != (raw_lon is None):
        reasons.append("Unpaired GPS coordinates ignored; confirm incident location")
    elif raw_lat is not None and raw_lon is not None:
        if (
            _is_finite_num(raw_lat)
            and _is_finite_num(raw_lon)
            and -90.0 <= float(raw_lat) <= 90.0
            and -180.0 <= float(raw_lon) <= 180.0
        ):
            cand = (float(raw_lat), float(raw_lon))
            if cand == (0.0, 0.0) and src == "unknown" and (acc is None or acc > 100_000.0):
                reasons.append("Placeholder (0, 0) coordinates ignored; confirm location manually")
            else:
                coords = cand
        else:
            reasons.append("Out-of-range or non-finite coordinates ignored; confirm incident site")

    raw_landmark = (
        getattr(location, "landmark", None)
        if location is not None and getattr(location, "landmark", None) is not None
        else landmark
    )
    clean_landmark = (
        raw_landmark.strip()[:256]
        if isinstance(raw_landmark, str) and raw_landmark.strip()
        else None
    )

    raw_cap = (
        getattr(location, "captured_at", None)
        if location is not None and getattr(location, "captured_at", None) is not None
        else location_captured_at
    )
    loc_cap: datetime | None = None
    if isinstance(raw_cap, datetime):
        if raw_cap.tzinfo is None:
            loc_cap = raw_cap.replace(tzinfo=UTC)
            reasons.append("Location timestamp lacked timezone; treated as uncertain")
        else:
            loc_cap = raw_cap.astimezone(UTC)

    if loc_cap is not None:
        if report_captured_at is not None:
            rep_utc = report_captured_at.astimezone(UTC)
            if loc_cap > rep_utc + timedelta(minutes=5):
                reasons.append("Location timestamp ahead of report capture; verify incident site")
            elif rep_utc - loc_cap > timedelta(hours=6):
                reasons.append("Attached GPS fix is stale relative to report capture")
        if as_of is not None:
            as_utc = as_of.astimezone(UTC)
            if loc_cap > as_utc + timedelta(minutes=5):
                reasons.append("Location timestamp is in the future relative to server assessment")

    if (
        coords is None
        and clean_landmark is None
        and acc is None
        and loc_cap is None
        and src == "unknown"
        and not verified
    ):
        return None, tuple(dict.fromkeys(reasons))

    # Citizen/device SOS metadata never self-verifies incident truth; only trusted verification flag counts.
    struct_cls = getattr(if_mod, "StructuredLocation", None)
    if struct_cls is None:
        return None, tuple(dict.fromkeys(reasons))
    loc_obj = struct_cls(
        has_coordinates=coords is not None,
        accuracy_m=acc,
        source=src,
        landmark=clean_landmark,
        captured_at=loc_cap,
        verified=bool(verified),
        coordinates=coords,
    )
    return loc_obj, tuple(dict.fromkeys(reasons))


class ArpitIntelligenceAdapter:
    """Compose Arpit's SOS extraction, evidence fusion, grouping comparison, and priority engine."""

    accepts_snapshot = True

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        runner: BoundedEngineRunner | None = None,
        loader: Any = _load,
    ):
        self.settings = settings or Settings()
        self.runner = runner or BoundedEngineRunner(self.settings.engine_concurrency)
        self.loader = loader

    def analyze_snapshot(
        self, item: AnalysisInput, snapshot: AnalysisSnapshot | None = None
    ) -> ValidatedIntelligenceResult:
        sos_mod = self.loader("intelligence.sos")
        ev_mod = self.loader("intelligence.evidence")
        if_mod = self.loader("intelligence.interfaces")
        cls_mod = self.loader("intelligence.classifier")
        prio_mod = self.loader("decision_engine.priority")

        event = item.event
        if len(event.text) > 4000:
            raise PermanentFailure("text_exceeds_nlp_limit")

        snap = snapshot or AnalysisSnapshot(
            disaster_id=item.disaster_id,
            event_id=event.event_id,
            input_version=item.input_version,
            incident_id=None,
            incident_version=0,
            evidence_revision=0,
            as_of=datetime.now(UTC),
            source_key=f"event:{event.event_id}",
            coordinates=(
                (event.location.latitude, event.location.longitude)
                if event.location and event.location.latitude is not None
                else None
            ),
        )
        as_of = snap.as_of.astimezone(UTC)
        loc_cls = getattr(if_mod, "StructuredLocation", None)
        structured_loc = None
        loc_review_flags: tuple[str, ...] = ()
        if loc_cls is not None:
            structured_loc, loc_review_flags = build_structured_location(
                if_mod,
                event.location,
                snapshot_coords=snap.coordinates,
                location_source=snap.location_source,
                location_accuracy_m=snap.location_accuracy_m,
                location_captured_at=snap.location_captured_at,
                landmark=snap.landmark,
                verified=snap.location_verified,
                report_captured_at=event.captured_at,
                as_of=as_of,
            )
            sos_input = if_mod.SosInput(event.text, snap.locale, structured_location=structured_loc)
        else:
            sos_input = if_mod.SosInput(event.text, snap.locale)
        timeout = self.settings.engine_timeout_seconds

        def execute_pipeline():
            details = sos_mod.extract_sos(sos_input)
            review_flags = [*loc_review_flags, *details.review_reasons]
            try:
                cls_review = cls_mod.review_sos(sos_input)
                for r in cls_review.review_reasons:
                    if r not in review_flags:
                        review_flags.append(r)
            except Exception:
                review_flags.append("Classifier second opinion unavailable")

            signals = [
                if_mod.EvidenceSignal(
                    id=event.event_id,
                    source="citizen",
                    observed_at=event.captured_at.astimezone(UTC),
                    independent_source_key=snap.source_key,
                    supports_claim=True,
                )
            ]
            for peer in snap.peers:
                if peer.incident_id is not None and peer.incident_id == snap.incident_id:
                    signals.append(
                        if_mod.EvidenceSignal(
                            id=peer.event_id,
                            source="citizen",
                            observed_at=peer.observed_at.astimezone(UTC),
                            independent_source_key=peer.source_key,
                            supports_claim=peer.supports_claim,
                        )
                    )
            fusion = ev_mod.fuse_evidence(tuple(signals), as_of=as_of)

            # Pairwise grouping proposals (advisory only, never auto-merges or sums counts).
            current_obs = ev_mod.Observation(
                id=event.event_id,
                report=sos_input,
                observed_at=event.captured_at.astimezone(UTC),
                village_id=snap.zone.zone_id if snap.zone else None,
                independent_source_key=snap.source_key,
                coordinates=snap.coordinates,
            )
            candidates = []
            proposed_group = None
            for peer in snap.peers:
                if peer.event_id == event.event_id:
                    continue
                if len(peer.text) > 4000:
                    review_flags.append("Peer report exceeds NLP limit for grouping comparison")
                    continue
                peer_loc, _ = build_structured_location(
                    if_mod,
                    None,
                    snapshot_coords=peer.coordinates,
                    location_source=peer.location_source,
                    landmark=peer.landmark,
                    report_captured_at=peer.observed_at,
                    as_of=as_of,
                )
                if snap.incident_id is not None and peer.incident_id == snap.incident_id:
                    if (
                        structured_loc
                        and structured_loc.landmark
                        and peer.landmark
                        and structured_loc.landmark.casefold() != peer.landmark.strip().casefold()
                    ):
                        review_flags.append(
                            "Conflicting landmarks across linked observations; verify incident site"
                        )
                    if (
                        structured_loc
                        and structured_loc.coordinates is not None
                        and peer.coordinates is not None
                        and _haversine_km(structured_loc.coordinates, peer.coordinates) > 2.0
                    ):
                        review_flags.append(
                            "Linked observations report distant coordinates; verify incident site"
                        )
                peer_report = (
                    if_mod.SosInput(peer.text, peer.locale, structured_location=peer_loc)
                    if peer_loc is not None
                    else if_mod.SosInput(peer.text, peer.locale)
                )
                peer_obs = ev_mod.Observation(
                    id=peer.event_id,
                    report=peer_report,
                    observed_at=peer.observed_at.astimezone(UTC),
                    village_id=snap.zone.zone_id if snap.zone else None,
                    independent_source_key=peer.source_key,
                    coordinates=peer.coordinates,
                )
                cmp_res = ev_mod.compare_reports(current_obs, peer_obs, as_of=as_of)
                if cmp_res.relation == "possible_same_incident":
                    candidates.append(
                        {
                            "peer_event_id": peer.event_id,
                            "incident_id": peer.incident_id,
                            "relation": cmp_res.relation,
                            "corroborated": cmp_res.corroborated,
                            "reasons": cmp_res.reasons,
                        }
                    )
                    if proposed_group is None and peer.incident_id is not None:
                        proposed_group = peer.incident_id

            analysis = details.analysis
            people_est = analysis.people_estimate
            if people_est is None and event.affected_people is not None:
                people_est = event.affected_people
            if people_est is not None and people_est > self.settings.suspicious_people_threshold:
                review_flags.append(
                    f"Suspiciously large estimate ({people_est}) requires human review"
                )

            urgency = analysis.urgency_signal
            confidence = fusion.assessment.confidence
            life_threatening = any(n in {"rescue", "medical"} for n in analysis.needs) or (
                urgency >= 0.8
            )

            # Independent priority assessment using nullable inputs (never coerce missing to 0).
            priority_score = None
            score_min = None
            score_max = None
            missing_inputs: tuple[str, ...] = ()
            prio_reasons: list[str] = []
            priority_version = prio_mod.PRIORITY_VERSION
            emergency_review = bool(life_threatening)

            if snap.zone is not None:
                waiting_min = max(
                    0, int((as_of - event.captured_at.astimezone(UTC)).total_seconds() // 60)
                )
                ctx = prio_mod.PriorityContext(
                    village_id=snap.zone.zone_id,
                    requested_units=snap.requested_units,
                    fulfilled_units=snap.fulfilled_units,
                    life_threatening=life_threatening,
                    source_ref=str(event.event_id),
                )
                case = prio_mod.PriorityCase(
                    context=ctx,
                    urgency_signal=urgency,
                    people_at_risk=people_est,
                    connectivity_estimate=(
                        None
                        if snap.zone.connectivity_status == "unknown"
                        else snap.zone.connectivity_estimate
                    ),
                    hazard_severity=snap.zone.hazard_severity,
                    waiting_minutes=waiting_min,
                )
                prio_review = prio_mod.assess_priority(case, evidence_confidence=confidence)
                priority_score = (
                    prio_review.score / 100.0 if prio_review.score is not None else None
                )
                score_min = prio_review.score_range[0] / 100.0
                score_max = prio_review.score_range[1] / 100.0
                missing_inputs = prio_review.missing_inputs
                emergency_review = bool(emergency_review or prio_review.emergency_review)
                prio_reasons.extend(prio_review.reasons)
                priority_version = (
                    prio_review.version
                    if prio_review.score is not None
                    else f"{prio_review.version}:incomplete"
                )
            else:
                missing_inputs = ("zone_context",)
                priority_version = f"{prio_mod.PRIORITY_VERSION}:incomplete"

            all_review = tuple(dict.fromkeys([*review_flags, *fusion.review_reasons]))
            requires_review = bool(
                all_review
                or details.contradictions
                or fusion.contradictory
                or details.requires_review
                or priority_score is None
            )
            all_reasons = tuple(
                dict.fromkeys([*analysis.reasons, *fusion.assessment.reasons, *prio_reasons])
            )
            return {
                "schema_version": 1,
                "disaster_id": snap.disaster_id,
                "event_id": snap.event_id,
                "incident_id": snap.incident_id,
                "input_version": snap.input_version,
                "incident_version": snap.incident_version,
                "evidence_revision": snap.evidence_revision,
                "snapshot_fingerprint": snap.fingerprint,
                "computed_at": as_of,
                "nlp_version": sos_mod.RULE_VERSION,
                "evidence_version": ev_mod.FUSION_VERSION,
                "priority_version": priority_version,
                "needs": analysis.needs,
                "categories": details.categories,
                "urgency_score": urgency,
                "confidence_score": confidence,
                "priority_score": priority_score,
                "score_min": score_min,
                "score_max": score_max,
                "people_estimate": people_est,
                "emergency_review": emergency_review,
                "requires_review": requires_review,
                "unknown_fields": details.unknown_fields,
                "contradictions": details.contradictions,
                "review_reasons": all_review,
                "missing_inputs": missing_inputs,
                "reasons": all_reasons,
                "proposed_group_id": proposed_group,
                "grouping_candidates": tuple(candidates),
                "limitations": details.limitations,
                "location_status": getattr(details, "location_status", "unknown"),
                "device_location_present": bool(getattr(details, "device_location_present", False)),
                "reported_incident_location_present": bool(
                    getattr(details, "reported_incident_location_present", False)
                ),
                "verified_location": bool(getattr(details, "verified_location", False)),
            }

        raw = self.runner.run(execute_pipeline, timeout_seconds=timeout)
        return ValidatedIntelligenceResult.model_validate(raw)

    def __call__(self, item: AnalysisInput) -> Assessment:
        return self.analyze_snapshot(item).to_assessment()


def analyze(item: AnalysisInput) -> Assessment:
    """Default worker --adapter backend.engine_adapter:analyze entrypoint."""
    return ArpitIntelligenceAdapter(Settings())(item)


@dataclass(frozen=True)
class ZoneTelemetryInput:
    zone_id: UUID
    zone_version: int
    evidence_revision: int
    population_estimate: int | None
    hazard_severity: float | None
    connectivity_estimate: float | None
    connectivity_status: Literal["unknown", "confirmed_loss", "degraded", "connected"]
    report_count: int
    observed_at: datetime | None
    evidence_coverage: float | None

    @property
    def snapshot_dict(self) -> dict[str, Any]:
        return {
            "zone_id": str(self.zone_id),
            "zone_version": self.zone_version,
            "evidence_revision": self.evidence_revision,
            "population_estimate": self.population_estimate,
            "hazard_severity": self.hazard_severity,
            "connectivity_estimate": (
                None if self.connectivity_status == "unknown" else self.connectivity_estimate
            ),
            "connectivity_status": self.connectivity_status,
            "report_count": self.report_count,
            "observed_at": (
                self.observed_at.astimezone(UTC).isoformat(timespec="microseconds")
                if self.observed_at
                else None
            ),
            "evidence_coverage": self.evidence_coverage,
        }


def assess_zones_adapter(
    zones_input: tuple[ZoneTelemetryInput, ...],
    *,
    as_of: datetime,
    settings: Settings | None = None,
    runner: BoundedEngineRunner | None = None,
    loader: Any = _load,
    reference: tuple[int, int, str] | None = None,
) -> tuple[ValidatedZoneOutput, ...]:
    """Run Arpit's silent-zone assessment without coercing missing connectivity to loss/safety."""
    cfg = settings or Settings()
    exec_runner = runner or BoundedEngineRunner(cfg.engine_concurrency)
    sz_mod = loader("decision_engine.silent_zones")
    cutoff = as_of.astimezone(UTC)

    ref_obj = (
        sz_mod.ReportingReference(
            population=reference[0], reports=reference[1], source_ref=reference[2]
        )
        if reference
        else None
    )
    observations = []
    by_zone = {}
    for z in zones_input:
        by_zone[z.zone_id] = z
        if z.connectivity_status == "unknown":
            conn = None
        elif z.connectivity_status == "confirmed_loss":
            conn = 0.0 if z.connectivity_estimate is None else min(z.connectivity_estimate, 0.20)
        else:
            conn = z.connectivity_estimate
        observations.append(
            sz_mod.ZoneObservation(
                village_id=z.zone_id,
                population_estimate=z.population_estimate,
                hazard_severity=z.hazard_severity,
                connectivity_estimate=conn,
                report_count=z.report_count,
                observed_at=z.observed_at.astimezone(UTC) if z.observed_at else None,
                reference=ref_obj,
            )
        )

    def execute():
        return sz_mod.review_zones(tuple(observations), as_of=cutoff)

    reviews = exec_runner.run(execute, timeout_seconds=cfg.engine_timeout_seconds)
    if len(reviews) != len(zones_input):
        raise PermanentFailure("Zone review count mismatch")
    results = []
    for rev in reviews:
        zid = rev.observation.village_id
        src = by_zone.get(zid)
        if src is None:
            raise PermanentFailure("Unexpected zone_id from silent-zone engine")
        fp = hashlib.sha256(canonical_json(src.snapshot_dict)).hexdigest()
        reasons = list(rev.reasons)
        if src.connectivity_status == "unknown":
            reasons.append("Connectivity data unavailable (distinct from confirmed loss)")
        if src.evidence_coverage is not None:
            reasons.append(f"Evidence coverage {src.evidence_coverage:.2f}")
        results.append(
            ValidatedZoneOutput.model_validate(
                {
                    "schema_version": 1,
                    "zone_id": zid,
                    "zone_version": src.zone_version,
                    "evidence_revision": src.evidence_revision,
                    "algorithm_version": rev.version,
                    "snapshot_fingerprint": fp,
                    "observed_at": cutoff,
                    "classification": rev.classification,
                    "estimated_risk": rev.investigation_priority,
                    "confidence": src.evidence_coverage,
                    "freshness": rev.freshness,
                    "outreach_candidate": rev.outreach_candidate,
                    "suspected_unmet_demand": bool(
                        rev.outreach_candidate or rev.investigation_priority in ("urgent", "high")
                    ),
                    "reports_per_1000": rev.reports_per_1000,
                    "expected_reports": rev.expected_reports,
                    "anomaly_score": rev.anomaly_score,
                    "missing_information": rev.missing_information,
                    "reason_codes": tuple(dict.fromkeys(reasons)),
                    "recommended_action": rev.verification_task,
                }
            )
        )
    return tuple(results)


class ValidatedAllocationRecommendation(Model):
    incident_id: UUID
    resource_id: UUID
    unit: Literal["piece", "mL", "g"]
    quantity: StrictInt = Field(gt=0)
    reasons: tuple[str, ...] = Field(min_length=1)


def recommend_allocations_adapter(
    demands_rows: tuple[dict[str, Any], ...],
    stock_rows: tuple[dict[str, Any], ...],
    *,
    silent_zones: tuple[dict[str, Any], ...] = (),
    reachable_incidents: frozenset[UUID] | None = None,
    capacity: int | None = None,
    unit_loads: tuple[tuple[str, int], ...] = (),
    settings: Settings | None = None,
    runner: BoundedEngineRunner | None = None,
    loader: Any = _load,
) -> tuple[tuple[ValidatedAllocationRecommendation, ...], tuple[dict[str, Any], ...]]:
    """Run Arpit's allocation planner with strict unit matching, expiry, and silent-zone context."""
    cfg = settings or Settings()
    exec_runner = runner or BoundedEngineRunner(cfg.engine_concurrency)
    alloc_mod = loader("decision_engine.allocation")
    if_mod = loader("decision_engine.interfaces")

    zone_by_id = {str(z["zone_id"]): z for z in silent_zones}
    sku_meta: dict[str, tuple[UUID, str]] = {}
    stock_objs = []
    avail_map: dict[str, int] = {}
    for row in stock_rows:
        sku = f"{row['resource_id']}:{row['unit']}"
        sku_meta[sku] = (UUID(str(row["resource_id"])), row["unit"])
        # Only non-expired suitable allocatable quantity enters Arpit's stock balance.
        eff_avail = (
            row["allocatable"] if "allocatable" in row else max(0, row["on_hand"] - row["reserved"])
        )
        st = alloc_mod.available_stock(sku, row["reserved"] + eff_avail, row["reserved"])
        stock_objs.append(st)
        avail_map[sku] = st.available

    demand_objs = []
    req_meta = []
    covered_zones: set[str] = set()
    zone_notes: dict[UUID, list[str]] = {}
    for row in demands_rows:
        sku = f"{row['resource_id']}:{row['unit']}"
        sku_meta.setdefault(sku, (UUID(str(row["resource_id"])), row["unit"]))
        inc_id = UUID(str(row["incident_id"]))
        reasons = list(row["reasons"])
        z_id = str(row["zone_id"]) if row.get("zone_id") else None
        z_info = zone_by_id.get(z_id) if z_id else None
        emerg = bool(row["emergency_review"])
        if z_info:
            covered_zones.add(z_id)
            if z_info.get("outreach_candidate") or z_info.get("suspected_unmet_demand"):
                emerg = True
                note = (
                    f"Silent-zone assessment {z_info.get('assessment_id', '')}: "
                    f"classification={z_info['classification']}, "
                    f"risk={z_info['estimated_risk']}, "
                    f"outreach={z_info['outreach_candidate']}"
                )
                reasons.append(note)
                zone_notes.setdefault(inc_id, []).append(note)
        gross = if_mod.Demand(
            village_id=inc_id,
            sku=sku,
            quantity=row["gross_quantity"],
            priority=if_mod.Priority(row["priority_score"], tuple(reasons)),
        )
        net = alloc_mod.outstanding_demand(
            gross, reserved=row["reserved_quantity"], fulfilled=row["fulfilled_quantity"]
        )
        if net.quantity > 0:
            demand_objs.append(net)
            req_meta.append(
                alloc_mod.RequestInfo(
                    village_id=inc_id,
                    sku=sku,
                    waiting_minutes=row["waiting_minutes"],
                    emergency_review=emerg,
                )
            )

    silent_escalations = [
        {
            "zone_id": z["zone_id"],
            "incident_id": None,
            "critical": bool(
                z.get("outreach_candidate") or z.get("estimated_risk") in ("urgent", "high")
            ),
            "reachable": None,
            "classification": z["classification"],
            "estimated_risk": z["estimated_risk"],
            "recommended_action": z["recommended_action"],
            "reasons": list(z.get("reason_codes", ()))
            + ["Underserved silent zone requires outreach / contingency verification"],
        }
        for zid, z in zone_by_id.items()
        if zid not in covered_zones
        and (z.get("outreach_candidate") or z.get("suspected_unmet_demand"))
    ]

    if not demand_objs:
        return (), tuple(silent_escalations)

    constraints = alloc_mod.Constraints(
        requests=tuple(req_meta),
        reachable=reachable_incidents,
        capacity=capacity,
        unit_loads=unit_loads,
    )

    def execute():
        return alloc_mod.plan_allocations(
            tuple(demand_objs), tuple(stock_objs), method="priority", constraints=constraints
        )

    plan = exec_runner.run(execute, timeout_seconds=cfg.engine_timeout_seconds)
    used_per_sku: dict[str, int] = {}
    recs = []
    for a in plan.recommendations:
        res_id, unit = sku_meta[a.sku]
        used_per_sku[a.sku] = used_per_sku.get(a.sku, 0) + a.quantity
        if a.quantity <= 0 or used_per_sku[a.sku] > avail_map.get(a.sku, 0):
            raise PermanentFailure("Allocation output violated stock conservation")
        recs.append(
            ValidatedAllocationRecommendation(
                incident_id=a.village_id,
                resource_id=res_id,
                unit=unit,
                quantity=a.quantity,
                reasons=tuple(a.reasons) + tuple(zone_notes.get(a.village_id, ())),
            )
        )
    escalations = tuple(
        [
            {
                "incident_id": str(o.demand.village_id),
                "sku": o.demand.sku,
                "unmet": o.unmet,
                "critical": o.critical,
                "reachable": o.reachable,
                "reasons": list(o.reasons),
            }
            for o in plan.escalations
        ]
        + [
            {
                "incident_id": str(o.demand.village_id),
                "sku": o.demand.sku,
                "unmet": o.unmet,
                "critical": o.critical,
                "reachable": False,
                "reasons": list(o.reasons),
            }
            for o in plan.unreachable
            if o not in plan.escalations
        ]
        + silent_escalations
    )
    return tuple(recs), escalations
