"""Advisory monitoring for sparse reporting. No inference of individual outcomes."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Literal
from uuid import UUID

from ._validation import count, identifier, ratio, utc, validate_village
from .interfaces import SilentZone, VillageSnapshot

ZONE_VERSION = "reporting-gap-v1"
HIGH_HAZARD = Fraction(80, 100)
LOW_HAZARD = Fraction(40, 100)
DISCONNECTED = Fraction(20, 100)
CONNECTED = Fraction(60, 100)
STALE_AFTER = timedelta(hours=12)
MIN_REFERENCE_REPORTS = 10
MIN_EXPECTED = 3
SHORTFALL_THRESHOLD = 50


@dataclass(frozen=True, kw_only=True)
class ReportingReference:
    """Comparable independent reference over the same elapsed reporting window."""

    population: int
    reports: int
    source_ref: str


@dataclass(frozen=True, kw_only=True)
class ZoneObservation:
    village_id: UUID
    population_estimate: int | None = None
    hazard_severity: float | None = None
    connectivity_estimate: float | None = None
    report_count: int | None = None
    observed_at: datetime | None = None
    reference: ReportingReference | None = None

    @classmethod
    def from_contract(cls, village: VillageSnapshot) -> "ZoneObservation":
        validate_village(village)
        return cls(village_id=village.id, population_estimate=village.population_estimate,
                   hazard_severity=village.hazard_severity,
                   connectivity_estimate=village.connectivity_estimate,
                   report_count=village.report_count)


@dataclass(frozen=True)
class ZoneReview:
    observation: ZoneObservation
    as_of: datetime
    classification: str
    investigation_priority: Literal["urgent", "high", "standard", "routine"]
    outreach_candidate: bool
    reports_per_1000: float | None
    expected_reports: float | None
    anomaly_score: float | None
    freshness: Literal["fresh", "unknown", "stale"]
    missing_information: tuple[str, ...]
    reasons: tuple[str, ...]
    verification_task: str
    version: str = ZONE_VERSION

    def to_contract(self) -> SilentZone | None:
        if not self.outreach_candidate:
            return None
        return SilentZone(self.observation.village_id, self.reasons)


def _reporting_gap(zone: ZoneObservation, rate: Fraction | None, stale: bool,
                   reasons: list[str]) -> tuple[float | None, float | None]:
    reference = zone.reference
    if reference is None:
        reasons.append("No comparable reporting baseline. No anomaly score.")
        return None, None
    count("reference population", reference.population, positive=True)
    count("reference reports", reference.reports)
    if (reference.population is None or reference.reports is None
            or not isinstance(reference.source_ref, str) or not reference.source_ref.strip()):
        raise ValueError("A reference requires population, report count and source")
    if zone.population_estimate is None:
        return None, None
    expected = Fraction(reference.reports * zone.population_estimate, reference.population)
    reasons.append(f"Reference implies {float(expected):.2f} reports over the same window.")
    if reference.reports < MIN_REFERENCE_REPORTS or expected < MIN_EXPECTED:
        reasons.append("Reference or expected count too small for a shortfall score.")
        return float(expected), None
    if stale or rate is None:
        return float(expected), None
    reference_rate = Fraction(1000 * reference.reports, reference.population)
    shortfall = max(Fraction(0), 1 - rate / reference_rate) * 100
    reasons.append(f"Population-normalized reporting shortfall {float(shortfall):.2f}/100.")
    return float(expected), float(shortfall)


def assess_zone(zone: ZoneObservation, *, as_of: datetime) -> ZoneReview:
    """Classify every zone, including non-candidates and snapshots with data gaps."""
    utc(as_of)
    identifier(zone.village_id)
    count("population_estimate", zone.population_estimate, positive=True)
    count("report_count", zone.report_count)
    hazard = ratio("hazard_severity", zone.hazard_severity)
    connectivity = ratio("connectivity_estimate", zone.connectivity_estimate)
    missing = tuple(name for name in ("hazard_severity", "connectivity_estimate",
                                      "population_estimate", "report_count", "observed_at", "reference")
                    if getattr(zone, name) is None)
    reasons = []
    if zone.observed_at is None:
        freshness = "unknown"
        reasons.append("Observation age unknown. Verify freshness before relying on this screen.")
    else:
        utc(zone.observed_at)
        age = as_of - zone.observed_at
        if age < timedelta(0):
            raise ValueError("Observation is after the cutoff")
        freshness = "stale" if age >= STALE_AFTER else "fresh"
        reasons.append(f"Oldest operational observation is {age.total_seconds() / 3600:.2f} hours old.")

    population, received = zone.population_estimate, zone.report_count
    rate = None if population is None or received is None else Fraction(1000 * received, population)
    reasons.append(f"Hazard {zone.hazard_severity}, estimated connectivity {zone.connectivity_estimate}.")
    if rate is None:
        reasons.append(f"Report count {received}, population {population}. Reporting rate unavailable.")
    else:
        reasons.append(f"{received} reports for {population} residents, {float(rate):.3f} per 1,000.")
    expected, anomaly = _reporting_gap(zone, rate, freshness == "stale", reasons)
    high = hazard is not None and hazard >= HIGH_HAZARD
    sparse = received == 0 or (anomaly is not None and anomaly >= SHORTFALL_THRESHOLD)
    candidate = high and sparse and freshness != "stale"
    if received == 0:
        reasons.append("No reports received. Silence establishes neither safety nor casualties.")
    elif sparse:
        reasons.append("Reporting is at least 50% below the comparable reference.")

    if freshness == "stale":
        classification = "stale_observations"
        priority = "high" if high or hazard is None else "standard"
        task = "Refresh hazard, connectivity and report counts with a local contact before comparison."
    elif hazard is None or received is None or population is None:
        classification = "insufficient_data"
        priority = "high" if high or hazard is None else "standard"
        task = "Verify missing indicators and check reporting access with the local coordinator."
    elif connectivity is None:
        classification = "unknown_connectivity"
        priority = "high" if high else "standard"
        task = "Confirm channel availability and request a welfare update through a local contact."
    elif high and connectivity <= DISCONNECTED and sparse:
        classification = "high_risk_disconnected_silent_zone"
        priority = "urgent"
        task = "Ask the coordinator for an immediate welfare check via an alternate contact channel."
    elif high and connectivity >= CONNECTED:
        classification = "high_risk_connected"
        priority = "high" if sparse else "standard"
        task = ("Verify message intake and contact a local representative about the reporting gap."
                if sparse else "Check whether received reports cover all affected areas.")
    elif high:
        classification = "high_risk_limited_connectivity"
        priority = "high" if sparse else "standard"
        task = "Verify whether intermittent access is preventing updates from affected households."
    elif hazard < LOW_HAZARD and received == 0:
        classification = "low_risk_no_reports"
        priority = "routine" if connectivity >= CONNECTED else "standard"
        task = "Check the next scheduled update and reconfirm the hazard estimate."
    else:
        classification = "monitor"
        priority = "standard" if sparse or connectivity <= DISCONNECTED else "routine"
        task = "Check reporting coverage and reassess at the next incident update."

    reasons.extend((f"Investigation priority {priority}. Classification {classification}.", task))
    return ZoneReview(zone, as_of, classification, priority, candidate,
                      None if rate is None else float(rate), expected, anomaly, freshness,
                      missing, tuple(reasons), task)


def review_zones(zones: tuple[ZoneObservation, ...], *, as_of: datetime) -> tuple[ZoneReview, ...]:
    """Keep one review per supplied village. Reject duplicate IDs rather than double-counting."""
    utc(as_of)
    if len({z.village_id for z in zones}) != len(zones):
        raise ValueError("Expected one observation per village")
    return tuple(assess_zone(zone, as_of=as_of) for zone in zones)


def detect_silent_zones(
    villages: tuple[VillageSnapshot, ...], *, as_of: datetime
) -> tuple[SilentZone, ...]:
    zones = tuple(ZoneObservation.from_contract(v) for v in villages)
    return tuple(flag for review in review_zones(zones, as_of=as_of)
                 if (flag := review.to_contract()) is not None)
