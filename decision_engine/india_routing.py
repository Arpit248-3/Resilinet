"""NetworkX routing over real OpenStreetMap Indian road-network geometry.

Reads the locally bundled South Bengaluru OSM extract
(``datasets/bengaluru_osm_corridor.json``) into a directed MultiDiGraph,
preserves ``oneway`` constraints and ODbL provenance, validates WGS84 coordinate
bounds/ordering, excludes simulated closed OSM ways, and computes shortest
primary + alternative detour routes with polylines.

Notice: Disaster closures and hazard penalties applied during simulation or
training exercises are synthetic; road geometry is real OSM street data (ODbL).
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import networkx as nx

DEFAULT_BENGALURU_DATASET = (
    Path(__file__).resolve().parent.parent / "datasets" / "bengaluru_osm_corridor.json"
)
HAZARD_PENALTY_WEIGHT = 2.0


class UnknownOsmNode(ValueError):
    """Raised when an origin or destination OSM node ID is absent from the graph."""


class CoordinateValidationError(ValueError):
    """Raised when geographic coordinates are invalid or swapped."""


@dataclass(frozen=True)
class OsmNode:
    node_id: str
    osm_node_id: int
    latitude: float
    longitude: float


@dataclass(frozen=True)
class OsmEdge:
    edge_id: str
    osm_way_id: int
    road_name: str
    highway: str
    source_node_id: str
    destination_node_id: str
    oneway: bool
    distance_m: float
    polyline: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class ExcludedOsmWay:
    osm_way_id: int
    road_name: str
    reason: str


@dataclass(frozen=True)
class OsmPathDetails:
    status: str  # "found" | "unreachable"
    origin_node_id: str
    destination_node_id: str
    node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    osm_way_ids: tuple[int, ...]
    road_names: tuple[str, ...]
    distance_m: float | None
    weighted_cost: float | None
    polyline: tuple[tuple[float, float], ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class OsmRouteReview:
    region: str
    attribution: str
    license: str
    data_disclaimer: str
    primary: OsmPathDetails
    alternative: OsmPathDetails | None
    excluded: tuple[ExcludedOsmWay, ...]


@dataclass(frozen=True)
class OsmCorridorGraph:
    metadata: dict
    nodes: dict[str, OsmNode]
    edges: tuple[OsmEdge, ...]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate WGS84 great-circle distance in metres."""
    validate_wgs84(lat1, lon1)
    validate_wgs84(lat2, lon2)
    earth_radius_m = 6_371_000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def validate_wgs84(latitude: float, longitude: float, *, india_bounds: bool = False) -> None:
    """Validate finite WGS84 coordinates and optionally enforce Indian corridor range.

    Catches common lat/lon order mix-ups in India (e.g. passing longitude ~77.5 as
    latitude or latitude ~12.9 as longitude when ``india_bounds=True``).
    """
    if (
        type(latitude) not in (int, float)
        or type(longitude) not in (int, float)
        or isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not math.isfinite(latitude)
        or not math.isfinite(longitude)
    ):
        raise CoordinateValidationError("Coordinates must be finite numbers")
    if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
        raise CoordinateValidationError(
            f"Coordinates out of WGS84 range: ({latitude}, {longitude})"
        )
    if india_bounds:
        # Mainland India spans roughly 6.0N..37.6N and 68.0E..97.5E.
        # Swapping Bengaluru (~12.9N, ~77.5E) puts latitude > 37.6 and longitude < 68.
        if not (6.0 <= latitude <= 37.6) or not (68.0 <= longitude <= 97.5):
            raise CoordinateValidationError(
                f"Coordinates outside India bounds (check lat/lon order): "
                f"({latitude}, {longitude})"
            )


def load_bengaluru_graph(dataset_path: Path | None = None) -> OsmCorridorGraph:
    """Load and validate the bundled South Bengaluru OSM road-network JSON."""
    path = dataset_path or DEFAULT_BENGALURU_DATASET
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or "graph" not in payload or "metadata" not in payload:
        raise ValueError("Invalid OSM corridor dataset schema")

    nodes: dict[str, OsmNode] = {}
    for item in payload["graph"]["nodes"]:
        lat = float(item["latitude"])
        lon = float(item["longitude"])
        validate_wgs84(lat, lon, india_bounds=True)
        nid = str(item["node_id"])
        nodes[nid] = OsmNode(
            node_id=nid,
            osm_node_id=int(item["osm_node_id"]),
            latitude=lat,
            longitude=lon,
        )

    edges: list[OsmEdge] = []
    for raw in payload["graph"]["edges"]:
        src = str(raw["source_node_id"])
        dst = str(raw["destination_node_id"])
        if src not in nodes or dst not in nodes:
            raise ValueError(f"Edge {raw.get('edge_id')} references missing node")
        polyline = tuple((float(pt[0]), float(pt[1])) for pt in raw["polyline"])
        if len(polyline) < 2:
            raise ValueError(f"Edge {raw.get('edge_id')} has insufficient polyline vertices")
        for lat, lon in polyline:
            validate_wgs84(lat, lon, india_bounds=True)
        dist = float(raw["distance_m"])
        if dist <= 0:
            raise ValueError(f"Edge {raw.get('edge_id')} distance must be positive")
        edges.append(
            OsmEdge(
                edge_id=str(raw["edge_id"]),
                osm_way_id=int(raw["osm_way_id"]),
                road_name=str(raw["road_name"]),
                highway=str(raw["highway"]),
                source_node_id=src,
                destination_node_id=dst,
                oneway=bool(raw["oneway"]),
                distance_m=dist,
                polyline=polyline,
            )
        )

    return OsmCorridorGraph(metadata=payload["metadata"], nodes=nodes, edges=tuple(edges))


def _build_nx_graph(
    corridor: OsmCorridorGraph,
    blocked_ways: set[int],
    blocked_edges: set[str],
    penalties: dict[int, float],
) -> tuple[nx.MultiDiGraph, tuple[ExcludedOsmWay, ...]]:
    g = nx.MultiDiGraph()
    for nid in corridor.nodes:
        g.add_node(nid)

    excluded_by_way: dict[int, ExcludedOsmWay] = {}

    for edge in corridor.edges:
        if edge.osm_way_id in blocked_ways or edge.edge_id in blocked_edges:
            if edge.osm_way_id not in excluded_by_way:
                excluded_by_way[edge.osm_way_id] = ExcludedOsmWay(
                    osm_way_id=edge.osm_way_id,
                    road_name=edge.road_name,
                    reason="Simulated disaster road closure",
                )
            continue
        penalty = max(0.0, min(1.0, penalties.get(edge.osm_way_id, 0.0)))
        weight = edge.distance_m * (1.0 + HAZARD_PENALTY_WEIGHT * penalty)

        g.add_edge(
            edge.source_node_id,
            edge.destination_node_id,
            key=edge.edge_id,
            edge=edge,
            reversed_geom=False,
            weight=weight,
        )
        if not edge.oneway:
            g.add_edge(
                edge.destination_node_id,
                edge.source_node_id,
                key=f"{edge.edge_id}:rev",
                edge=edge,
                reversed_geom=True,
                weight=weight,
            )

    excluded = tuple(sorted(excluded_by_way.values(), key=lambda x: x.osm_way_id))
    return g, excluded


def _extract_path(
    g: nx.MultiDiGraph,
    corridor: OsmCorridorGraph,
    origin_node_id: str,
    dest_node_id: str,
) -> OsmPathDetails:
    if origin_node_id == dest_node_id:
        pt = corridor.nodes[origin_node_id]
        return OsmPathDetails(
            status="found",
            origin_node_id=origin_node_id,
            destination_node_id=dest_node_id,
            node_ids=(origin_node_id,),
            edge_ids=(),
            osm_way_ids=(),
            road_names=(),
            distance_m=0.0,
            weighted_cost=0.0,
            polyline=((pt.latitude, pt.longitude),),
            warnings=(),
        )

    try:
        node_path = nx.shortest_path(g, origin_node_id, dest_node_id, weight="weight")
    except nx.NetworkXNoPath:
        return OsmPathDetails(
            status="unreachable",
            origin_node_id=origin_node_id,
            destination_node_id=dest_node_id,
            node_ids=(),
            edge_ids=(),
            osm_way_ids=(),
            road_names=(),
            distance_m=None,
            weighted_cost=None,
            polyline=(),
            warnings=("No passable street path under active disaster closures.",),
        )

    edge_ids: list[str] = []
    way_ids: list[int] = []
    road_names: list[str] = []
    poly: list[tuple[float, float]] = []
    total_dist = 0.0
    total_cost = 0.0

    for u, v in zip(node_path[:-1], node_path[1:], strict=True):
        parallel = g.get_edge_data(u, v)
        best_key, best_data = min(
            parallel.items(),
            key=lambda kv: (kv[1]["weight"], kv[0]),
        )
        edge: OsmEdge = best_data["edge"]
        edge_ids.append(edge.edge_id)
        if edge.osm_way_id not in way_ids:
            way_ids.append(edge.osm_way_id)
        if not road_names or road_names[-1] != edge.road_name:
            road_names.append(edge.road_name)
        total_dist += edge.distance_m
        total_cost += float(best_data["weight"])
        pts = list(reversed(edge.polyline)) if best_data["reversed_geom"] else list(edge.polyline)
        if poly and poly[-1] == pts[0]:
            poly.extend(pts[1:])
        else:
            poly.extend(pts)

    return OsmPathDetails(
        status="found",
        origin_node_id=origin_node_id,
        destination_node_id=dest_node_id,
        node_ids=tuple(node_path),
        edge_ids=tuple(edge_ids),
        osm_way_ids=tuple(way_ids),
        road_names=tuple(road_names),
        distance_m=round(total_dist, 1),
        weighted_cost=round(total_cost, 1),
        polyline=tuple(poly),
        warnings=(),
    )


def calculate_osm_route(
    corridor: OsmCorridorGraph,
    origin_node_id: str,
    dest_node_id: str,
    *,
    blocked_way_ids: Iterable[int] = (),
    blocked_edge_ids: Iterable[str] = (),
    hazard_penalties: dict[int, float] | None = None,
) -> OsmRouteReview:
    """Compute shortest hazard-aware route and alternative detour over Bengaluru OSM streets."""
    if origin_node_id not in corridor.nodes:
        raise UnknownOsmNode(f"Unknown origin node ID: {origin_node_id}")
    if dest_node_id not in corridor.nodes:
        raise UnknownOsmNode(f"Unknown destination node ID: {dest_node_id}")

    blocked_ways = {int(w) for w in blocked_way_ids}
    blocked_edges = {str(e) for e in blocked_edge_ids}
    penalties = dict(hazard_penalties or {})

    g, excluded = _build_nx_graph(corridor, blocked_ways, blocked_edges, penalties)
    primary = _extract_path(g, corridor, origin_node_id, dest_node_id)

    alternative: OsmPathDetails | None = None
    if primary.status == "found" and primary.edge_ids:
        # Compute best distinct detour by removing one primary edge at a time and
        # choosing the lowest-cost valid alternate path.
        candidates: list[OsmPathDetails] = []
        for cut_edge_id in primary.edge_ids:
            cut_set = set(blocked_edges)
            cut_set.add(cut_edge_id)
            alt_g, _ = _build_nx_graph(corridor, blocked_ways, cut_set, penalties)
            cand = _extract_path(alt_g, corridor, origin_node_id, dest_node_id)
            if cand.status == "found" and cand.edge_ids != primary.edge_ids:
                candidates.append(cand)
        if candidates:
            alternative = min(
                candidates,
                key=lambda c: (
                    c.weighted_cost if c.weighted_cost is not None else float("inf"),
                    c.distance_m if c.distance_m is not None else float("inf"),
                    c.edge_ids,
                ),
            )

    return OsmRouteReview(
        region=str(corridor.metadata.get("region", "")),
        attribution=str(corridor.metadata.get("attribution", "")),
        license=str(corridor.metadata.get("license", "")),
        data_disclaimer=(
            "Real OpenStreetMap street geometry (ODbL); simulated disaster closures "
            "and exercise hazards are non-operational training fixtures."
        ),
        primary=primary,
        alternative=alternative,
        excluded=excluded,
    )
