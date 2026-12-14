"""Phase 1 local intelligence. No model or fixture I/O on import."""

from datetime import datetime

from .classifier import Review, review_sos
from .evidence import FUSION_VERSION, Observation, assess_evidence, compare_reports, fuse_evidence
from .interfaces import EvidenceAssessment, EvidenceSignal, SosAnalysis, SosInput
from .sos import RULE_VERSION, analyze_sos, extract_sos


class LocalIntelligence:
    """Structural implementation of the two existing Intelligence methods."""

    def analyze_sos(self, report: SosInput) -> SosAnalysis:
        return analyze_sos(report)

    def assess_evidence(
        self, signals: tuple[EvidenceSignal, ...], *, as_of: datetime
    ) -> EvidenceAssessment:
        return assess_evidence(signals, as_of=as_of)


__all__ = [
    "FUSION_VERSION", "RULE_VERSION", "LocalIntelligence", "Observation", "Review",
    "analyze_sos", "assess_evidence", "compare_reports", "extract_sos", "fuse_evidence", "review_sos",
]
