"""Phase 2 advisory functions and the two implemented decision ports."""

from dataclasses import dataclass
from datetime import datetime

from .interfaces import Priority, PriorityInput, SilentZone, VillageSnapshot
from .priority import (
    PRIORITY_VERSION,
    IncompletePriority,
    PriorityCase,
    PriorityContext,
    PriorityReview,
    assess_priority,
)
from .silent_zones import (
    ZONE_VERSION,
    ReportingReference,
    ZoneObservation,
    ZoneReview,
    assess_zone,
    detect_silent_zones,
    review_zones,
)


@dataclass(frozen=True)
class Phase2Engine:
    """Bind supplemental data for one scoped priority call, never shared mutable state."""

    context: PriorityContext | None = None

    def calculate_priority(self, assessment: PriorityInput) -> Priority:
        case = PriorityCase.from_contract(assessment, self.context)
        return assess_priority(case).to_contract()

    def detect_silent_zones(
        self, villages: tuple[VillageSnapshot, ...], *, as_of: datetime
    ) -> tuple[SilentZone, ...]:
        return detect_silent_zones(villages, as_of=as_of)


__all__ = [
    "PRIORITY_VERSION", "ZONE_VERSION", "IncompletePriority", "Phase2Engine",
    "PriorityCase", "PriorityContext", "PriorityReview", "ReportingReference",
    "ZoneObservation", "ZoneReview", "assess_priority", "assess_zone", "detect_silent_zones",
    "review_zones",
]
