"""Dependency ports only. Algorithms and decision rules belong to Arpit."""

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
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


class EngineUnavailableError(Exception):
    """An intelligence or decision module is absent or disabled."""


class EngineTimeoutError(Exception):
    """An intelligence or decision call exceeded its configured time limit."""


class EngineBusyError(Exception):
    """Bounded execution capacity is occupied by active or hung engine threads."""


def component(probe: Callable[[], bool] | None) -> str:
    # Read a local readiness flag. Never execute the engine on a health request.
    try:
        return "ready" if probe and probe() is True else "degraded"
    except Exception:
        return "degraded"


def _can_import(module: str, attr: str) -> bool:
    try:
        return hasattr(import_module(module), attr)
    except Exception:
        return False


def arpit_probes() -> "Probes":
    """Readiness probes checking Arpit's actual installed intelligence/decision and signing modules."""
    return Probes(
        intelligence=lambda: (
            _can_import("intelligence", "LocalIntelligence")
            and _can_import("decision_engine", "Phase2Engine")
        ),
        routing=lambda: _can_import("decision_engine.routing", "plan_route"),
        signing=lambda: (
            _can_import("cryptography.hazmat.primitives.asymmetric.ed25519", "Ed25519PrivateKey")
            and _can_import("rfc8785", "dumps")
        ),
        decision_engine=lambda: (
            _can_import("decision_engine", "Phase2Engine")
            and _can_import("decision_engine.allocation", "plan_allocations")
        ),
        check_registered_keys=True,
        simulation=lambda: _can_import("decision_engine.orchestrator", "run_live_simulation"),
    )


@dataclass(frozen=True)
class Probes:
    intelligence: Callable[[], bool] | None = None
    routing: Callable[[], bool] | None = None
    signing: Callable[[], bool] | None = None
    decision_engine: Callable[[], bool] | None = None
    simulation: Callable[[], bool] | None = None
    check_registered_keys: bool = False
