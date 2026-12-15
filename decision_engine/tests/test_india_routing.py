from __future__ import annotations

import math

import pytest

from decision_engine.india_routing import (
    CoordinateValidationError,
    OsmCorridorGraph,
    OsmEdge,
    OsmNode,
    UnknownOsmNode,
    calculate_osm_route,
    haversine_m,
    load_bengaluru_graph,
    validate_wgs84,
)
from scripts.fetch_bengaluru_osm import parse_osm_xml


def test_bengaluru_dataset_provenance_and_scale():
    corridor = load_bengaluru_graph()
    assert corridor.metadata["license"] == "Open Database License (ODbL) 1.0"
    assert "© OpenStreetMap contributors" in corridor.metadata["attribution"]
    assert "Bengaluru" in corridor.metadata["region"]
    assert corridor.metadata["way_count"] >= 50
    assert len(corridor.nodes) >= 60
    assert len(corridor.edges) >= 70


def test_haversine_and_india_coordinate_validation():
    # Known Bengaluru landmarks (~1 km apart in Uttarahalli / Banashankari South bbox)
    dist = haversine_m(12.9050, 77.5050, 12.9140, 77.5050)
    assert math.isclose(dist, 1000.75, rel_tol=0.01)

    validate_wgs84(12.912, 77.511, india_bounds=True)

    # Swapped (lon, lat) must raise CoordinateValidationError
    with pytest.raises(CoordinateValidationError, match="lat/lon order"):
        validate_wgs84(77.511, 12.912, india_bounds=True)

    for bad_lat, bad_lon in ((91.0, 77.5), (12.9, -181.0), (float("nan"), 77.5)):
        with pytest.raises(CoordinateValidationError):
            validate_wgs84(bad_lat, bad_lon)


def test_real_bengaluru_route_and_detour_around_blocked_way():
    corridor = load_bengaluru_graph()
    # Two connected intersections in the South Bengaluru 80 Feet Road / Pattanagere corridor
    origin = "1835530405"
    dest = "3125533428"

    normal = calculate_osm_route(corridor, origin, dest)
    assert normal.primary.status == "found"
    assert normal.primary.distance_m is not None and normal.primary.distance_m > 900
    assert len(normal.primary.osm_way_ids) >= 3
    assert len(normal.primary.polyline) >= 6
    assert "80 Feet Road" in normal.primary.road_names
    assert normal.alternative is not None
    assert normal.alternative.edge_ids != normal.primary.edge_ids

    # Simulate blocking OSM way 172671171 (80 Feet Road): must recalculate valid alternate detour
    way_to_block = 172671171
    detour = calculate_osm_route(corridor, origin, dest, blocked_way_ids=[way_to_block])
    assert detour.primary.status == "found"
    assert way_to_block not in detour.primary.osm_way_ids
    assert detour.primary.distance_m is not None and detour.primary.distance_m > normal.primary.distance_m
    assert detour.excluded[0].osm_way_id == way_to_block

    # Block ways incident to the origin junction so the corridor becomes genuinely unreachable
    incident_ways = {
        edge.osm_way_id
        for edge in corridor.edges
        if origin in (edge.source_node_id, edge.destination_node_id)
    }
    unreachable = calculate_osm_route(corridor, origin, dest, blocked_way_ids=incident_ways)
    assert unreachable.primary.status == "unreachable"
    assert unreachable.primary.distance_m is None
    assert unreachable.primary.polyline == ()
    assert len(unreachable.excluded) >= len(incident_ways)


def test_oneway_direction_and_unknown_node_guards():
    n1 = OsmNode("1", 1, 12.910, 77.505)
    n2 = OsmNode("2", 2, 12.912, 77.507)
    edge = OsmEdge(
        edge_id="e1",
        osm_way_id=555,
        road_name="One-Way Ramp",
        highway="tertiary",
        source_node_id="1",
        destination_node_id="2",
        oneway=True,
        distance_m=haversine_m(n1.latitude, n1.longitude, n2.latitude, n2.longitude),
        polyline=((n1.latitude, n1.longitude), (n2.latitude, n2.longitude)),
    )
    graph = OsmCorridorGraph(
        metadata={"region": "Bengaluru Test", "attribution": "ODbL", "license": "ODbL"},
        nodes={"1": n1, "2": n2},
        edges=(edge,),
    )

    fwd = calculate_osm_route(graph, "1", "2")
    rev = calculate_osm_route(graph, "2", "1")
    assert fwd.primary.status == "found"
    assert rev.primary.status == "unreachable"

    with pytest.raises(UnknownOsmNode):
        calculate_osm_route(graph, "999", "2")


def test_osm_xml_parser_splits_intersections_and_reverses_oneway_minus_one():
    sample_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <osm version="0.6">
      <node id="10" lat="12.9100" lon="77.5050"/>
      <node id="20" lat="12.9110" lon="77.5050"/>
      <node id="30" lat="12.9120" lon="77.5050"/>
      <node id="40" lat="12.9110" lon="77.5060"/>
      <way id="9001">
        <nd ref="10"/><nd ref="20"/><nd ref="30"/>
        <tag k="highway" v="tertiary"/>
        <tag k="name" v="Sample Loop Road"/>
        <tag k="oneway" v="-1"/>
      </way>
      <way id="9002">
        <nd ref="20"/><nd ref="40"/>
        <tag k="highway" v="residential"/>
        <tag k="name" v="Cross Street"/>
      </way>
    </osm>
    """
    full, front = parse_osm_xml(sample_xml, extracted_at_utc="2026-12-14T19:00:00+00:00")
    assert full["metadata"]["way_count"] == 2
    assert len(front["segments"]) == 2
    # Way 9001 shares junction node 20 with Way 9002 and reverses (-1): 30 -> 20 -> 10
    w9001_edges = [e for e in full["graph"]["edges"] if e["osm_way_id"] == 9001]
    assert len(w9001_edges) == 2
    assert (w9001_edges[0]["source_node_id"], w9001_edges[0]["destination_node_id"]) == ("30", "20")
    assert (w9001_edges[1]["source_node_id"], w9001_edges[1]["destination_node_id"]) == ("20", "10")
    assert all(e["oneway"] is True for e in w9001_edges)
