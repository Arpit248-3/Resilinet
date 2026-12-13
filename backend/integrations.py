"""Dependency ports only. Algorithms and decision rules belong to Arpit."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from backend.schemas import SOS, Assessment


@dataclass(frozen=True)
class AnalysisInput:
    disaster_id: UUID
    input_version: int
    event: SOS


class Analyzer(Protocol):
    def __call__(self, item: AnalysisInput) -> Assessment: ...


class PermanentFailure(Exception):
    """An adapter has explicitly classified an input as unprocessable."""


def component(probe: Callable[[], bool] | None) -> str:
    # Read a local readiness flag. Never execute the engine on a health request.
    try:
        return "ready" if probe and probe() is True else "degraded"
    except Exception:
        return "degraded"


@dataclass(frozen=True)
class Probes:
    intelligence: Callable[[], bool] | None = None
    routing: Callable[[], bool] | None = None
    signing: Callable[[], bool] | None = None
