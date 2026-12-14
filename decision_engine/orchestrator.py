"""Pure Python disaster orchestration and deterministic briefing over Phase 1-3 engines.

Keeps domain isolation intact (`decision_engine` never imports `intelligence` or `backend`);
callers may inject `sos_analyzer` and `evidence_assessor` callbacks for full pipeline execution.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from time import perf_counter_ns
from typing import Any, Callable
from uuid import NAMESPACE_URL, UUID, uuid5

from ._validation import count, identifier, ratio
from .allocation import Constraints, Method, Plan, RequestInfo, available_stock, plan_allocations
from .experiments import _PROFILES, prepare
from .interfaces import Allocation, Demand, Road, RouteRequest, Stock
from .priority import PRIORITY_VERSION, PriorityCase, PriorityContext, PriorityReview, assess_priority
from .routing import HAZARD_WEIGHT, NodeLocation, RoadInfo, RouteOptions, RouteReview, plan_route
from .silent_zones import ZONE_VERSION, ZoneObservation, ZoneReview, assess_zone
from .simulation import FloodSimulation


SosAnalyzer = Callable[[str, str], dict[str, Any]]
EvidenceAssessor = Callable[[tuple[dict[str, Any], ...], datetime], dict[str, Any]]

_DEFAULT_UNIT_LOADS: tuple[tuple[str, int], ...] = (("water_pack", 2), ("food_box", 1))


@dataclass(frozen=True)
class SosInjection:
    """Caller-supplied SOS report; leaves package demand unset unless explicitly supplied."""

    village_id: UUID
    text: str
    locale: str = "en-IN"
    sku: str | None = None
    quantity: int | None = None


@dataclass(frozen=True)
class CustomPriorityProfile:
    """Validated priority inputs supporting missing factors without zero substitution."""

    urgency_signal: float | None = None
    people_at_risk: int | None = None
    vulnerable_people: int | None = None
    waiting_minutes: int | None = None


@dataclass(frozen=True)
class LiveScenarioSpec:
    """Validated combination of custom disaster perturbations for one reproducible run."""

    seed: int = 1729
    capacity: int = 100
    max_hazard: float | None = None
    hazard_overrides: tuple[tuple[UUID, float], ...] = ()
    connectivity_overrides: tuple[tuple[UUID, float], ...] = ()
    inventory_available: tuple[tuple[str, int], ...] = ()
    sos_injections: tuple[SosInjection, ...] = ()
    conflicting_villages: tuple[UUID, ...] = ()
    road_states: tuple[tuple[UUID, bool], ...] = ()
    extra_demands: tuple[tuple[UUID, str, int], ...] = ()
    evidence_signals: tuple[tuple[UUID, dict[str, Any]], ...] = ()
    priority_overrides: tuple[tuple[UUID, CustomPriorityProfile], ...] = ()
    unit_loads: tuple[tuple[str, int], ...] = _DEFAULT_UNIT_LOADS


@dataclass(frozen=True)
class OperationalBriefing:
    """Deterministic briefing derived strictly from computed engine outputs (Stage 9.3)."""

    generated_at: str
    headline: str
    critical_alerts: tuple[str, ...]
    silent_zone_actions: tuple[str, ...]
    allocation_summary: str
    routing_alerts: tuple[str, ...]
    evidence_warnings: tuple[str, ...]
    caveats: tuple[str, ...]
    lines: tuple[str, ...]


@dataclass(frozen=True)
class LiveSimulationResult:
    """Complete verified engine outputs, timing telemetry, provenance, and briefing."""

    as_of: str
    input_sha256: str
    elapsed_ms: float
    provenance: dict[str, Any]
    warnings: tuple[str, ...]
    snapshot: dict[str, Any]
    demands: tuple[dict[str, Any], ...]
    priority_reviews: dict[str, dict[str, Any]]
    zone_reviews: dict[str, dict[str, Any]]
    evidence_reviews: dict[str, dict[str, Any]]
    sos_reviews: dict[str, dict[str, Any]]
    route_reviews: dict[str, dict[str, Any]]
    allocation_fcfs: dict[str, Any]
    allocation_priority: dict[str, Any]
    briefing: OperationalBriefing


def _validate_spec(spec: LiveScenarioSpec) -> None:
    count("seed", spec.seed)
    count("capacity", spec.capacity, positive=True)
    ratio("max_hazard", spec.max_hazard)
    for vid, level in spec.hazard_overrides:
        identifier(vid)
        if ratio("hazard_level", level) is None:
            raise ValueError("Expected finite hazard level in [0, 1]")
    for vid, est in spec.connectivity_overrides:
        identifier(vid)
        if ratio("connectivity_estimate", est) is None:
            raise ValueError("Expected finite connectivity estimate in [0, 1]")
    for sku, qty in spec.inventory_available:
        if not isinstance(sku, str) or not sku.strip():
            raise ValueError("Invalid SKU")
        count("inventory_available", qty)
        if qty is None:
            raise ValueError("Expected available inventory quantity")
    for inj in spec.sos_injections:
        identifier(inj.village_id)
        if not isinstance(inj.text, str) or not inj.text.strip() or len(inj.text) > 4000:
            raise ValueError("Invalid SOS text")
        if (inj.sku is None) != (inj.quantity is None):
            raise ValueError("Provide both sku and positive quantity when specifying demand, or neither")
        if inj.quantity is not None:
            count("sos quantity", inj.quantity, positive=True)
    for vid in spec.conflicting_villages:
        identifier(vid)
    for road_id, blocked in spec.road_states:
        identifier(road_id)
        if type(blocked) is not bool:
            raise ValueError("Expected boolean road state")
    for vid, sku, qty in spec.extra_demands:
        identifier(vid)
        if not isinstance(sku, str) or not sku.strip():
            raise ValueError("Invalid demand SKU")
        count("demand quantity", qty, positive=True)
        if qty is None:
            raise ValueError("Expected positive demand quantity")


def _summarize_plan(plan: Plan, stock: tuple[Stock, ...]) -> dict[str, Any]:
    def bucket(rows):
        requested = sum(o.demand.quantity for o in rows)
        proposed = sum(o.proposed for o in rows)
        return {
            "demand": requested,
            "simulated_fulfilled": proposed,
            "unmet": requested - proposed,
            "fulfillment_fraction": proposed / requested if requested else None,
        }

    remaining = {s.sku: s.available for s in plan.remaining_stock}
    by_sku: dict[str, Any] = {}
    for s in stock:
        sku_rows = [o for o in plan.outcomes if o.demand.sku == s.sku]
        allocated = sum(a.quantity for a in plan.recommendations if a.sku == s.sku)
        conserved = (
            s.available == allocated + remaining[s.sku]
            and remaining[s.sku] >= 0
            and bucket(sku_rows)["simulated_fulfilled"] == allocated
        )
        if not conserved:
            raise RuntimeError(f"Stock conservation invariant violated for {s.sku}")
        by_sku[s.sku] = {
            **bucket(sku_rows),
            "available": s.available,
            "remaining": remaining[s.sku],
            "conserved": conserved,
        }

    return {
        "method": plan.method,
        "critical": bucket([o for o in plan.outcomes if o.critical]),
        "overall": bucket(plan.outcomes),
        "by_sku": by_sku,
        "stock_conserved": all(row["conserved"] for row in by_sku.values()),
        "load_used": plan.load_used,
        "capacity_left": plan.capacity_left,
        "unreachable_requests": len(plan.unreachable),
        "critical_escalations": len(plan.escalations),
        "recommendations": [
            {
                "village_id": str(a.village_id),
                "sku": a.sku,
                "quantity": a.quantity,
                "reasons": list(a.reasons),
            }
            for a in plan.recommendations
        ],
        "outcomes": [
            {
                "village_id": str(o.demand.village_id),
                "sku": o.demand.sku,
                "requested": o.demand.quantity,
                "proposed": o.proposed,
                "unmet": o.unmet,
                "critical": o.critical,
                "reachable": o.reachable,
                "reasons": list(o.reasons),
            }
            for o in plan.outcomes
        ],
    }


def _apply_operations(spec: LiveScenarioSpec) -> tuple[FloodSimulation, dict[str, Any], dict[str, Any], list[str], list[str]]:
    sim = FloodSimulation(seed=spec.seed)
    applied: list[str] = []
    warnings: list[str] = []

    for vid, estimate in spec.connectivity_overrides:
        sim.change_connectivity(vid, estimate)
        applied.append(f"change_connectivity({vid}, {estimate})")

    for sku, qty in spec.inventory_available:
        sim.set_available(sku, qty)
        applied.append(f"set_available({sku}, {qty})")

    for vid in spec.conflicting_villages:
        sim.add_conflicting_reports(vid)
        applied.append(f"add_conflicting_reports({vid})")

    for road_id, blocked in spec.road_states:
        sim.set_road(road_id, blocked=blocked)
        applied.append(f"set_road({road_id}, blocked={blocked})")

    narrative_reports: list[SosInjection] = []
    for inj in spec.sos_injections:
        if inj.sku is not None and inj.quantity is not None:
            sim.new_emergency(inj.village_id, text=inj.text, sku=inj.sku, quantity=inj.quantity)
            applied.append(f"new_emergency({inj.village_id}, {inj.sku}={inj.quantity})")
        else:
            narrative_reports.append(inj)
            applied.append(f"inject_narrative_sos({inj.village_id})")

    for vid, sku, qty in spec.extra_demands:
        sim.new_emergency(vid, text=f"Additional {sku.replace('_', ' ')} request ({qty} units).", sku=sku, quantity=qty)
        applied.append(f"extra_demand({vid}, {sku}={qty})")

    data, context = sim.snapshot()

    # Validate any narrative-only SOS against existing villages and merge without fabricating package demand.
    village_map = {v["id"]: v for v in data["villages"]}
    for idx, inj in enumerate(narrative_reports):
        vid_str = str(inj.village_id)
        if vid_str not in village_map:
            raise ValueError("Unknown reference in villages")
        report_id = str(uuid5(NAMESPACE_URL, f"resilinet-narrative:{spec.seed}:{idx}:{vid_str}:{inj.text}"))
        data["reports"].append({
            "id": report_id,
            "village_id": vid_str,
            "text": inj.text,
            "locale": inj.locale,
            "observed_at": data["as_of"],
            "status": "received",
        })
        if vid_str in data["potential_silent_zone_ids"]:
            data["potential_silent_zone_ids"].remove(vid_str)
        warnings.append(f"SOS for {village_map[vid_str]['name']} carried no explicit package demand; kept demand unchanged.")

    # Apply exact hazard overrides on detached snapshot copy (supports decreases as well as increases).
    for vid, level in spec.hazard_overrides:
        vid_str = str(vid)
        if vid_str not in village_map:
            raise ValueError("Unknown reference in villages")
        village_map[vid_str]["hazard_severity"] = float(level)
        applied.append(f"hazard_override({vid}, {level})")

    for vid, sig in spec.evidence_signals:
        if str(vid) not in village_map:
            raise ValueError("Unknown reference in villages")
        context["evidence_signals"].append({**sig, "village_id": str(vid)})
        applied.append(f"evidence_signal({vid})")

    return sim, data, context, applied, warnings


def _route_for_village(
    sim: FloodSimulation, data: dict[str, Any], vid: UUID, *, max_hazard: float | None
) -> tuple[RouteReview, dict[str, Any]]:
    request, options = sim.route_inputs(vid)
    if max_hazard is not None:
        options = RouteOptions(options.locations, options.road_info, max_hazard=max_hazard)
    review = plan_route(request, options=options)

    def serialize_detail(detail):
        if detail is None:
            return None
        return {
            "route": {**asdict(detail.route), "as_of": data["as_of"], "road_ids": [str(r) for r in detail.route.road_ids]},
            "node_ids": [str(n) for n in detail.node_ids],
            "weighted_cost": detail.weighted_cost,
            "warnings": list(detail.warnings),
        }

    return review, {
        "as_of": data["as_of"],
        "primary": serialize_detail(review.primary),
        "alternative": serialize_detail(review.alternative),
        "excluded": [{"road_id": str(e.road_id), "reason": e.reason} for e in review.excluded],
    }


def build_operational_briefing(
    *,
    as_of: str,
    villages: list[dict[str, Any]],
    priority_reviews: dict[str, dict[str, Any]],
    zone_reviews: dict[str, dict[str, Any]],
    evidence_reviews: dict[str, dict[str, Any]],
    route_reviews: dict[str, dict[str, Any]],
    fcfs: dict[str, Any],
    priority: dict[str, Any],
) -> OperationalBriefing:
    """Synthesize a traceable deterministic briefing directly from structured outputs."""
    names = {v["id"]: v["name"] for v in villages}
    critical_alerts: list[str] = []
    for vid, pr in priority_reviews.items():
        if pr.get("emergency_review"):
            score_label = f"{pr['score']:.1f}/100" if pr.get("score") is not None else f"incomplete [{pr['score_range'][0]:.1f}, {pr['score_range'][1]:.1f}]"
            critical_alerts.append(f"{names.get(vid, vid)}: Emergency screening required (score {score_label}).")

    silent_actions = tuple(
        f"{names.get(vid, vid)}: {zr['verification_task']} ({zr['classification'].replace('_', ' ')})"
        for vid, zr in zone_reviews.items()
        if zr.get("outreach_candidate")
    )

    routing_alerts: list[str] = []
    for vid, rr in route_reviews.items():
        route = rr["primary"]["route"]
        if route["status"] == "unreachable":
            routing_alerts.append(f"{names.get(vid, vid)}: Unreachable under active road closures ({len(rr['excluded'])} excluded segments).")

    evidence_warnings = tuple(
        f"{names.get(vid, vid)}: Opposing evidence retained (heuristic confidence {ev.get('assessment', {}).get('confidence', 0) * 100:.1f}%)."
        for vid, ev in evidence_reviews.items()
        if ev.get("contradictory")
    )

    prio_crit = priority["critical"]
    fcfs_crit = fcfs["critical"]
    allocation_summary = (
        f"Priority allocation proposes {prio_crit['simulated_fulfilled']}/{prio_crit['demand']} critical units "
        f"({priority['overall']['simulated_fulfilled']}/{priority['overall']['demand']} overall, load {priority['load_used']}), "
        f"compared with FCFS {fcfs_crit['simulated_fulfilled']}/{fcfs_crit['demand']} critical "
        f"({fcfs['overall']['simulated_fulfilled']}/{fcfs['overall']['demand']} overall). "
        f"Stock conserved: {'Yes' if priority['stock_conserved'] and fcfs['stock_conserved'] else 'Check'}."
    )

    headline = (
        f"Advisory snapshot at {as_of}: {len(critical_alerts)} critical screening alerts, "
        f"{len(silent_actions)} silent-zone outreach tasks, {len(routing_alerts)} unreachable destinations."
    )
    caveats = (
        "Advisory synthetic/prototype output; allocations are proposals pending human coordinator approval.",
        "Silent zones never imply casualty counts; route metrics exclude field safety guarantees and travel ETA.",
    )
    lines = tuple([headline, allocation_summary, *critical_alerts, *silent_actions, *routing_alerts, *evidence_warnings, *caveats])

    return OperationalBriefing(
        generated_at=as_of,
        headline=headline,
        critical_alerts=tuple(critical_alerts),
        silent_zone_actions=silent_actions,
        allocation_summary=allocation_summary,
        routing_alerts=tuple(routing_alerts),
        evidence_warnings=evidence_warnings,
        caveats=caveats,
        lines=lines,
    )


def run_live_simulation(
    spec: LiveScenarioSpec | None = None,
    *,
    sos_analyzer: SosAnalyzer | None = None,
    evidence_assessor: EvidenceAssessor | None = None,
) -> LiveSimulationResult:
    """Execute real Python decision engines across an arbitrary validated scenario configuration."""
    cfg = spec or LiveScenarioSpec()
    _validate_spec(cfg)
    started = perf_counter_ns()

    sim, data, context, applied, warnings = _apply_operations(cfg)
    as_of_dt = datetime.fromisoformat(data["as_of"])
    overrides_map = {str(vid): prof for vid, prof in cfg.priority_overrides}

    sos_reviews: dict[str, dict[str, Any]] = {}
    if sos_analyzer is not None:
        for report in data["reports"]:
            sos_reviews[report["id"]] = sos_analyzer(report["text"], report["locale"])

    evidence_reviews: dict[str, dict[str, Any]] = {}
    if evidence_assessor is not None:
        for v in data["villages"]:
            scoped = tuple(s for s in context["evidence_signals"] if s["village_id"] == v["id"])
            if scoped:
                evidence_reviews[v["id"]] = evidence_assessor(scoped, as_of_dt)

    # Routes & silent zones
    route_reviews: dict[str, dict[str, Any]] = {}
    reachable: set[UUID] = set()
    zone_reviews: dict[str, dict[str, Any]] = {}
    silent_contracts: list[dict[str, Any]] = []

    for v in data["villages"]:
        vid = UUID(v["id"])
        r_review, r_serialized = _route_for_village(sim, data, vid, max_hazard=cfg.max_hazard)
        route_reviews[v["id"]] = r_serialized
        if r_review.primary.route.status == "found":
            reachable.add(vid)

        v_reports = [r for r in data["reports"] if r["village_id"] == v["id"]]
        z_review = assess_zone(
            ZoneObservation(
                village_id=vid,
                population_estimate=v["population_estimate"],
                hazard_severity=v["hazard_severity"],
                connectivity_estimate=v["connectivity_estimate"],
                report_count=len(v_reports),
                observed_at=as_of_dt,
            ),
            as_of=as_of_dt,
        )
        zone_reviews[v["id"]] = asdict(z_review)
        if z_review.outreach_candidate:
            silent_contracts.append({"village_id": v["id"], "reasons": list(z_review.reasons)})

    # Priority assessments and demand preparation (supporting incomplete priority bounds cleanly)
    demands_list: list[Demand] = []
    request_info: list[RequestInfo] = []
    priority_reviews: dict[str, dict[str, Any]] = {}
    villages_by_id = {v["id"]: v for v in data["villages"]}

    demand_rows_by_village: dict[str, list[dict[str, Any]]] = {}
    for d in context["demands"]:
        demand_rows_by_village.setdefault(d["village_id"], []).append(d)

    for vid_str, v in villages_by_id.items():
        vid = UUID(vid_str)
        prof = overrides_map.get(vid_str)
        base_u, base_p, base_vul, base_w = _PROFILES.get(v["name"], (None, None, None, 0))
        v_demands = demand_rows_by_village.get(vid_str, [])
        req_qty = sum(row["quantity"] for row in v_demands) if v_demands else None

        if prof is not None:
            urgency = prof.urgency_signal
            people = prof.people_at_risk
            vulnerable = prof.vulnerable_people
            wait = prof.waiting_minutes if prof.waiting_minutes is not None else 0
            source_ref = "live-custom-override"
        else:
            urgency, people, vulnerable = base_u, base_p, base_vul
            if v_demands:
                wait, _ = sim.request_history(vid, v_demands[0]["sku"], base_w)
            else:
                wait = base_w
            source_ref = "flood-v1-profile"

        p_review: PriorityReview = assess_priority(
            PriorityCase(
                context=PriorityContext(
                    village_id=vid,
                    vulnerable_people=vulnerable,
                    requested_units=req_qty if req_qty is not None else (0 if prof is None else None),
                    fulfilled_units=0,
                    source_ref=source_ref,
                ),
                urgency_signal=urgency,
                people_at_risk=people,
                waiting_minutes=wait,
                connectivity_estimate=v["connectivity_estimate"],
                hazard_severity=v["hazard_severity"],
            )
        )
        priority_reviews[vid_str] = asdict(p_review)
        if p_review.missing_inputs:
            warnings.append(f"{v['name']} priority incomplete (missing {', '.join(p_review.missing_inputs)}); preserved bounds.")

        for d in v_demands:
            history_wait, emergency = sim.request_history(vid, d["sku"], base_w)
            effective_wait = prof.waiting_minutes if prof and prof.waiting_minutes is not None else history_wait
            contract_priority = (
                p_review.to_contract()
                if p_review.score is not None
                else assess_priority(
                    PriorityCase(
                        context=PriorityContext(
                        village_id=vid,
                        vulnerable_people=base_vul,
                        requested_units=d["quantity"],
                        fulfilled_units=0,
                        source_ref="allocation-fallback",
                    ),
                        urgency_signal=base_u,
                        people_at_risk=base_p,
                        waiting_minutes=effective_wait,
                        connectivity_estimate=v["connectivity_estimate"],
                        hazard_severity=v["hazard_severity"],
                    )
                ).to_contract()
            )
            demands_list.append(Demand(vid, d["sku"], d["quantity"], contract_priority))
            request_info.append(RequestInfo(vid, d["sku"], effective_wait, emergency or p_review.emergency_review))

    stock = tuple(available_stock(r["sku"], r["on_hand"], r["reserved"]) for r in data["inventory"])
    limits = Constraints(tuple(request_info), frozenset(reachable), cfg.capacity, cfg.unit_loads)
    fcfs_plan = plan_allocations(tuple(demands_list), stock, method="fcfs", constraints=limits)
    prio_plan = plan_allocations(tuple(demands_list), stock, method="priority", constraints=limits)

    fcfs_summary = _summarize_plan(fcfs_plan, stock)
    prio_summary = _summarize_plan(prio_plan, stock)

    snapshot = {
        "as_of": data["as_of"],
        "villages": data["villages"],
        "reports": data["reports"],
        "inventory": data["inventory"],
        "roads": data["roads"],
        "depots": [data["depot"]],
        "shelters": [data["shelter"]],
        "assessments": [],
        "potential_silent_zones": silent_contracts,
    }

    briefing = build_operational_briefing(
        as_of=data["as_of"],
        villages=data["villages"],
        priority_reviews=priority_reviews,
        zone_reviews=zone_reviews,
        evidence_reviews=evidence_reviews,
        route_reviews=route_reviews,
        fcfs=fcfs_summary,
        priority=prio_summary,
    )

    input_digest = hashlib.sha256(
        json.dumps([data, context, cfg.capacity, cfg.max_hazard], sort_keys=True).encode()
    ).hexdigest()
    elapsed_ms = round((perf_counter_ns() - started) / 1_000_000, 3)

    provenance = {
        "seed": cfg.seed,
        "capacity": cfg.capacity,
        "max_hazard": cfg.max_hazard,
        "applied_operations": applied,
        "versions": {
            "priority": PRIORITY_VERSION,
            "silent_zones": ZONE_VERSION,
            "routing": f"networkx-hazard-{HAZARD_WEIGHT}",
        },
        "ai_callbacks": {
            "sos_analyzer_attached": sos_analyzer is not None,
            "evidence_assessor_attached": evidence_assessor is not None,
        },
    }

    return LiveSimulationResult(
        as_of=data["as_of"],
        input_sha256=input_digest,
        elapsed_ms=elapsed_ms,
        provenance=provenance,
        warnings=tuple(dict.fromkeys(warnings)),
        snapshot=snapshot,
        demands=tuple(context["demands"]),
        priority_reviews=priority_reviews,
        zone_reviews=zone_reviews,
        evidence_reviews=evidence_reviews,
        sos_reviews=sos_reviews,
        route_reviews=route_reviews,
        allocation_fcfs=fcfs_summary,
        allocation_priority=prio_summary,
        briefing=briefing,
    )
