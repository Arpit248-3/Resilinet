"""NetworkX routing over a directed, caller-projected road snapshot."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import islice
from uuid import UUID

import networkx as nx

from ._validation import count, identifier, ratio, utc
from .interfaces import Road, Route, RouteRequest

STALE_AFTER = timedelta(hours=6)
HAZARD_WEIGHT = 2


class UnknownEndpoint(ValueError):
    """The adapter maps missing scoped endpoints to 404."""


@dataclass(frozen=True)
class NodeLocation:
    node_id: UUID
    latitude: float
    longitude: float


@dataclass(frozen=True)
class RoadInfo:
    road_id: UUID
    observed_at: datetime | None = None
    mass_limit_kg: int | None = None


@dataclass(frozen=True)
class RouteOptions:
    locations: tuple[NodeLocation, ...] = ()
    road_info: tuple[RoadInfo, ...] = ()
    vehicle_mass_kg: int | None = None
    max_hazard: float | None = None


@dataclass(frozen=True)
class Exclusion:
    road_id: UUID
    reason: str


@dataclass(frozen=True)
class PathDetails:
    route: Route
    node_ids: tuple[UUID, ...]
    geometry: tuple[NodeLocation, ...] | None
    weighted_cost: float | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class RouteReview:
    as_of: datetime
    primary: PathDetails
    alternative: PathDetails | None
    excluded: tuple[Exclusion, ...]


def _validate(request: RouteRequest, options: RouteOptions):
    utc(request.as_of)
    nodes = set(request.node_ids)
    if len(nodes) != len(request.node_ids):
        raise ValueError("Duplicate node ID")
    for node in nodes:
        identifier(node)
    if request.from_node_id not in nodes or request.to_node_id not in nodes:
        raise UnknownEndpoint("Unknown route endpoint")
    roads = set()
    for road in request.roads:
        identifier(road.id)
        if road.id in roads:
            raise ValueError("Duplicate road ID")
        roads.add(road.id)
        if (road.source_node_id not in nodes or road.destination_node_id not in nodes
                or road.source_node_id == road.destination_node_id):
            raise ValueError("Invalid road endpoints")
        count("distance_m", road.distance_m, positive=True)
        if (road.distance_m is None or type(road.blocked) is not bool
                or ratio("hazard", road.hazard_severity) is None):
            raise ValueError("Invalid road attributes")
    count("vehicle mass", options.vehicle_mass_kg, positive=True)
    ratio("max hazard", options.max_hazard)
    locations = {}
    for point in options.locations:
        if point.node_id not in nodes or point.node_id in locations:
            raise ValueError("Unknown or duplicate location")
        for value, limit in ((point.latitude, 90), (point.longitude, 180)):
            if type(value) not in (float, int) or not -limit <= value <= limit:
                raise ValueError("Invalid coordinate")
        locations[point.node_id] = point
    info = {}
    for row in options.road_info:
        if row.road_id not in roads or row.road_id in info:
            raise ValueError("Unknown or duplicate road metadata")
        count("road mass limit", row.mass_limit_kg, positive=True)
        if row.observed_at is not None:
            utc(row.observed_at)
            if row.observed_at > request.as_of:
                raise ValueError("Condition observed after route cutoff")
        info[row.road_id] = row
    return locations, info


def _exclusion(road: Road, info: RoadInfo, options: RouteOptions) -> str | None:
    if road.blocked:
        return "Reported closure"
    if options.max_hazard is not None and road.hazard_severity > options.max_hazard:
        return "Above permitted hazard threshold"
    if info.mass_limit_kg is not None:
        if options.vehicle_mass_kg is None:
            return "Vehicle mass unknown for a restricted road"
        if options.vehicle_mass_kg > info.mass_limit_kg:
            return "Vehicle exceeds road mass limit"
    return None


def _cost(road: Road) -> float:
    return road.distance_m * (1 + HAZARD_WEIGHT * road.hazard_severity)


def plan_route(request: RouteRequest, *, options: RouteOptions = RouteOptions()) -> RouteReview:
    """Return the two lowest-cost distinct simple paths, if present."""
    locations, info = _validate(request, options)
    graph = nx.DiGraph()
    graph.add_nodes_from(request.node_ids)
    excluded = []
    for road in sorted(request.roads, key=lambda r: r.id):
        reason = _exclusion(road, info.get(road.id, RoadInfo(road.id)), options)
        if reason:
            excluded.append(Exclusion(road.id, reason))
            continue
        # An intermediate road vertex keeps parallel directed edges distinguishable
        # in shortest_simple_paths, which needs a simple graph.
        graph.add_edge(road.source_node_id, road, weight=_cost(road))
        graph.add_edge(road, road.destination_node_id, weight=0)

    start, end = request.from_node_id, request.to_node_id
    notice = "Synthetic snapshot only. Confirm current access and conditions before travel."
    try:
        paths = list(islice(nx.shortest_simple_paths(graph, start, end, weight="weight"), 2))
    except nx.NetworkXNoPath:
        paths = []
    if not paths:
        route = Route("unreachable", (), None,
                      (f"No eligible directed path. {len(excluded)} roads excluded.", notice))
        return RouteReview(request.as_of, PathDetails(route, (), None, None, (notice,)),
                           None, tuple(excluded))

    def describe(path: list, rank: int) -> PathDetails:
        nodes = tuple(path[::2])
        edges = path[1::2]
        distance = sum(r.distance_m for r in edges)
        cost = sum((_cost(r) for r in edges), 0.0)
        warnings = [notice]
        geometry = None
        if all(node in locations for node in nodes):
            geometry = tuple(locations[node] for node in nodes)
        else:
            warnings.append("Node coordinates incomplete. No geometry returned.")
        for edge in edges:
            metadata = info.get(edge.id, RoadInfo(edge.id))
            if metadata.observed_at is None:
                warnings.append(f"Road {edge.id} condition age unknown.")
            elif request.as_of - metadata.observed_at >= STALE_AFTER:
                warnings.append(f"Road {edge.id} condition stale since {metadata.observed_at.isoformat()}.")
            if options.vehicle_mass_kg is not None and metadata.mass_limit_kg is None:
                warnings.append(f"Road {edge.id} mass limit unknown.")
        reasons = (
            f"Path {rank} by distance weighted with 1 + {HAZARD_WEIGHT} times hazard severity.",
            f"{distance} m, simulated cost {cost:.2f}. Excluded {len(excluded)} road segments.",
            *warnings,
        )
        route = Route("found", tuple(r.id for r in edges), distance, reasons)
        return PathDetails(route, nodes, geometry, cost, tuple(warnings))

    return RouteReview(request.as_of, describe(paths[0], 1),
                       describe(paths[1], 2) if len(paths) > 1 else None, tuple(excluded))


def calculate_route(request: RouteRequest) -> Route:
    return plan_route(request).primary.route
