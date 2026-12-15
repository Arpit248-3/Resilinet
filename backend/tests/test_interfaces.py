"""Examples of mapping snapshot data to the independent Python ports."""

import subprocess
import sys
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime
from uuid import UUID

import networkx as nx
import pytest
from jsonschema import ValidationError

from backend.tests.doubles import DecisionEngineStub, IntelligenceStub
from datasets.seed import CONTRACTS
from decision_engine.interfaces import (
    Allocation,
    DecisionEngine,
    Demand,
    PriorityInput,
    Road,
    Route,
    RouteRequest,
    SilentZone,
    Stock,
    VillageSnapshot,
)
from intelligence.interfaces import EvidenceSignal, Intelligence, SosInput


def test_standalone_imports():
    # Disable site-packages and expose only the two interface directories.
    for package in ("intelligence", "decision_engine"):
        subprocess.run(
            [sys.executable, "-E", "-S", "-c", "import interfaces"],
            cwd=CONTRACTS.parent / package,
            check=True,
        )


def test_snapshot_inputs(flood, check_schema):
    data, context = flood
    cutoff = datetime.fromisoformat(data["as_of"])
    counts = Counter(row["village_id"] for row in data["reports"])
    villages = tuple(
        VillageSnapshot(UUID(row["id"]), row["population_estimate"], row["hazard_severity"],
                        row["connectivity_estimate"], counts[row["id"]])
        for row in data["villages"]
    )
    silent_ids = {v.id for v in villages if v.report_count == 0}
    assert silent_ids == set(map(UUID, data["potential_silent_zone_ids"]))
    assert all(v.hazard_severity > 0.8 and v.connectivity_estimate < 0.2
               for v in villages if v.id in silent_ids)

    village = villages[0]
    report = next(r for r in data["reports"] if UUID(r["village_id"]) == village.id)
    signals = tuple(
        EvidenceSignal(UUID(s["id"]), s["source"], datetime.fromisoformat(s["observed_at"]),
                       s["independent_source_key"], s["supports_claim"])
        for s in context["evidence_signals"] if UUID(s["village_id"]) == village.id
    )
    assert len(signals) == 4 and len({s.independent_source_key for s in signals}) == 3
    assert {s.supports_claim for s in signals} == {True, False}
    assert all(s.observed_at <= cutoff for s in signals)

    intelligence: Intelligence = IntelligenceStub()
    engine: DecisionEngine = DecisionEngineStub(
        zones=tuple(SilentZone(i, ("Outreach fixture",)) for i in sorted(silent_ids))
    )
    analysis = intelligence.analyze_sos(SosInput(report["text"], report["locale"]))
    evidence = intelligence.assess_evidence(signals, as_of=cutoff)
    priority = engine.calculate_priority(
        PriorityInput(village, analysis.urgency_signal, analysis.people_estimate, waiting_minutes=0)
    )
    zones = engine.detect_silent_zones(villages, as_of=cutoff)
    check_schema("IncidentSnapshot", {
        **{k: data[k] for k in ("as_of", "villages", "reports", "inventory", "roads")},
        "depots": [data["depot"]],
        "shelters": [data["shelter"]],
        "assessments": [{
            "village_id": str(village.id),
            "assessment": {
                "as_of": data["as_of"], "algorithm_version": "stub-v1",
                "evidence_confidence": evidence.confidence,
                "evidence_reasons": list(evidence.reasons),
                "need_priority": priority.score,
                "priority_reasons": list(priority.reasons),
            },
        }],
        "potential_silent_zones": [
            {"village_id": str(z.village_id), "reasons": list(z.reasons)} for z in zones
        ],
    })


def test_shortage_and_allocation(flood, operations, check_schema):
    data, context = flood
    stock = tuple(Stock(r["sku"], r["on_hand"] - r["reserved"]) for r in data["inventory"])
    suggestion = operations["recommendAllocations"]["responses"]["200"]["content"]["application/json"]["example"]
    item = suggestion["suggestions"][0]
    engine = DecisionEngineStub(allocations=(
        Allocation(UUID(item["village_id"]), item["sku"], item["quantity"], tuple(item["reasons"])),
    ))
    demands = tuple(
        Demand(UUID(d["village_id"]), d["sku"], d["quantity"], engine.priority)
        for d in context["demands"]
    )
    for row in stock:
        assert sum(d.quantity for d in demands if d.sku == row.sku) > row.available
    result = engine.recommend_allocations(demands, stock)
    for allocation in result:
        assert any(d.village_id == allocation.village_id and d.sku == allocation.sku
                   and d.quantity >= allocation.quantity for d in demands)
    for row in stock:
        assert sum(a.quantity for a in result if a.sku == row.sku) <= row.available
    check_schema("Allocations", {
        "as_of": data["as_of"],
        "suggestions": [dict(asdict(a), village_id=str(a.village_id), reasons=list(a.reasons))
                        for a in result],
    })


def test_detour_and_disconnection(flood, operations, check_schema):
    data, _ = flood
    op = operations["calculateRoute"]
    query = op["requestBody"]["content"]["application/json"]["example"]
    expected = op["responses"]["200"]["content"]["application/json"]["example"]
    request = RouteRequest(
        UUID(query["from_node_id"]), UUID(query["to_node_id"]),
        tuple(UUID(n["id"]) for n in [*data["villages"], data["depot"], data["shelter"]]),
        tuple(Road(UUID(r["id"]), UUID(r["source_node_id"]), UUID(r["destination_node_id"]),
                   r["distance_m"], r["hazard_severity"], r["blocked"]) for r in data["roads"]),
        datetime.fromisoformat(data["as_of"]),
    )
    assert {str(r.id) for r in request.roads if r.blocked} == {
        r["road_id"] for r in data["blockage_reports"]
    }
    # Check the example against the open graph independently of the stub.
    graph = nx.DiGraph()
    graph.add_nodes_from(request.node_ids)
    for road in request.roads:
        if not road.blocked:
            graph.add_edge(road.source_node_id, road.destination_node_id, road=road)
    path = nx.shortest_path(graph, request.from_node_id, request.to_node_id)
    edges = [graph[a][b]["road"] for a, b in zip(path, path[1:], strict=False)]
    assert [str(r.id) for r in edges] == expected["road_ids"]
    assert sum(r.distance_m for r in edges) == expected["distance_m"] == 2500
    engine = DecisionEngineStub(route=Route(
        "found", tuple(r.id for r in edges), expected["distance_m"], tuple(expected["reasons"])
    ))
    result = engine.calculate_route(request)
    assert result.road_ids == tuple(map(UUID, expected["road_ids"]))
    graph.remove_edge(path[0], path[1])
    assert not nx.has_path(graph, request.from_node_id, request.to_node_id)
    disconnected = replace(
        request,
        roads=tuple(replace(r, blocked=True) if r.id == edges[0].id else r for r in request.roads),
    )
    unreachable = DecisionEngineStub().calculate_route(disconnected)
    wire = dict(asdict(unreachable), as_of=data["as_of"], road_ids=list(unreachable.road_ids),
                reasons=list(unreachable.reasons))
    check_schema("Route", wire)
    with pytest.raises(ValidationError):
        check_schema("Route", {**wire, "distance_m": 0})
