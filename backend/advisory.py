"""Proposed v1 validation boundary for teammate results. No operational writes."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from backend.integrations import AnalysisInput
from backend.schemas import V1, Assessment, ClientTime, Confidence, Location, Model, Priority

Version = Annotated[StrictInt, Field(ge=1)]
Code = Annotated[str, Field(min_length=1, max_length=64)]


class Finding(V1):
    category: Code
    summary: str = Field(min_length=1, max_length=1024)


class Evidence(V1):
    confidence: Confidence | None
    evidence_codes: tuple[Code, ...]


class Urgency(V1):
    priority: Priority | None
    reason_codes: tuple[Code, ...]


@dataclass(frozen=True)
class IntelligenceAdapter:
    """Compose supplied callables for a single report without inferring missing scores."""

    analyze_sos: Callable[[AnalysisInput], object]
    assess_evidence: Callable[[AnalysisInput, Finding], object]
    calculate_priority: Callable[[AnalysisInput, Finding, Evidence], object]

    def __call__(self, item: AnalysisInput) -> Assessment:
        finding = Finding.model_validate(self.analyze_sos(item))
        evidence = Evidence.model_validate(self.assess_evidence(item, finding))
        urgency = Urgency.model_validate(self.calculate_priority(item, finding, evidence))
        return Assessment(
            **finding.model_dump(), confidence=evidence.confidence, priority=urgency.priority
        )


class ZoneObservation(V1):
    disaster_id: UUID
    zone_id: UUID
    observed_at: ClientTime
    report_count: StrictInt = Field(ge=0)
    state: Literal["unknown", "silent", "reporting"]
    confidence: Confidence | None


class StockSnapshot(V1):
    disaster_id: UUID
    warehouse_id: UUID
    resource_id: UUID
    unit: Literal["piece", "mL", "g"]
    on_hand: StrictInt = Field(ge=0)
    reserved: StrictInt = Field(ge=0)
    available: StrictInt = Field(ge=0)
    version: Version
    updated_at: ClientTime

    @model_validator(mode="after")
    def check_balance(self):
        if self.available != self.on_hand - self.reserved:
            raise ValueError("Inconsistent stock")
        return self


class ProposedItem(Model):
    incident_id: UUID
    incident_version: Version
    warehouse_id: UUID
    resource_id: UUID
    stock_version: Version
    quantity: StrictInt = Field(gt=0)
    unit: Literal["piece", "mL", "g"]


class Recommendation(V1):
    disaster_id: UUID
    plan_id: UUID
    version: Version
    state: Literal["proposed"]
    expires_at: ClientTime
    items: tuple[ProposedItem, ...] = Field(min_length=1, max_length=500)


class RouteResult(V1):
    disaster_id: UUID
    route_id: UUID
    assignment_id: UUID
    version: Version
    graph_version: Version
    hazard_version: Version
    status: Literal["unknown", "blocked", "feasible", "stale"]
    path: tuple[Location, ...]
    distance_m: float | None = Field(strict=True, ge=0)
    duration_s: float | None = Field(strict=True, ge=0)

    @model_validator(mode="after")
    def usable_path(self):
        if self.status == "feasible":
            if len(self.path) < 2 or any(point.latitude is None for point in self.path):
                raise ValueError("Missing route geometry")
        elif self.path:
            raise ValueError("Unusable route cannot supply directions")
        return self
