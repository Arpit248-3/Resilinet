"""Pure decision-support ports. Ratios use 0–1; distances use metres."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class VillageSnapshot:
    """Incident snapshot at the caller's cutoff, including zero-report villages."""

    id: UUID
    population_estimate: int
    hazard_severity: float
    connectivity_estimate: float
    report_count: int


@dataclass(frozen=True)
class PriorityInput:
    """Unknown headcount is None. Confidence is separate from need priority."""

    village: VillageSnapshot
    urgency_signal: float
    people_at_risk: int | None
    waiting_minutes: int


@dataclass(frozen=True)
class Priority:
    score: float
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class SilentZone:
    village_id: UUID
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Demand:
    village_id: UUID
    sku: str
    quantity: int
    priority: Priority


@dataclass(frozen=True)
class Stock:
    """Unreserved units for one SKU at the depot being evaluated."""

    sku: str
    available: int


@dataclass(frozen=True)
class Allocation:
    village_id: UUID
    sku: str
    quantity: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Road:
    """Directed edge. Exclude blocked edges when building a path."""

    id: UUID
    source_node_id: UUID
    destination_node_id: UUID
    distance_m: int
    hazard_severity: float
    blocked: bool


@dataclass(frozen=True)
class RouteRequest:
    from_node_id: UUID
    to_node_id: UUID
    node_ids: tuple[UUID, ...]
    roads: tuple[Road, ...]
    as_of: datetime


@dataclass(frozen=True)
class Route:
    """Ordered edge IDs and total metres, or () and None when unreachable."""

    status: Literal["found", "unreachable"]
    road_ids: tuple[UUID, ...]
    distance_m: int | None
    reasons: tuple[str, ...]


class PriorityScorer(Protocol):
    def calculate_priority(self, assessment: PriorityInput) -> Priority: ...


class SilentZoneDetector(Protocol):
    def detect_silent_zones(
        self, villages: tuple[VillageSnapshot, ...], *, as_of: datetime
    ) -> tuple[SilentZone, ...]: ...


class AllocationPlanner(Protocol):
    def recommend_allocations(
        self, demands: tuple[Demand, ...], stock: tuple[Stock, ...]
    ) -> tuple[Allocation, ...]: ...


class RoutePlanner(Protocol):
    def calculate_route(self, request: RouteRequest) -> Route: ...


class DecisionEngine(
    PriorityScorer, SilentZoneDetector, AllocationPlanner, RoutePlanner, Protocol
):
    """Combined port for callers that provide all four capabilities."""
