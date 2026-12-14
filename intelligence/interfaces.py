"""Storage-independent intelligence ports. Scores use the inclusive 0–1 interval."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

Need = Literal["rescue", "medical", "water", "food", "shelter", "unknown"]


@dataclass(frozen=True)
class SosInput:
    text: str
    locale: str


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
