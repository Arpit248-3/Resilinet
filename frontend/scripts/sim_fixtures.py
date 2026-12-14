"""Materialize Python-verified FloodSimulation, Phase3Engine, and Intelligence outputs for Phase 6."""
import hashlib
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from uuid import UUID

from decision_engine.allocation import available_stock, plan_allocations
from decision_engine.experiments import _PROFILES, compare, prepare
from decision_engine.orchestrator import build_operational_briefing
from decision_engine.priority import PriorityCase, PriorityContext, assess_priority
from decision_engine.routing import plan_route
from decision_engine.silent_zones import ZoneObservation, assess_zone
from decision_engine.simulation import FloodSimulation
from intelligence import fuse_evidence, review_sos
from intelligence.interfaces import EvidenceSignal, SosInput

ROOT = Path(__file__).resolve().parents[2]
PHASE3_RESULTS = ROOT / "decision_engine" / "phase3-results.json"

CURATED_SOS_EXAMPLES = (
    {
        "id": "stage4_prompt_example",
        "title": "Multi-need flood report with vulnerable groups & road blockage",
        "text": (
            "Flood water has entered our village. Two children need drinking water "
            "and one elderly person requires medical assistance. The main road is blocked."
        ),
        "locale": "en-IN",
    },
    {
        "id": "negation_mixed",
        "title": "Explicit negation combined with valid water need",
        "text": "No rescue needed, but send drinking water. Two children need water.",
        "locale": "en-IN",
    },
    {
        "id": "uncertain_denial",
        "title": "Denial, lifted warning, and uncertain headcount",
        "text": "No one is injured. The flood warning has ended, though maybe 50 people need shelter.",
        "locale": "en-IN",
    },
    {
        "id": "typo_urgent",
        "title": "Spelling noise with trapped roof rescue cue",
        "text": "Plz resque 5 traped peple on roof, watr rising fast near the bridge.",
        "locale": "en-IN",
    },
    {
        "id": "baseline_willow",
        "title": "Baseline SOS-101 · Willow Bend",
        "text": "Four people trapped on a roof. Water is rising.",
        "locale": "en-IN",
    },
)


def _serialize_sos(text: str, locale: str) -> dict:
    review = review_sos(SosInput(text, locale))
    return {
        "text": text,
        "locale": locale,
        "sos": asdict(review.extraction),
        "classifier": {
            "labels": list(review.prediction.labels),
            "margins": [{"label": label, "score": score} for label, score in review.prediction.margins],
            "coverage": review.prediction.coverage,
            "abstention": review.prediction.abstention,
            "method": review.prediction.method,
            "limitations": review.prediction.limitations,
            "review_reasons": list(review.review_reasons),
        },
        "requires_review": review.requires_review,
        "review_reasons": list(review.review_reasons),
    }


def _route_detail(detail, cut: str) -> dict | None:
    if detail is None:
        return None
    return {
        "route": {**asdict(detail.route), "as_of": cut},
        "node_ids": [str(n) for n in detail.node_ids],
        "weighted_cost": detail.weighted_cost,
        "warnings": list(detail.warnings),
    }


def _plan_metrics(plan, stock) -> dict:
    def totals(rows):
        demand = sum(o.demand.quantity for o in rows)
        proposed = sum(o.proposed for o in rows)
        return {
            "demand": demand,
            "simulated_fulfilled": proposed,
            "unmet": demand - proposed,
            "fulfillment_fraction": proposed / demand if demand else None,
        }

    remaining = {s.sku: s.available for s in plan.remaining_stock}
    by_sku = {}
    for s in stock:
        sku_totals = totals([o for o in plan.outcomes if o.demand.sku == s.sku])
        allocated = sum(a.quantity for a in plan.recommendations if a.sku == s.sku)
        conserved = (
            s.available == allocated + remaining[s.sku]
            and remaining[s.sku] >= 0
            and sku_totals["simulated_fulfilled"] == allocated
        )
        if not conserved:
            raise RuntimeError(f"Stock conservation failed for {s.sku}")
        by_sku[s.sku] = {
            **sku_totals,
            "available": s.available,
            "remaining": remaining[s.sku],
            "conserved": conserved,
        }
    return {
        "method": plan.method,
        "critical": totals([o for o in plan.outcomes if o.critical]),
        "overall": totals(plan.outcomes),
        "by_sku": by_sku,
        "stock_conserved": all(row["conserved"] for row in by_sku.values()),
        "load_used": plan.load_used,
        "capacity_left": plan.capacity_left,
        "unreachable_requests": len(plan.unreachable),
        "critical_escalations": len(plan.escalations),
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


def _capture_state(
    sim: FloodSimulation,
    *,
    state_id: str,
    label: str,
    category: str,
    python_call: str,
    summary: str,
    capacity: int = 100,
) -> dict:
    data, context = sim.snapshot()
    cut = data["as_of"]
    now = datetime.fromisoformat(cut)
    fingerprint = hashlib.sha256(json.dumps([data, context], sort_keys=True).encode()).hexdigest()

    inputs = prepare(sim, capacity)
    fcfs_plan = plan_allocations(inputs.demands, inputs.stock, method="fcfs", constraints=inputs.limits)
    priority_plan = plan_allocations(inputs.demands, inputs.stock, method="priority", constraints=inputs.limits)

    snapshot = {key: data[key] for key in ("as_of", "villages", "reports", "inventory", "roads")}
    snapshot.update(
        depots=[data["depot"]],
        shelters=[data["shelter"]],
        assessments=[],
        potential_silent_zones=[],
    )

    routes = {}
    route_reviews = {}
    zone_reviews = {}
    zones = {}
    analysis = {}
    evidence_by_village = {}

    for village in data["villages"]:
        vid = village["id"]
        uid = UUID(vid)
        review = sim.route_to(uid)
        routes[vid] = {**asdict(review.primary.route), "as_of": cut}
        route_reviews[vid] = {
            "as_of": cut,
            "primary": _route_detail(review.primary, cut),
            "alternative": _route_detail(review.alternative, cut),
            "excluded": [asdict(e) for e in review.excluded],
        }

        v_reports = [r for r in data["reports"] if r["village_id"] == vid]
        zone = assess_zone(
            ZoneObservation(
                village_id=uid,
                population_estimate=village["population_estimate"],
                hazard_severity=village["hazard_severity"],
                connectivity_estimate=village["connectivity_estimate"],
                report_count=len(v_reports),
                observed_at=now,
            ),
            as_of=now,
        )
        zone_reviews[vid] = asdict(zone)
        if zone.outreach_candidate:
            snapshot["potential_silent_zones"].append(asdict(zone.to_contract()))
            zones[vid] = asdict(zone)

        signals = tuple(
            EvidenceSignal(
                UUID(e["id"]),
                e["source"],
                datetime.fromisoformat(e["observed_at"]),
                e["independent_source_key"],
                e["supports_claim"],
            )
            for e in context["evidence_signals"]
            if e["village_id"] == vid
        )
        fusion = fuse_evidence(signals, as_of=now) if signals else None
        if fusion is not None:
            evidence_by_village[vid] = {**asdict(fusion), "contradictory": fusion.contradictory}

        v_demand = next((d for d in inputs.demands if d.village_id == uid), None)
        urgency, people, vulnerable, initial_wait = _PROFILES[village["name"]]
        wait = (
            sim.request_history(uid, v_demand.sku, initial_wait)[0]
            if v_demand is not None
            else initial_wait
        )
        priority = assess_priority(
            PriorityCase(
                context=PriorityContext(
                    village_id=uid,
                    vulnerable_people=vulnerable,
                    requested_units=v_demand.quantity if v_demand else 0,
                    fulfilled_units=0,
                    source_ref="phase6-simulation",
                ),
                urgency_signal=urgency,
                people_at_risk=people,
                waiting_minutes=wait,
                connectivity_estimate=village["connectivity_estimate"],
                hazard_severity=village["hazard_severity"],
            )
        )
        if fusion is not None:
            snapshot["assessments"].append(
                {
                    "village_id": vid,
                    "assessment": {
                        "as_of": cut,
                        "algorithm_version": priority.version + "/" + fusion.method,
                        "evidence_confidence": fusion.assessment.confidence,
                        "evidence_reasons": list(fusion.assessment.reasons),
                        "need_priority": (priority.score or 0.0) / 100.0,
                        "priority_reasons": list(priority.reasons),
                    },
                }
            )
        for report in v_reports:
            sos_payload = _serialize_sos(report["text"], report["locale"])
            # Keep full extraction & priority detail while trimming large static arrays from scenario snapshots.
            sos_compact = {
                **sos_payload["sos"],
                "unknown_fields": [],
            }
            cls_compact = {
                **sos_payload["classifier"],
                "margins": [m for m in sos_payload["classifier"]["margins"] if m["score"] >= 0.05],
            }
            analysis[report["id"]] = {
                "sos": sos_compact,
                "classifier": cls_compact,
                "priority": asdict(priority),
                "evidence": evidence_by_village.get(vid),
            }

    fcfs_summary = _plan_metrics(fcfs_plan, inputs.stock)
    prio_summary = _plan_metrics(priority_plan, inputs.stock)
    briefing = build_operational_briefing(
        as_of=cut,
        villages=data["villages"],
        priority_reviews={
            r["village_id"]: analysis[r["id"]]["priority"]
            for r in data["reports"]
            if r["id"] in analysis
        },
        zone_reviews=zone_reviews,
        evidence_reviews=evidence_by_village,
        route_reviews=route_reviews,
        fcfs=fcfs_summary,
        priority=prio_summary,
    )

    return {
        "id": state_id,
        "label": label,
        "category": category,
        "python_call": python_call,
        "summary": summary,
        "snapshot_sha256": fingerprint,
        "capacity": capacity,
        "unit_loads": dict(inputs.limits.unit_loads),
        "snapshot": snapshot,
        "demands": context["demands"],
        "blockages": data["blockage_reports"],
        "routes": routes,
        "routeReviews": route_reviews,
        "zones": zones,
        "zoneReviews": zone_reviews,
        "analysis": analysis,
        "evidenceByVillage": evidence_by_village,
        "allocation": {
            "fcfs": fcfs_summary,
            "priority": prio_summary,
        },
        "suggestions": [asdict(a) for a in priority_plan.recommendations],
        "briefing": asdict(briefing),
    }


def _verified_phase3_evidence() -> dict:
    raw = PHASE3_RESULTS.read_bytes()
    file_sha256 = hashlib.sha256(raw).hexdigest()
    exported = json.loads(raw.decode("utf-8"))
    by_name = {row["scenario"]: row for row in exported["comparisons"]}

    # Verify reported headline counts against the exported JSON before bundling.
    assert by_name["scarce"]["results"]["fcfs"]["critical"]["simulated_fulfilled"] == 3
    assert by_name["scarce"]["results"]["priority"]["critical"]["simulated_fulfilled"] == 12
    assert by_name["critical_shortage"]["results"]["fcfs"]["critical"]["simulated_fulfilled"] == 0
    assert by_name["critical_shortage"]["results"]["priority"]["critical"]["simulated_fulfilled"] == 6
    assert by_name["load_limited"]["results"]["fcfs"]["critical"]["simulated_fulfilled"] == 0
    assert by_name["load_limited"]["results"]["priority"]["critical"]["simulated_fulfilled"] == 6
    assert by_name["load_limited"]["results"]["fcfs"]["overall"]["simulated_fulfilled"] == 11
    assert by_name["load_limited"]["results"]["priority"]["overall"]["simulated_fulfilled"] == 6

    # Replay deterministic allocation outputs (excluding timing) against live Python code.
    for row in exported["comparisons"]:
        live = compare(row["scenario"], seed=row["seed"], trials=1)
        assert live["snapshot_sha256"] == row["snapshot_sha256"]
        for method in ("fcfs", "priority"):
            assert live["results"][method]["critical"] == row["results"][method]["critical"]
            assert live["results"][method]["overall"] == row["results"][method]["overall"]
            assert live["results"][method]["outcomes"] == row["results"][method]["outcomes"]

    return {
        "source_file": "decision_engine/phase3-results.json",
        "source_sha256": file_sha256,
        **exported,
    }


def build_simulation_bundle() -> dict:
    sim = FloodSimulation(seed=1729)
    data, _ = sim.snapshot()
    willow = UUID(data["villages"][0]["id"])
    reed = UUID(data["villages"][1]["id"])
    mill = UUID(data["villages"][2]["id"])
    silt = UUID(data["villages"][3]["id"])
    high_meadow = UUID(data["villages"][4]["id"])
    road_201 = UUID(data["roads"][0]["id"])
    road_203 = UUID(data["roads"][2]["id"])
    road_204 = UUID(data["roads"][3]["id"])

    states = []

    # 0. Baseline
    states.append(
        _capture_state(
            sim,
            state_id="baseline",
            label="Baseline · Flood-v1 (09:00 UTC)",
            category="baseline",
            python_call="FloodSimulation(seed=1729)",
            summary=(
                "Initial synthetic scenario: 18 water packs, 10 food boxes, roads 201 and 205 blocked. "
                "North Depot reaches Willow Bend via 2.50 km detour (202 → 203)."
            ),
        )
    )

    # 1. New SOS injection (Reed Crossing urgent water emergency)
    sim.reset()
    sim.new_emergency(reed, text="Nine people stranded. Water needed urgently.", sku="water_pack", quantity=9)
    states.append(
        _capture_state(
            sim,
            state_id="new_sos_reed",
            label="Inject Emergency SOS · Reed Crossing",
            category="sos",
            python_call='sim.new_emergency(reed, text="Nine people stranded...", sku="water_pack", quantity=9)',
            summary=(
                "Appends urgent SOS to Reed Crossing (09:01 UTC). Reed leaves silent-zone list, triggers "
                "critical priority (83.92), and competes for scarce water packs."
            ),
        )
    )

    # 1b. Complex SOS injection (Stage 4.4 multi-need report on Silt Hollow)
    sim.reset()
    sim.new_emergency(
        silt,
        text=(
            "Flood water has entered our village. Two children need drinking water "
            "and one elderly person requires medical assistance. The main road is blocked."
        ),
        sku="water_pack",
        quantity=8,
    )
    states.append(
        _capture_state(
            sim,
            state_id="new_sos_silt",
            label="Complex Multi-Need SOS · Silt Hollow",
            category="sos",
            python_call='sim.new_emergency(silt, text="Flood water has entered...", sku="water_pack", quantity=8)',
            summary=(
                "Injects multi-clause SOS mentioning children, elderly medical aid, drinking water, and "
                "road blockage; preserves explicit 8-unit demand without inventing unstated quantities."
            ),
        )
    )

    # 2. Conflicting evidence on Willow Bend
    sim.reset()
    sim.add_conflicting_reports(willow)
    states.append(
        _capture_state(
            sim,
            state_id="conflicting_evidence",
            label="Add Conflicting Evidence · Willow Bend",
            category="evidence",
            python_call="sim.add_conflicting_reports(willow)",
            summary=(
                "Appends opposing citizen claims for Willow Bend. Evidence fusion retains disagreement "
                "and lowers heuristic support without silently cancelling requested demand."
            ),
        )
    )

    # 3. Connectivity disruption & severity spike on High Meadow
    sim.reset()
    sim.change_connectivity(high_meadow, 0.08)
    sim.increase_severity(high_meadow, 0.65)
    states.append(
        _capture_state(
            sim,
            state_id="connectivity_disruption",
            label="Connectivity Drop & Hazard Spike · High Meadow",
            category="connectivity",
            python_call="sim.change_connectivity(high_meadow, 0.08); sim.increase_severity(high_meadow, 0.65)",
            summary=(
                "Drops High Meadow connectivity from 75% to 8% and increases hazard from 25% to 90%, "
                "raising isolation and hazard priority factors while preserving prior reports."
            ),
        )
    )

    # 4. Silent-zone outreach view (degrade Mill Bank connectivity + boost hazard while Willow/Reed/Silt inspected)
    sim.reset()
    sim.change_connectivity(mill, 0.12)
    sim.increase_severity(mill, 0.25)
    states.append(
        _capture_state(
            sim,
            state_id="silent_zone_investigation",
            label="Silent-Zone Investigation · Outreach Review",
            category="silent_zone",
            python_call="sim.change_connectivity(mill_bank, 0.12); sim.increase_severity(mill_bank, 0.25)",
            summary=(
                "High-hazard zero-report villages Reed Crossing (95% hazard, 5% connectivity) and Silt Hollow "
                "(88%, 12%) trigger urgent welfare-check tasks; Mill Bank shifts to high-risk limited connectivity."
            ),
        )
    )

    # 5. Inventory scarcity (Critical shortage: 6 water packs vs 21 critical demand)
    sim.reset()
    sim.reduce_inventory("water_pack", 12)
    sim.new_emergency(reed, text="Nine people stranded. Water needed urgently.", sku="water_pack", quantity=9)
    states.append(
        _capture_state(
            sim,
            state_id="inventory_scarcity",
            label="Inventory Scarcity · Critical Water Shortage",
            category="allocation",
            python_call='sim.reduce_inventory("water_pack", 12); sim.new_emergency(reed, quantity=9)',
            summary=(
                "Reduces water_pack stock to 6 and adds Reed emergency (21 critical units demanded). "
                "FCFS delivers 0/21 critical units; Priority delivers 6/21 across critical villages."
            ),
        )
    )

    # 6. Tight vehicle load budget (capacity = 12)
    sim.reset()
    states.append(
        _capture_state(
            sim,
            state_id="tight_load_budget",
            label="Tight Load Budget · Capacity 12 Trade-Off",
            category="allocation",
            python_call="FloodSimulation() + prepare(sim, capacity=12)",
            capacity=12,
            summary=(
                "Vehicle budget = 12 (water_pack = 2, food_box = 1). Priority delivers 6/12 critical water packs "
                "(6 total packages), whereas FCFS delivers 0/12 critical (11 total packages)."
            ),
        )
    )

    # 7. Reopen road 201 -> Direct primary path + alternative route
    sim.reset()
    sim.set_road(road_201, blocked=False)
    states.append(
        _capture_state(
            sim,
            state_id="reopen_road_201",
            label="Reopen Road 201 · Alternative Route Active",
            category="routing",
            python_call="sim.set_road(road_201, blocked=False)",
            summary=(
                "Reopening Road 201 yields a 600 m primary path (cost 1,680) to Willow Bend while preserving "
                "the 2,500 m detour via Mill Bank (cost 3,512) as the ranked alternative route."
            ),
        )
    )

    # 8. Road closure on 203 -> Willow & Reed unreachable, Mill Bank & High Meadow served
    sim.reset()
    sim.set_road(road_203, blocked=True)
    states.append(
        _capture_state(
            sim,
            state_id="close_road_203",
            label="Close Road 203 · Partial Network Disconnection",
            category="routing",
            python_call="sim.set_road(road_203, blocked=True)",
            summary=(
                "Closing Mill Bank → Willow Bend renders Willow Bend and Reed Crossing unreachable; "
                "both allocators skip isolated demand, conserve 3 unallocated water packs, and escalate."
            ),
        )
    )

    # 9. Disconnect Willow Bend -> All inbound roads closed
    sim.reset()
    sim.disconnect(willow)
    states.append(
        _capture_state(
            sim,
            state_id="disconnect_willow",
            label="Disconnect Willow Bend · Unreachable Critical",
            category="routing",
            python_call="sim.disconnect(willow)",
            summary=(
                "Closes all inbound roads to Willow Bend. Route returns status=unreachable with null distance; "
                "0/12 critical units allocated under both FCFS and Priority; 1 critical escalation raised."
            ),
        )
    )

    # 10. Compound crisis cascade
    sim.reset()
    sim.increase_severity(willow, 0.15)
    sim.new_emergency(reed, text="Nine people stranded. Water needed urgently.", sku="water_pack", quantity=9)
    sim.add_conflicting_reports(willow)
    sim.reduce_inventory("water_pack", 10)
    sim.set_road(road_204, blocked=True)
    states.append(
        _capture_state(
            sim,
            state_id="crisis_cascade",
            label="Combined Crisis Cascade · Scarcity + Conflict + Isolation",
            category="cascade",
            python_call=(
                "increase_severity(willow, 0.15) → new_emergency(reed, 9) → add_conflicting_reports(willow) "
                "→ reduce_inventory(water_pack, 10) → set_road(204, blocked=True)"
            ),
            summary=(
                "Compound flood escalation: 8 water packs remain, Willow Bend has conflicting claims, and "
                "Reed Crossing's new urgent request is cut off via Road 204—Priority redirects all 8 packs to Willow Bend."
            ),
        )
    )

    return {
        "version": "flood-v1-phase6",
        "generated_by": "frontend/scripts/sim_fixtures.py",
        "scenarios": states,
        "sosExamples": [_serialize_sos(item["text"], item["locale"]) | {"id": item["id"], "title": item["title"]} for item in CURATED_SOS_EXAMPLES],
    }


def build_evidence_bundle() -> dict:
    return _verified_phase3_evidence()
