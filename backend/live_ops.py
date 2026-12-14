"""Read-only runtime endpoints delegating cleanly to Arpit's intelligence and simulation modules."""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool, StrictFloat, StrictInt, field_validator
from sqlalchemy import Engine

from backend.config import Settings
from backend.engine_adapter import BoundedEngineRunner, build_structured_location
from backend.errors import Problem
from backend.schemas import V1, Location, Model
from backend.security import Identity, authorize, reading
from backend.throttle import Limiter


def _check_finite(val: float | None, name: str) -> float | None:
    if val is not None and not math.isfinite(float(val)):
        raise ValueError(f"{name} must be finite")
    return float(val) if val is not None else None


class LiveAnalyzeRequest(V1):
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    locale: str = Field(default="en-IN", min_length=2, max_length=32)
    location: Location | None = None


class LiveFindingView(BaseModel):
    field: str
    status: str
    snippet: str
    start: int
    end: int
    reason: str
    count: int | None = None
    unit: str | None = None


class LiveAnalyzeResponse(V1):
    disaster_id: UUID
    advisory_only: Literal[True] = True
    persisted: Literal[False] = False
    engine_version: str
    classifier_version: str
    urgency_signal: float
    people_estimate: int | None
    needs: list[str]
    categories: list[str]
    findings: list[LiveFindingView]
    unknown_fields: list[str]
    contradictions: list[str]
    review_reasons: list[str]
    requires_review: bool
    classifier_labels: list[str]
    classifier_coverage: float | None
    classifier_abstention: str | None
    reasons: list[str]
    limitations: str
    location_status: str = "unknown"
    device_location_present: bool = False
    reported_incident_location_present: bool = False
    verified_location: bool = False


class VillageLevelOverride(Model):
    village_id: UUID
    level: StrictFloat | StrictInt = Field(ge=0.0, le=1.0)

    @field_validator("level")
    @classmethod
    def check_level(cls, val: float) -> float:
        out = _check_finite(val, "level")
        assert out is not None
        return out


class StockOverride(Model):
    sku: str = Field(min_length=1, max_length=64)
    quantity: StrictInt = Field(ge=0, le=10_000_000)


class SosInjectionRequest(Model):
    village_id: UUID
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    locale: str = Field(default="en-IN", min_length=2, max_length=32)
    sku: str | None = Field(default=None, min_length=1, max_length=64)
    quantity: StrictInt | None = Field(default=None, ge=1, le=10_000_000)


class RoadStateOverride(Model):
    road_id: UUID
    blocked: StrictBool


class ExtraDemandRequest(Model):
    village_id: UUID
    sku: str = Field(min_length=1, max_length=64)
    quantity: StrictInt = Field(ge=1, le=10_000_000)


class EvidenceSignalInput(Model):
    village_id: UUID
    signal: dict[str, Any]


class PriorityProfileOverride(Model):
    village_id: UUID
    urgency_signal: StrictFloat | StrictInt | None = Field(default=None, ge=0.0, le=1.0)
    people_at_risk: StrictInt | None = Field(default=None, ge=0, le=10_000_000)
    vulnerable_people: StrictInt | None = Field(default=None, ge=0, le=10_000_000)
    waiting_minutes: StrictInt | None = Field(default=None, ge=0, le=1_000_000)

    @field_validator("urgency_signal")
    @classmethod
    def check_urgency(cls, val: float | None) -> float | None:
        return _check_finite(val, "urgency_signal")


class LiveSimulationRequest(V1):
    seed: StrictInt = Field(default=1729, ge=0, le=2147483647)
    capacity: StrictInt = Field(default=100, ge=1, le=100_000)
    max_hazard: StrictFloat | StrictInt | None = Field(default=None, ge=0.0, le=1.0)
    hazard_overrides: list[VillageLevelOverride] = Field(default_factory=list, max_length=100)
    connectivity_overrides: list[VillageLevelOverride] = Field(default_factory=list, max_length=100)
    inventory_available: list[StockOverride] = Field(default_factory=list, max_length=100)
    sos_injections: list[SosInjectionRequest] = Field(default_factory=list, max_length=50)
    conflicting_villages: list[UUID] = Field(default_factory=list, max_length=100)
    road_states: list[RoadStateOverride] = Field(default_factory=list, max_length=200)
    extra_demands: list[ExtraDemandRequest] = Field(default_factory=list, max_length=100)
    evidence_signals: list[EvidenceSignalInput] = Field(default_factory=list, max_length=200)
    priority_overrides: list[PriorityProfileOverride] = Field(default_factory=list, max_length=100)
    unit_loads: list[StockOverride] | None = Field(default=None, max_length=100)

    @field_validator("max_hazard")
    @classmethod
    def check_max_hazard(cls, val: float | None) -> float | None:
        return _check_finite(val, "max_hazard")


class LiveSimulationResponse(V1):
    disaster_id: UUID
    simulation_only: Literal[True] = True
    persisted: Literal[False] = False
    as_of: str
    input_sha256: str
    elapsed_ms: float
    provenance: dict[str, Any]
    warnings: list[str]
    snapshot: dict[str, Any]
    demands: list[dict[str, Any]]
    priority_reviews: dict[str, Any]
    zone_reviews: dict[str, Any]
    evidence_reviews: dict[str, Any]
    sos_reviews: dict[str, Any]
    route_reviews: dict[str, Any]
    allocation_fcfs: dict[str, Any]
    allocation_priority: dict[str, Any]
    briefing: dict[str, Any]


def _serialize_review(review, text: str, locale: str) -> dict[str, Any]:
    return {
        "text": text,
        "locale": locale,
        "sos": asdict(review.extraction),
        "classifier": {
            "labels": list(review.prediction.labels),
            "margins": [{"label": k, "score": v} for k, v in review.prediction.margins],
            "coverage": review.prediction.coverage,
            "abstention": review.prediction.abstention,
            "method": review.prediction.method,
            "limitations": review.prediction.limitations,
            "review_reasons": list(review.review_reasons),
        },
        "requires_review": review.requires_review,
        "review_reasons": list(review.review_reasons),
    }


def analyze_live_sos(
    engine: Engine,
    settings: Settings,
    runner: BoundedEngineRunner,
    limiter: Limiter,
    scope: str,
    identity: Identity,
    item: LiveAnalyzeRequest,
) -> LiveAnalyzeResponse:
    """Inspect arbitrary SOS text read-only via Arpit's real intelligence module."""
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        limiter.check("intel_live", actor.user, settings.account_limit)

    try:
        from intelligence import interfaces as intel_if
        from intelligence import review_sos
    except Exception as exc:
        raise Problem(503, "engine_unavailable") from exc

    structured_loc, loc_reasons = build_structured_location(intel_if, item.location)
    try:
        review = runner.run(
            lambda: review_sos(
                intel_if.SosInput(
                    text=item.text, locale=item.locale, structured_location=structured_loc
                )
            ),
            timeout_seconds=settings.engine_timeout_seconds,
        )
    except ValueError as exc:
        raise Problem(422, "invalid_request") from exc
    except Exception as exc:
        raise Problem(503, "engine_unavailable") from exc

    ext = review.extraction
    pred = review.prediction
    merged_review_reasons = list(dict.fromkeys([*loc_reasons, *review.review_reasons]))
    return LiveAnalyzeResponse(
        schema_version=1,
        disaster_id=UUID(scope),
        engine_version=ext.method,
        classifier_version=pred.method,
        urgency_signal=float(ext.analysis.urgency_signal),
        people_estimate=ext.analysis.people_estimate,
        needs=list(ext.analysis.needs),
        categories=list(ext.categories),
        findings=[
            LiveFindingView(
                field=f.field,
                status=f.status,
                snippet=f.snippet,
                start=f.start,
                end=f.end,
                reason=f.reason,
                count=f.quantity.count,
                unit=f.quantity.unit,
            )
            for f in ext.findings
        ],
        unknown_fields=list(ext.unknown_fields),
        contradictions=list(ext.contradictions),
        review_reasons=merged_review_reasons,
        requires_review=bool(review.requires_review or merged_review_reasons),
        classifier_labels=list(pred.labels),
        classifier_coverage=pred.coverage,
        classifier_abstention=pred.abstention,
        reasons=list(ext.analysis.reasons),
        limitations=ext.limitations,
        location_status=getattr(ext, "location_status", "unknown"),
        device_location_present=bool(getattr(ext, "device_location_present", False)),
        reported_incident_location_present=bool(
            getattr(ext, "reported_incident_location_present", False)
        ),
        verified_location=bool(getattr(ext, "verified_location", False)),
    )


def run_live_simulation_api(
    engine: Engine,
    settings: Settings,
    runner: BoundedEngineRunner,
    limiter: Limiter,
    scope: str,
    identity: Identity,
    item: LiveSimulationRequest,
) -> LiveSimulationResponse:
    """Run Arpit's live scenario simulation sandbox without mutating database state."""
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        limiter.check("sim_live", actor.user, settings.account_limit)

    try:
        from datetime import datetime

        from decision_engine.orchestrator import (
            CustomPriorityProfile,
            LiveScenarioSpec,
            SosInjection,
            run_live_simulation,
        )
        from intelligence import fuse_evidence, review_sos
        from intelligence.interfaces import EvidenceSignal, SosInput
    except Exception as exc:
        raise Problem(503, "engine_unavailable") from exc

    kwargs: dict[str, Any] = {
        "seed": item.seed,
        "capacity": item.capacity,
        "max_hazard": float(item.max_hazard) if item.max_hazard is not None else None,
        "hazard_overrides": tuple((h.village_id, float(h.level)) for h in item.hazard_overrides),
        "connectivity_overrides": tuple(
            (c.village_id, float(c.level)) for c in item.connectivity_overrides
        ),
        "inventory_available": tuple((s.sku, s.quantity) for s in item.inventory_available),
        "sos_injections": tuple(
            SosInjection(
                village_id=inj.village_id,
                text=inj.text,
                locale=inj.locale,
                sku=inj.sku,
                quantity=inj.quantity,
            )
            for inj in item.sos_injections
        ),
        "conflicting_villages": tuple(item.conflicting_villages),
        "road_states": tuple((r.road_id, r.blocked) for r in item.road_states),
        "extra_demands": tuple((d.village_id, d.sku, d.quantity) for d in item.extra_demands),
        "evidence_signals": tuple((e.village_id, e.signal) for e in item.evidence_signals),
        "priority_overrides": tuple(
            (
                p.village_id,
                CustomPriorityProfile(
                    urgency_signal=p.urgency_signal,
                    people_at_risk=p.people_at_risk,
                    vulnerable_people=p.vulnerable_people,
                    waiting_minutes=p.waiting_minutes,
                ),
            )
            for p in item.priority_overrides
        ),
    }
    if item.unit_loads is not None:
        kwargs["unit_loads"] = tuple((u.sku, u.quantity) for u in item.unit_loads)

    spec = LiveScenarioSpec(**kwargs)

    def sos_cb(text: str, locale: str) -> dict[str, Any]:
        return _serialize_review(review_sos(SosInput(text=text, locale=locale)), text, locale)

    def ev_cb(raw_signals: tuple[dict[str, Any], ...], as_of_dt: datetime) -> dict[str, Any]:
        sigs = tuple(
            EvidenceSignal(
                id=UUID(str(raw["id"])),
                source=raw["source"],
                observed_at=datetime.fromisoformat(str(raw["observed_at"]).replace("Z", "+00:00")),
                independent_source_key=str(raw["independent_source_key"]),
                supports_claim=bool(raw["supports_claim"]),
            )
            for raw in raw_signals
        )
        fusion = fuse_evidence(sigs, as_of=as_of_dt)
        return {**asdict(fusion), "contradictory": fusion.contradictory}

    try:
        result = runner.run(
            lambda: run_live_simulation(spec, sos_analyzer=sos_cb, evidence_assessor=ev_cb),
            timeout_seconds=settings.engine_timeout_seconds,
        )
    except ValueError as exc:
        raise Problem(422, "invalid_request") from exc
    except Exception as exc:
        raise Problem(503, "engine_unavailable") from exc

    return LiveSimulationResponse(
        schema_version=1,
        disaster_id=UUID(scope),
        as_of=result.as_of,
        input_sha256=result.input_sha256,
        elapsed_ms=result.elapsed_ms,
        provenance=result.provenance,
        warnings=list(result.warnings),
        snapshot=result.snapshot,
        demands=list(result.demands),
        priority_reviews=result.priority_reviews,
        zone_reviews=result.zone_reviews,
        evidence_reviews=result.evidence_reviews,
        sos_reviews=result.sos_reviews,
        route_reviews=result.route_reviews,
        allocation_fcfs=result.allocation_fcfs,
        allocation_priority=result.allocation_priority,
        briefing=asdict(result.briefing),
    )
