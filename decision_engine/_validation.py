"""Validation at the local decision boundary. None is distinct from an observed zero."""

from datetime import datetime, timedelta
from fractions import Fraction
from uuid import UUID

from .interfaces import VillageSnapshot


def identifier(value: UUID) -> None:
    if not isinstance(value, UUID):
        raise ValueError("Expected a village UUID")


def count(name: str, value: int | None, *, positive: bool = False) -> None:
    if value is not None and (type(value) is not int or not int(positive) <= value <= 2**63 - 1):
        raise ValueError(f"Invalid integer for {name}")


def ratio(name: str, value: float | None) -> Fraction | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be a finite ratio in [0, 1]")
    return Fraction(str(value))


def utc(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError("Use timezone-aware UTC timestamps")


def validate_village(village: VillageSnapshot) -> None:
    identifier(village.id)
    count("population_estimate", village.population_estimate, positive=True)
    count("report_count", village.report_count)
    ratio("connectivity_estimate", village.connectivity_estimate)
    ratio("hazard_severity", village.hazard_severity)
