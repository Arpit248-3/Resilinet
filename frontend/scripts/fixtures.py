"""Materialize advisory demo data offline. Never run as part of an API request."""
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from uuid import UUID

import yaml
from jsonschema import Draft202012Validator

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sim_fixtures import build_evidence_bundle, build_simulation_bundle

from decision_engine.allocation import plan_allocations
from decision_engine.experiments import _PROFILES, prepare
from decision_engine.priority import PriorityCase, PriorityContext, assess_priority
from decision_engine.silent_zones import ZoneObservation, assess_zone
from decision_engine.simulation import FloodSimulation
from intelligence import fuse_evidence, review_sos
from intelligence.interfaces import EvidenceSignal, SosInput

FRONTEND = Path(__file__).resolve().parents[1]
ROOT = FRONTEND.parent


def serialize(value):
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(type(value))


def wire(value):
    return json.loads(json.dumps(value, default=serialize))


def generate():
    spec = yaml.safe_load((ROOT / "contracts/openapi.yaml").read_text(encoding="utf8"))
    operations = {op["operationId"]: op for path in spec["paths"].values()
                  for op in path.values() if isinstance(op, dict) and "operationId" in op}

    def example(name):
        return operations[name]["responses"]["200"]["content"]["application/json"]["example"]

    def validate(name, value):
        Draft202012Validator({"components": spec["components"],
                              "$ref": "#/components/schemas/" + name}).validate(wire(value))

    sim = FloodSimulation()
    data, context = sim.snapshot()
    cut = data["as_of"]
    now = datetime.fromisoformat(cut)
    snapshot = {key: data[key] for key in ("as_of", "villages", "reports", "inventory", "roads")}
    snapshot.update(depots=[data["depot"]], shelters=[data["shelter"]],
                    assessments=[], potential_silent_zones=[])
    inputs = prepare(sim, 100)
    plan = plan_allocations(inputs.demands, inputs.stock, method="priority", constraints=inputs.limits)
    fcfs_plan = plan_allocations(inputs.demands, inputs.stock, method="fcfs", constraints=inputs.limits)
    suggestions = dict(as_of=cut, suggestions=[asdict(a) for a in plan.recommendations])
    validate("Allocations", suggestions)

    def path_detail(detail):
        if detail is None:
            return None
        return dict(
            route=dict(asdict(detail.route), as_of=cut),
            node_ids=detail.node_ids,
            weighted_cost=detail.weighted_cost,
            warnings=detail.warnings,
        )

    def plan_summary(result):
        return dict(
            method=result.method,
            load_used=result.load_used,
            capacity_left=result.capacity_left,
            remaining_stock=[asdict(s) for s in result.remaining_stock],
            outcomes=[
                dict(
                    village_id=o.demand.village_id,
                    sku=o.demand.sku,
                    requested=o.demand.quantity,
                    proposed=o.proposed,
                    unmet=o.unmet,
                    critical=o.critical,
                    reachable=o.reachable,
                    reasons=o.reasons,
                )
                for o in result.outcomes
            ],
        )

    allocation_summary = dict(
        capacity=inputs.limits.capacity,
        unit_loads=dict(inputs.limits.unit_loads),
        priority=plan_summary(plan),
        fcfs=plan_summary(fcfs_plan),
    )
    routes, route_reviews, details, zones, zone_reviews = {}, {}, {}, {}, {}
    for village in data["villages"]:
        vid = village["id"]
        uid = UUID(vid)
        review = sim.route_to(uid)
        route = review.primary.route
        routes[vid] = dict(asdict(route), as_of=cut)
        validate("Route", routes[vid])
        route_reviews[vid] = dict(
            as_of=cut,
            primary=path_detail(review.primary),
            alternative=path_detail(review.alternative),
            excluded=[asdict(e) for e in review.excluded],
        )
        reports = [r for r in data["reports"] if r["village_id"] == vid]
        zone = assess_zone(ZoneObservation(
            village_id=uid, population_estimate=village["population_estimate"],
            hazard_severity=village["hazard_severity"],
            connectivity_estimate=village["connectivity_estimate"],
            report_count=len(reports), observed_at=now), as_of=now)
        zone_reviews[vid] = asdict(zone)
        if zone.outreach_candidate:
            snapshot["potential_silent_zones"].append(asdict(zone.to_contract()))
            zones[vid] = asdict(zone)
        for report in reports:
            demand = next(d for d in inputs.demands if d.village_id == uid)
            urgency, people, vulnerable, wait = _PROFILES[village["name"]]
            priority = assess_priority(PriorityCase(
                context=PriorityContext(village_id=uid, vulnerable_people=vulnerable,
                                        requested_units=demand.quantity, fulfilled_units=0,
                                        source_ref="phase3-synthetic"),
                urgency_signal=urgency, people_at_risk=people, waiting_minutes=wait,
                connectivity_estimate=village["connectivity_estimate"],
                hazard_severity=village["hazard_severity"]))
            assert priority.to_contract() == demand.priority
            sos_review = review_sos(SosInput(report["text"], report["locale"]))
            details[report["id"]] = dict(
                sos=asdict(sos_review.extraction),
                classifier=dict(
                    labels=sos_review.prediction.labels,
                    margins=[dict(label=label, score=score) for label, score in sos_review.prediction.margins],
                    coverage=sos_review.prediction.coverage,
                    abstention=sos_review.prediction.abstention,
                    method=sos_review.prediction.method,
                    limitations=sos_review.prediction.limitations,
                    review_reasons=sos_review.review_reasons,
                ),
                priority=asdict(priority), evidence=None)
            signals = tuple(EvidenceSignal(
                UUID(e["id"]), e["source"], datetime.fromisoformat(e["observed_at"]),
                e["independent_source_key"], e["supports_claim"])
                for e in context["evidence_signals"] if e["village_id"] == vid)
            if signals:
                fusion = fuse_evidence(signals, as_of=now)
                details[report["id"]]["evidence"] = dict(asdict(fusion), contradictory=fusion.contradictory)
                snapshot["assessments"].append(dict(village_id=vid, assessment=dict(
                    as_of=cut, algorithm_version=priority.version + "/" + fusion.method,
                    evidence_confidence=fusion.assessment.confidence, evidence_reasons=fusion.assessment.reasons,
                    need_priority=demand.priority.score, priority_reasons=demand.priority.reasons)))
    assert set(zones) == set(data["potential_silent_zone_ids"])
    validate("IncidentSnapshot", snapshot)
    receipt = example("getDelivery")
    key = example("getSigningKey")
    hold = example("reserveInventory")
    validate("Delivery", receipt)
    validate("SigningKey", key)
    validate("Reservation", hold)
    output = FRONTEND / "src" / "fixtures"
    output.mkdir(parents=True, exist_ok=True)
    for name, payload in {
        "operations": dict(getIncidentSnapshot=snapshot, recommendAllocations=suggestions,
                           calculateRoute=routes, getDelivery=receipt, getSigningKey=key,
                           reserveInventory=hold, analysis=details, zones=zones,
                           zoneReviews=zone_reviews, routeReviews=route_reviews,
                           allocationSummary=allocation_summary,
                           demands=context["demands"], blockages=data["blockage_reports"]),
        "field": dict(incident_id=context["incident"]["id"],
                      actor_id=next(u["id"] for u in context["users"] if u["role"] == "citizen"),
                      villages=[dict(id=v["id"], name=v["name"]) for v in data["villages"]]),
        "simulation": build_simulation_bundle(),
        "evidence": build_evidence_bundle(),
    }.items():
        text = (
            json.dumps(wire(payload), separators=(",", ":"))
            if name in ("simulation", "evidence")
            else json.dumps(wire(payload), indent=2) + "\n"
        )
        (output / (name + ".json")).write_text(text, encoding="utf8")


if __name__ == "__main__":
    generate()
