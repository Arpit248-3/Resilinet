"""Synthetic Phase 2 examples. No backend, intelligence, network or database access."""

import json
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import UUID

from .priority import PriorityCase, PriorityContext, assess_priority
from .silent_zones import ReportingReference, ZoneObservation, review_zones


def main() -> None:
    # Construct synthetic raw counts that reproduce the normalized proposal examples.
    zone_a = PriorityCase(
        context=PriorityContext(village_id=UUID(int=101), vulnerable_people=90,
                                requested_units=100, fulfilled_units=20, source_ref="synthetic-A"),
        urgency_signal=.95, people_at_risk=100, connectivity_estimate=.05, hazard_severity=.90,
        waiting_minutes=864,
    )
    zone_b = PriorityCase(
        context=PriorityContext(village_id=UUID(int=102), vulnerable_people=45,
                                requested_units=100, fulfilled_units=60, source_ref="synthetic-B"),
        urgency_signal=.75, people_at_risk=100, connectivity_estimate=.70, hazard_severity=.55,
        waiting_minutes=1296,
    )
    missing = replace(zone_a, context=replace(zone_a.context, vulnerable_people=None))
    print("SYNTHETIC PRIORITY EXAMPLES")
    print(json.dumps(asdict(assess_priority(zone_a, evidence_confidence=.05)), indent=2, default=str))
    for name, case in [
        ("B", zone_b), ("A without vulnerability", missing),
        ("A after 60 of 100 units delivered", replace(zone_a, context=replace(zone_a.context, fulfilled_units=60))),
    ]:
        result = assess_priority(case)
        print(name, result.category, result.score_range, result.recommended_action)

    exercise = Path(__file__).resolve().parents[1] / "datasets/flood-v1.json"
    flood = json.loads(exercise.read_text(encoding="utf-8"))
    cutoff = datetime.fromisoformat(flood["as_of"])
    counts = Counter(village for village, _ in {(r["village_id"], r["id"]) for r in flood["reports"]})
    zones = tuple(ZoneObservation(
        village_id=UUID(v["id"]), population_estimate=v["population_estimate"],
        hazard_severity=v["hazard_severity"], connectivity_estimate=v["connectivity_estimate"],
        report_count=counts[v["id"]],
    ) for v in flood["villages"])
    print("\nFLOOD-V1 SCREEN WITHOUT A REPORTING BASELINE")
    for village, review in zip(flood["villages"], review_zones(zones, as_of=cutoff), strict=True):
        print(village["name"], review.classification, review.investigation_priority,
              f"{review.reports_per_1000:.3f} reports per 1,000. Freshness {review.freshness}.")
        if review.outreach_candidate:
            print(" ", review.verification_task)

    reference = ReportingReference(population=2000, reports=20, source_ref="synthetic-reference")
    comparison = tuple(ZoneObservation(
        village_id=UUID(int=n), population_estimate=n, hazard_severity=.9,
        connectivity_estimate=.1, report_count=4, reference=reference, observed_at=cutoff,
    ) for n in (400, 2000))
    print("\nSEPARATE SYNTHETIC BASELINE EXAMPLE")
    for r in review_zones(comparison, as_of=cutoff):
        print(r.observation.population_estimate, "residents,", r.reports_per_1000,
              "reports per 1,000, shortfall", r.anomaly_score, "outreach", r.outreach_candidate)


if __name__ == "__main__":
    main()
