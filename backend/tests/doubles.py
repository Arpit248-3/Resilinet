"""Deterministic, test-only responses. Never wire these into the running API."""

from dataclasses import dataclass
from datetime import datetime

from decision_engine.interfaces import (
    Allocation,
    DecisionEngine,
    Demand,
    Priority,
    PriorityInput,
    Route,
    RouteRequest,
    SilentZone,
    Stock,
    VillageSnapshot,
)
from intelligence.interfaces import (
    EvidenceAssessment,
    EvidenceSignal,
    Intelligence,
    SosAnalysis,
    SosInput,
)


@dataclass
class IntelligenceStub(Intelligence):
    analysis: SosAnalysis = SosAnalysis(("rescue",), 0.8, 4, ("Test fixture response",))
    assessment: EvidenceAssessment = EvidenceAssessment(0.5, ("Test fixture response",))

    def analyze_sos(self, report: SosInput) -> SosAnalysis:
        return self.analysis

    def assess_evidence(
        self, signals: tuple[EvidenceSignal, ...], *, as_of: datetime
    ) -> EvidenceAssessment:
        return self.assessment


@dataclass
class DecisionEngineStub(DecisionEngine):
    priority: Priority = Priority(0.75, ("Test fixture response",))
    zones: tuple[SilentZone, ...] = ()
    allocations: tuple[Allocation, ...] = ()
    route: Route = Route("unreachable", (), None, ("Test fixture response",))

    def calculate_priority(self, assessment: PriorityInput) -> Priority:
        return self.priority

    def detect_silent_zones(
        self, villages: tuple[VillageSnapshot, ...], *, as_of: datetime
    ) -> tuple[SilentZone, ...]:
        return self.zones

    def recommend_allocations(
        self, demands: tuple[Demand, ...], stock: tuple[Stock, ...]
    ) -> tuple[Allocation, ...]:
        return self.allocations

    def calculate_route(self, request: RouteRequest) -> Route:
        return self.route
