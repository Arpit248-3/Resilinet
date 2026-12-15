"""HTTP routes for road graph management, hazard observations/decisions, and safe routing."""

import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from backend import hazards_ops, routing_ops
from backend.hazards_ops import (
    HazardDecisionRequest,
    HazardDecisionResult,
    HazardObservationRequest,
    HazardObservationResult,
    HazardSummaryView,
    RoadEdgeUpsertRequest,
    RoadNodeUpsertRequest,
)
from backend.persistence.v7 import road_edges, road_graphs, road_nodes
from backend.persistence.v9 import road_edge_geometries
from backend.requests import Changed
from backend.router import errors
from backend.routing_ops import (
    AssignmentRouteView,
    RouteAckRequest,
    RouteCalculateRequest,
    RouteTargetRequest,
)
from backend.security import Required, authorize, reading

router = APIRouter(responses=errors)
BASE = "/api/disasters/{disaster_id}"


@router.put(BASE + "/roads/nodes/{node_id}")
def upsert_road_node(
    disaster_id: UUID,
    node_id: UUID,
    item: RoadNodeUpsertRequest,
    identity: Required,
    request: Request,
) -> Changed:
    return hazards_ops.upsert_road_node(
        request.app.state.engine,
        str(disaster_id),
        node_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.put(BASE + "/roads/edges/{road_id}")
def upsert_road_edge(
    disaster_id: UUID,
    road_id: UUID,
    item: RoadEdgeUpsertRequest,
    identity: Required,
    request: Request,
) -> Changed:
    return hazards_ops.upsert_road_edge(
        request.app.state.engine,
        str(disaster_id),
        road_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.get(BASE + "/roads/graph")
def get_road_graph(disaster_id: UUID, identity: Required, request: Request) -> dict[str, Any]:
    scope = str(disaster_id)
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "volunteer", "coordinator")
        header = s.execute(select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)).first()
        nodes = s.execute(
            select(road_nodes).filter_by(disaster_id=scope).order_by(road_nodes.c.node_id)
        ).all()
        edges = s.execute(
            select(road_edges).filter_by(disaster_id=scope).order_by(road_edges.c.road_id)
        ).all()
        edge_geoms = {
            g.road_id: g
            for g in s.execute(select(road_edge_geometries).filter_by(disaster_id=scope)).all()
        }
        return {
            "schema_version": 1,
            "disaster_id": scope,
            "graph_version": header.graph_version if header else 0,
            "hazard_version": header.hazard_version if header else 0,
            "simulation_mode": bool(header.simulation_mode) if header else False,
            "scenario_id": header.scenario_id if header else None,
            "nodes": [
                {
                    "node_id": n.node_id,
                    "zone_id": n.zone_id,
                    "name": n.name,
                    "kind": n.kind,
                    "latitude": n.latitude,
                    "longitude": n.longitude,
                    "version": n.version,
                }
                for n in nodes
            ],
            "edges": [
                {
                    "road_id": e.road_id,
                    "source_node_id": e.source_node_id,
                    "destination_node_id": e.destination_node_id,
                    "distance_m": e.distance_m,
                    "baseline_hazard_severity": e.baseline_hazard_severity,
                    "mass_limit_kg": e.mass_limit_kg,
                    "version": e.version,
                    "way_id": edge_geoms[e.road_id].way_id if e.road_id in edge_geoms else None,
                    "road_name": edge_geoms[e.road_id].road_name
                    if e.road_id in edge_geoms
                    else None,
                    "polyline": (
                        json.loads(edge_geoms[e.road_id].polyline_json)
                        if e.road_id in edge_geoms and edge_geoms[e.road_id].polyline_json
                        else None
                    ),
                    "geometry_status": (
                        "polyline"
                        if e.road_id in edge_geoms and edge_geoms[e.road_id].polyline_json
                        else "straight_endpoints"
                    ),
                }
                for e in edges
            ],
        }


@router.get("/api/roads/nearest")
@router.get(BASE + "/roads/nearest")
def nearest_roads(
    disaster_id: UUID,
    latitude: Annotated[float, Query()],
    longitude: Annotated[float, Query()],
    identity: Required,
    request: Request,
    max_distance_m: Annotated[float, Query(ge=0.0, le=500000.0)] = 5000.0,
    accuracy_m: Annotated[float | None, Query(ge=0, le=1000000)] = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> dict[str, Any]:
    return hazards_ops.nearest_road_nodes(
        request.app.state.engine,
        str(disaster_id),
        identity,
        latitude=latitude,
        longitude=longitude,
        max_distance_m=max_distance_m,
        accuracy_m=accuracy_m,
        limit=limit,
    )


@router.post("/api/hazards")
@router.post(BASE + "/hazards/observations")
def submit_hazard_observation(
    disaster_id: UUID,
    item: HazardObservationRequest,
    identity: Required,
    request: Request,
) -> HazardObservationResult:
    return hazards_ops.submit_hazard_observation(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.get("/api/hazards")
@router.get(BASE + "/hazards")
def list_hazards(
    disaster_id: UUID, identity: Required, request: Request
) -> list[HazardSummaryView]:
    return hazards_ops.list_hazards(request.app.state.engine, str(disaster_id), identity)


@router.post(BASE + "/hazards/{hazard_id}/decision")
def decide_hazard(
    disaster_id: UUID,
    hazard_id: UUID,
    item: HazardDecisionRequest,
    identity: Required,
    request: Request,
) -> HazardDecisionResult:
    return hazards_ops.decide_hazard(
        request.app.state.engine,
        str(disaster_id),
        hazard_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/hazards/expire-stale")
def expire_stale_hazards(disaster_id: UUID, identity: Required, request: Request) -> dict[str, Any]:
    return hazards_ops.expire_stale_hazards(
        request.app.state.engine, str(disaster_id), identity, request.state.correlation_id
    )


@router.put(BASE + "/assignments/{assignment_id}/route-target")
def set_assignment_route_target(
    disaster_id: UUID,
    assignment_id: UUID,
    item: RouteTargetRequest,
    identity: Required,
    request: Request,
) -> AssignmentRouteView:
    return routing_ops.set_assignment_route_target(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/api/routes")
@router.post(BASE + "/assignments/{assignment_id}/route/calculate")
def calculate_assignment_route(
    disaster_id: UUID,
    assignment_id: UUID,
    item: RouteCalculateRequest,
    identity: Required,
    request: Request,
) -> AssignmentRouteView:
    runner = request.app.state.engine_runner
    return routing_ops.calculate_assignment_route(
        request.app.state.engine,
        request.app.state.settings,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
        runner=runner,
    )


@router.post(BASE + "/routes/recalculate")
def recalculate_pending_routes(
    disaster_id: UUID, identity: Required, request: Request
) -> dict[str, Any]:
    runner = request.app.state.engine_runner
    return routing_ops.recalculate_pending_routes(
        request.app.state.engine,
        request.app.state.settings,
        str(disaster_id),
        identity,
        request.state.correlation_id,
        runner=runner,
    )


@router.get("/api/routes/{assignment_id}")
@router.get(BASE + "/assignments/{assignment_id}/route")
def get_assignment_route(
    disaster_id: UUID, assignment_id: UUID, identity: Required, request: Request
) -> AssignmentRouteView:
    return routing_ops.get_assignment_route(
        request.app.state.engine, str(disaster_id), assignment_id, identity
    )


@router.post(BASE + "/assignments/{assignment_id}/route/ack")
def acknowledge_assignment_route(
    disaster_id: UUID,
    assignment_id: UUID,
    item: RouteAckRequest,
    identity: Required,
    request: Request,
) -> AssignmentRouteView:
    return routing_ops.acknowledge_assignment_route(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )
