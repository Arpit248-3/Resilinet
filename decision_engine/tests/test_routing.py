from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from decision_engine.interfaces import Road, RouteRequest
from decision_engine.routing import (
    NodeLocation,
    RoadInfo,
    RouteOptions,
    UnknownEndpoint,
    calculate_route,
    plan_route,
)

NOW = datetime(2026, 12, 14, 10, tzinfo=UTC)
A, B, C, D = (UUID(int=i) for i in range(1, 5))
DIRECT = Road(UUID(int=11), A, C, 100, .95, False)
FIRST = Road(UUID(int=12), A, B, 90, .1, False)
LAST = Road(UUID(int=13), B, C, 80, .2, False)
REQUEST = RouteRequest(A, C, (A, B, C, D), (DIRECT, FIRST, LAST), NOW)


def test_cost_can_favor_longer_path_with_alternative():
    review = plan_route(REQUEST)
    assert review.primary.node_ids == (A, B, C)
    assert review.primary.route.road_ids == (FIRST.id, LAST.id)
    assert review.primary.route.distance_m == 170
    assert review.primary.weighted_cost == pytest.approx(220)
    assert review.alternative.route.road_ids == (DIRECT.id,)
    assert review.alternative.weighted_cost == 290
    assert review.primary.geometry is None
    assert review.primary.route == calculate_route(REQUEST)


def test_conditions_geometry_and_warnings():
    points = tuple(NodeLocation(n, 12 + i, 77) for i, n in enumerate((C, A, B)))
    metadata = (RoadInfo(FIRST.id, NOW - timedelta(hours=6)), RoadInfo(DIRECT.id, NOW))
    review = plan_route(REQUEST, options=RouteOptions(points, metadata))
    assert review.primary.geometry == (points[1], points[2], points[0])
    assert any("stale" in w for w in review.primary.warnings)
    assert any("age unknown" in w for w in review.primary.warnings)
    assert not any("age unknown" in w for w in review.alternative.warnings)


def test_parallel_edges_and_deterministic_tie_break():
    twin = replace(DIRECT, id=UUID(int=99))
    for edges in ((DIRECT, twin), (twin, DIRECT)):
        result = plan_route(replace(REQUEST, roads=edges))
        assert result.primary.route.road_ids == (DIRECT.id,)
        assert result.alternative.route.road_ids == (twin.id,)


def test_road_closure_and_no_eligible_path():
    road = replace(FIRST, blocked=True)
    one = replace(REQUEST, roads=(road, LAST, DIRECT))
    result = plan_route(one)
    assert result.primary.route.road_ids == (DIRECT.id,)
    assert result.alternative is None and result.excluded[0].road_id == FIRST.id
    both = replace(one, roads=(road, replace(DIRECT, blocked=True), LAST))
    result = plan_route(both)
    assert result.primary.route.status == "unreachable"
    assert result.primary.route.distance_m is None and not result.primary.route.road_ids
    assert result.primary.node_ids == () and result.primary.geometry is None
    assert len(result.excluded) == 2


def test_vehicle_constraints_fail_closed_for_declared_limit():
    opts = RouteOptions(road_info=(RoadInfo(FIRST.id, mass_limit_kg=1500),), max_hazard=.8)
    assert plan_route(REQUEST, options=opts).primary.route.status == "unreachable"
    assert plan_route(REQUEST, options=replace(opts, vehicle_mass_kg=1501)).primary.route.status == "unreachable"
    result = plan_route(REQUEST, options=replace(opts, vehicle_mass_kg=1500))
    assert result.primary.route.status == "found"
    assert result.excluded[0].road_id == DIRECT.id


def test_directed_zero_length_and_unknown_endpoints():
    assert calculate_route(replace(REQUEST, from_node_id=C, to_node_id=A)).status == "unreachable"
    assert calculate_route(replace(REQUEST, to_node_id=D)).status == "unreachable"
    same = plan_route(replace(REQUEST, to_node_id=A))
    assert same.primary.route.road_ids == () and same.primary.route.distance_m == 0
    assert same.primary.node_ids == (A,) and same.alternative is None
    with pytest.raises(UnknownEndpoint):
        calculate_route(replace(REQUEST, from_node_id=UUID(int=32)))


@pytest.mark.parametrize("bad", [
    replace(REQUEST, roads=(DIRECT, DIRECT)),
    replace(REQUEST, roads=(replace(DIRECT, distance_m=0),)),
    replace(REQUEST, roads=(replace(DIRECT, hazard_severity=-1),)),
    replace(REQUEST, roads=(replace(DIRECT, blocked=1),)),
    replace(REQUEST, node_ids=(A, C)),
    replace(REQUEST, as_of=NOW.replace(tzinfo=None)),
])
def test_malformed_graph(bad):
    with pytest.raises(ValueError):
        plan_route(bad)


def test_invalid_condition_metadata():
    with pytest.raises(ValueError, match="cutoff"):
        plan_route(REQUEST, options=RouteOptions(road_info=(RoadInfo(FIRST.id, NOW + timedelta(seconds=2)),)))
    with pytest.raises(ValueError, match="coordinate"):
        plan_route(REQUEST, options=RouteOptions(locations=(NodeLocation(A, 200, 40),)))
