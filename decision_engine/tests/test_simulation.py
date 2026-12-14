import inspect
import json
from dataclasses import asdict
from uuid import UUID

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from datasets.seed import CONTRACTS, validate_flood
from decision_engine.experiments import EXPORT, SCENARIOS, compare, prepare
from decision_engine.interfaces import AllocationPlanner, DecisionEngine, RoutePlanner
from decision_engine.phase3 import Phase3Engine
from decision_engine.simulation import FloodSimulation


@pytest.fixture(scope="module")
def spec():
    return yaml.safe_load((CONTRACTS / "openapi.yaml").read_text(encoding="utf-8"))


def check(spec, name, value):
    root = {"components": spec["components"], "$ref": f"#/components/schemas/{name}"}
    Draft202012Validator(root, format_checker=FormatChecker()).validate(value)


def ids(sim):
    data, _ = sim.snapshot()
    return tuple(UUID(v["id"]) for v in data["villages"]), tuple(UUID(r["id"]) for r in data["roads"])


def test_live_graph_projection_and_reset(spec):
    sim = FloodSimulation()
    (willow, reed, _, silt, _), roads = ids(sim)
    original = sim.route_to(willow)
    assert original.primary.route.road_ids == roads[1:3]
    assert original.primary.route.distance_m == 2500
    assert original.primary.weighted_cost == pytest.approx(3512)
    assert original.primary.geometry[-1].node_id == willow
    assert {ex.road_id for ex in original.excluded} == {roads[0], roads[4]}
    assert original.alternative is None
    sim.set_road(roads[0], blocked=False)
    opened = sim.route_to(willow)
    assert opened.as_of > original.as_of
    assert opened.primary.route.road_ids == (roads[0],)
    assert opened.alternative.route.road_ids == roads[1:3]
    assert not any("unknown" in reason for reason in opened.primary.warnings)
    assert sim.route_to(willow, max_hazard=.8).primary.route.road_ids == roads[1:3]
    sim.disconnect(willow)
    assert sim.route_to(willow).primary.route.status == "unreachable"
    assert sim.route_to(reed).primary.route.status == "unreachable"
    assert sim.route_to(silt).primary.route.status == "found"
    validate_flood(*sim.snapshot(), spec)
    sim.reset()
    assert sim.route_to(willow) == original


def test_reproducible_operations_preserve_originals_and_schemas(spec):
    sim = FloodSimulation(seed=247)
    baseline = sim.snapshot()
    (_, reed, _, silt, _), roads = ids(sim)

    def change():
        sim.increase_severity(silt, .2)
        sim.change_connectivity(silt, .01)
        sim.reduce_inventory("food_box", 4)
        sim.new_emergency(reed, text="Nine residents need food", sku="food_box", quantity=9)
        sim.add_conflicting_reports(silt)
        sim.set_road(roads[4], blocked=False)
        sim.set_road(roads[6], blocked=True)
        snapshot = sim.snapshot()
        validate_flood(*snapshot, spec)
        return snapshot

    altered = change()
    data, context = altered
    assert data["reports"][:3] == baseline[0]["reports"]
    assert data["villages"][3]["hazard_severity"] == 1
    assert data["villages"][3]["connectivity_estimate"] == .01
    assert data["inventory"][1]["on_hand"] == 6
    assert context["demands"][-1]["quantity"] == 9
    assert {s["supports_claim"] for s in context["evidence_signals"][-2:]} == {True, False}
    assert len({r["id"] for r in data["reports"]}) == 6
    assert not data["potential_silent_zone_ids"]
    sim.reset()
    assert sim.snapshot() == baseline
    assert change() == altered
    data["roads"].clear()
    assert len(sim.snapshot()[0]["roads"]) == 8


def test_existing_sku_increment_and_different_seeds():
    def add(seed):
        sim = FloodSimulation(seed)
        village = ids(sim)[0][0]
        report_id = sim.new_emergency(village, text="More water needed", sku="water_pack", quantity=2)
        assert sim.snapshot()[1]["demands"][0]["quantity"] == 14
        return report_id
    assert add(4) == add(4) != add(5)


def test_invalid_operations_leave_baseline_unchanged():
    sim = FloodSimulation()
    baseline = sim.snapshot()
    village = ids(sim)[0][1]
    for operation in (
        lambda: sim.reduce_inventory("water_pack", 19),
        lambda: sim.reduce_inventory("water_pack", -2),
        lambda: sim.set_road(UUID(int=234), blocked=True),
        lambda: sim.new_emergency(village, text="Unknown", sku="water_pack", quantity=-1),
        lambda: sim.change_connectivity(village, float("nan")),
    ):
        with pytest.raises(ValueError):
            operation()
        assert sim.snapshot() == baseline


def test_new_demand_reaches_planning_and_ages_from_arrival():
    sim = FloodSimulation()
    (_, _, mill, silt, _), _ = ids(sim)
    sim.new_emergency(silt, text="Request water", sku="water_pack", quantity=7)
    sim.new_emergency(mill, text="Also send food", sku="food_box", quantity=2)
    inputs = prepare(sim, capacity=20)
    requests = {(r.village_id, r.sku): r for r in inputs.limits.requests}
    assert requests[silt, "water_pack"].waiting_minutes == 1
    assert requests[mill, "water_pack"].waiting_minutes == 92
    assert requests[mill, "food_box"].waiting_minutes == 0
    assert requests[mill, "food_box"].emergency_review
    sim.reset()
    assert prepare(sim, capacity=20) == prepare(FloodSimulation(), capacity=20)


def test_shared_ports_and_closed_schemas(spec):
    sim = FloodSimulation()
    village = ids(sim)[0][0]
    for disconnected in (False, True):
        if disconnected:
            sim.disconnect(village)
        request, opts = sim.route_inputs(village)
        inputs = prepare(sim, capacity=100)
        engine: DecisionEngine = Phase3Engine(route_options=opts, constraints=inputs.limits)
        assert inspect.signature(Phase3Engine.recommend_allocations) == inspect.signature(
            AllocationPlanner.recommend_allocations)
        assert inspect.signature(Phase3Engine.calculate_route) == inspect.signature(RoutePlanner.calculate_route)
        route = engine.calculate_route(request)
        cutoff = request.as_of.isoformat().replace("+00:00", "Z")
        check(spec, "Route", dict(asdict(route), as_of=cutoff, road_ids=list(map(str, route.road_ids)),
                                  reasons=list(route.reasons)))
        allocations = engine.recommend_allocations(inputs.demands, inputs.stock)
        check(spec, "Allocations", {"as_of": cutoff, "suggestions": [
            dict(asdict(s), village_id=str(s.village_id), reasons=list(s.reasons)) for s in allocations
        ]})
        assert any(a.village_id == village for a in allocations) is not disconnected
        assert (route.status == "unreachable") is disconnected


def test_reproducible_experiments_and_export():
    artifact = json.loads(EXPORT.read_text(encoding="utf-8"))
    assert artifact["synthetic"] is True
    assert [c["scenario"] for c in artifact["comparisons"]] == list(SCENARIOS)
    for saved in artifact["comparisons"]:
        fresh = compare(saved["scenario"], seed=saved["seed"], trials=2)
        for case in (saved, fresh):
            assert case.pop("trials_per_method") > 0
            for result in case["results"].values():
                assert result.pop("median_allocation_ns") > 0
                assert result["stock_conserved"]
                assert result["load_used"] + result["capacity_left"] == case["capacity"]
                for group in ("overall", "critical"):
                    row = result[group]
                    assert row["simulated_fulfilled"] + row["unmet"] == row["demand"]
                for row in result["by_sku"].values():
                    assert row["remaining"] + row["simulated_fulfilled"] == row["available"]
        assert fresh == saved


@pytest.mark.parametrize("name,critical,overall", [
    ("sufficient", (12, 12), (47, 47)),
    ("scarce", (3, 12), (28, 28)),
    ("critical_shortage", (0, 6), (16, 16)),
    ("unreachable_critical", (0, 0), (25, 25)),
    ("food_only_shortage", (12, 12), (37, 37)),
    ("load_limited", (0, 6), (11, 6)),
])
def test_scenario_outcomes(name, critical, overall):
    results = compare(name, trials=1)["results"]
    for i, method in enumerate(("fcfs", "priority")):
        assert results[method]["critical"]["simulated_fulfilled"] == critical[i]
        assert results[method]["overall"]["simulated_fulfilled"] == overall[i]
        if name == "unreachable_critical":
            assert results[method]["unreachable_requests"] == results[method]["critical_escalations"] == 1
