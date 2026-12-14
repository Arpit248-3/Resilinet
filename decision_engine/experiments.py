"""Paired synthetic comparisons. Run with python -m decision_engine.experiments."""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from uuid import UUID

from .allocation import Constraints, Method, Plan, RequestInfo, available_stock, plan_allocations
from .interfaces import Demand, Stock
from .priority import PriorityCase, PriorityContext, assess_priority
from .simulation import FloodSimulation

SEED = 1729
TRIALS = 101
EXPORT = Path(__file__).with_name("phase3-results.json")
SCENARIOS = ("sufficient", "scarce", "critical_shortage", "unreachable_critical",
             "food_only_shortage", "load_limited")


@dataclass(frozen=True)
class Inputs:
    demands: tuple[Demand, ...]
    stock: tuple[Stock, ...]
    limits: Constraints


def configure(name: str, seed: int = SEED) -> FloodSimulation:
    sim = FloodSimulation(seed)
    data, _ = sim.snapshot()
    willow, reed = (UUID(v["id"]) for v in data["villages"][:2])
    if name == "sufficient":
        sim.set_available("water_pack", 27)
        sim.set_available("food_box", 20)
    elif name == "critical_shortage":
        sim.reduce_inventory("water_pack", 12)
        sim.new_emergency(reed, text="Nine people stranded. Water needed urgently.",
                          sku="water_pack", quantity=9)
    elif name == "unreachable_critical":
        sim.disconnect(willow)
    elif name == "food_only_shortage":
        sim.set_available("water_pack", 27)
    elif name not in ("scarce", "load_limited"):
        raise ValueError("Unknown experiment")
    return sim


# Explicit synthetic supplements, not population estimates inferred from SOS text.
# Each row gives urgency, people at risk, distinct vulnerable count and wait minutes.
_PROFILES = {
    "Willow Bend": (.90, 4, 3, 10),
    "Mill Bank": (.60, 15, 3, 90),
    "High Meadow": (.50, 20, 4, 120),
    "Reed Crossing": (.95, 9, 6, 0),
    "Silt Hollow": (.85, 8, 4, 0),
}


def prepare(sim: FloodSimulation, capacity: int) -> Inputs:
    data, context = sim.snapshot()
    villages = {v["id"]: v for v in data["villages"]}
    demands, info, reachable = [], [], set()
    for item in context["demands"]:
        village = villages[item["village_id"]]
        vid = UUID(village["id"])
        urgency, people, vulnerable, initial_wait = _PROFILES[village["name"]]
        waiting, emergency = sim.request_history(vid, item["sku"], initial_wait)
        quantity = item["quantity"]
        case = PriorityCase(
            context=PriorityContext(village_id=vid, vulnerable_people=vulnerable,
                                    requested_units=quantity, fulfilled_units=0,
                                    source_ref="phase3-synthetic"),
            urgency_signal=urgency, people_at_risk=people, waiting_minutes=waiting,
            connectivity_estimate=village["connectivity_estimate"],
            hazard_severity=village["hazard_severity"],
        )
        review = assess_priority(case)
        demands.append(Demand(vid, item["sku"], quantity, review.to_contract()))
        info.append(RequestInfo(vid, item["sku"], waiting, emergency or review.emergency_review))
        if sim.route_to(vid).primary.route.status == "found":
            reachable.add(vid)
    stock = tuple(available_stock(r["sku"], r["on_hand"], r["reserved"]) for r in data["inventory"])
    limits = Constraints(tuple(info), frozenset(reachable), capacity, (("water_pack", 2), ("food_box", 1)))
    return Inputs(tuple(demands), stock, limits)


def _metrics(plan: Plan, stock: tuple[Stock, ...]) -> dict:
    def totals(rows):
        demand = sum(o.demand.quantity for o in rows)
        proposed = sum(o.proposed for o in rows)
        return {"demand": demand, "simulated_fulfilled": proposed, "unmet": demand - proposed,
                "fulfillment_fraction": proposed / demand if demand else None}

    remaining = {s.sku: s.available for s in plan.remaining_stock}
    by_sku = {}
    for s in stock:
        totals_sku = totals([o for o in plan.outcomes if o.demand.sku == s.sku])
        allocated = sum(a.quantity for a in plan.recommendations if a.sku == s.sku)
        conserved = (s.available == allocated + remaining[s.sku] and remaining[s.sku] >= 0
                     and totals_sku["simulated_fulfilled"] == allocated)
        if not conserved:
            raise RuntimeError("Stock conservation failed")
        by_sku[s.sku] = dict(totals_sku, available=s.available, remaining=remaining[s.sku],
                              conserved=conserved)
    return {
        "critical": totals([o for o in plan.outcomes if o.critical]),
        "overall": totals(plan.outcomes),
        "by_sku": by_sku, "stock_conserved": all(row["conserved"] for row in by_sku.values()),
        "load_used": plan.load_used, "capacity_left": plan.capacity_left,
        "unreachable_requests": len(plan.unreachable), "critical_escalations": len(plan.escalations),
        "outcomes": [{"village_id": str(o.demand.village_id), "sku": o.demand.sku,
                      "proposed": o.proposed, "unmet": o.unmet, "critical": o.critical,
                      "reachable": o.reachable, "reasons": list(o.reasons)} for o in plan.outcomes],
    }


def compare(name: str, *, seed: int = SEED, trials: int = TRIALS) -> dict:
    if type(trials) is not int or trials < 1:
        raise ValueError("Expected positive trial count")
    sim = configure(name, seed)
    data, context = sim.snapshot()
    inputs = prepare(sim, 12 if name == "load_limited" else 100)
    methods: tuple[Method, ...] = ("fcfs", "priority")

    def run(method: Method) -> Plan:
        return plan_allocations(inputs.demands, inputs.stock, method=method, constraints=inputs.limits)

    # Warm up both methods. Reuse one immutable set of demand, access and resource constraints.
    plans = {method: run(method) for method in methods}
    samples = {method: [] for method in methods}
    for iteration in range(trials):
        for method in (methods if iteration % 2 == 0 else methods[::-1]):
            started = perf_counter_ns()
            result = run(method)
            elapsed = perf_counter_ns() - started
            if result != plans[method]:
                raise RuntimeError("Allocation changed within a paired experiment")
            samples[method].append(elapsed)
    fingerprint = hashlib.sha256(json.dumps([data, context], sort_keys=True).encode()).hexdigest()
    return {
        "scenario": name, "seed": seed, "snapshot_sha256": fingerprint, "as_of": data["as_of"],
        "closed_road_ids": [r["id"] for r in data["roads"] if r["blocked"]],
        "capacity": inputs.limits.capacity, "unit_loads": dict(inputs.limits.unit_loads),
        "stock": {s.sku: s.available for s in inputs.stock},
        "requests": [dict(asdict(row), village_id=str(row.village_id), quantity=d.quantity,
                          priority=d.priority.score, reachable=row.village_id in inputs.limits.reachable)
                     for row, d in zip(inputs.limits.requests, inputs.demands, strict=True)],
        "trials_per_method": trials,
        "results": {method: dict(_metrics(plans[method], inputs.stock),
                                 median_allocation_ns=median(samples[method])) for method in methods},
    }


def main() -> None:
    results = [compare(name) for name in SCENARIOS]
    payload = {"synthetic": True, "version": "flood-v1-phase3",
               "timing": "Median perf_counter_ns for allocation only, alternating paired trials after warmup",
               "fulfillment": "Simulated proposals in package units. No delivery is recorded.",
               "comparisons": results}
    EXPORT.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("Scenario method critical overall unmet conserved median_ns")
    def show(values):
        return f'{values["simulated_fulfilled"]}/{values["demand"]}'

    for case in results:
        for method, row in case["results"].items():
            print(case["scenario"], method, show(row["critical"]), show(row["overall"]),
                  row["overall"]["unmet"], row["stock_conserved"], row["median_allocation_ns"])


if __name__ == "__main__":
    main()
