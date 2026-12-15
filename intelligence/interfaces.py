"""Storage-independent intelligence ports. Scores use the inclusive 0–1 interval."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

Need = Literal["rescue", "medical", "water", "food", "shelter", "unknown"]
LocationSource = Literal["gps", "manual", "network", "unknown"]
LocationStatus = Literal[
    "unknown",
    "text_reported",
    "device_gps_only",
    "structured_landmark",
    "reported_and_device_location",
]


@dataclass(frozen=True)
class StructuredLocation:
    """External location metadata accompanying an SOS.

    Device coordinates never prove the emergency occurred at that exact position,
    and structured citizen metadata never replaces independent verification.
    """

    has_coordinates: bool = False
    accuracy_m: float | None = None
    source: LocationSource = "unknown"
    landmark: str | None = None
    captured_at: datetime | None = None
    verified: bool = False
    coordinates: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if self.accuracy_m is not None and (
            not math.isfinite(self.accuracy_m) or self.accuracy_m < 0
        ):
            raise ValueError("Invalid location accuracy")
        if self.coordinates is not None:
            lat, lon = self.coordinates
            if not (
                math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
            ):
                raise ValueError("Invalid latitude or longitude")
        if self.landmark is not None:
            cleaned = self.landmark.strip()
            object.__setattr__(self, "landmark", cleaned or None)

    @property
    def coordinates_present(self) -> bool:
        return bool(self.has_coordinates or self.coordinates is not None)


@dataclass(frozen=True)
class SosInput:
    text: str
    locale: str
    structured_location: StructuredLocation | None = None


@dataclass(frozen=True)
class SosAnalysis:
    needs: tuple[Need, ...]
    urgency_signal: float
    people_estimate: int | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class EvidenceSignal:
    """One observation for a single claim. Repeated source keys are correlated."""

    id: UUID
    source: Literal["citizen", "field_team", "hazard_feed"]
    observed_at: datetime
    independent_source_key: str
    supports_claim: bool


@dataclass(frozen=True)
class EvidenceAssessment:
    confidence: float
    reasons: tuple[str, ...]


class SosAnalyzer(Protocol):
    def analyze_sos(self, report: SosInput) -> SosAnalysis: ...


class EvidenceAssessor(Protocol):
    def assess_evidence(
        self, signals: tuple[EvidenceSignal, ...], *, as_of: datetime
    ) -> EvidenceAssessment: ...


class Intelligence(SosAnalyzer, EvidenceAssessor, Protocol):
    """Combined port for callers that provide both capabilities."""
