"""Versioned road graph management, hazard ingestion, state machine, and route invalidation."""

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, StrictBool, StrictFloat, StrictInt, field_validator, model_validator
from sqlalchemy import select, update

from backend.canonical import canonical_json
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v2 import hazards as v2_hazards
from backend.persistence.v2 import observations as v2_observations
from backend.persistence.v2 import zones
from backend.persistence.v3 import commands
from backend.persistence.v7 import (
    assignment_route_states,
    authoritative_hazards,
    hazard_reports,
    hazard_state_history,
    road_edges,
    road_graphs,
    road_nodes,
    route_recalculation_jobs,
)
from backend.persistence.v9 import road_edge_geometries
from backend.requests import Command
from backend.schemas import V1, AwareDatetime, ClientTime, Model
from backend.security import authorize, reading
from backend.service import trace

TravelMode = Literal["walking", "motorcycle", "car", "truck"]
AllBlockedMode = Literal["walking", "motorcycle", "car", "truck", "all"]
HazardType = Literal["flooding", "landslide", "bridge_collapse", "debris", "power_line", "other"]
OperationalHazardState = Literal[
    "unverified",
    "under_review",
    "temporarily_restricted",
    "confirmed_blocked",
    "confirmed_restricted",
    "cleared",
    "stale_unknown",
]
NodeKind = Literal["village", "depot", "shelter", "junction", "warehouse", "incident"]

DEFAULT_ALLOWED_MODES: tuple[TravelMode, ...] = ("walking", "motorcycle", "car", "truck")
LIFE_THREATENING_TYPES = frozenset({"bridge_collapse", "flooding", "landslide"})


class GeoJSONPoint(Model):
    type: Literal["Point"]
    coordinates: tuple[int | float, int | float]

    @field_validator("coordinates")
    @classmethod
    def check_order(cls, coords):
        lon, lat = coords
        for val in (lon, lat):
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                raise ValueError("Non-finite coordinate")
        # Catch common [lat, lon] swap when second element is outside valid latitude [-90, 90].
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            raise ValueError("GeoJSON coordinates must be [longitude, latitude] within bounds")
        return (float(lon), float(lat))


class CoordinateEnvelope(Model):
    latitude: float | None = Field(default=None, strict=True, ge=-90, le=90)
    longitude: float | None = Field(default=None, strict=True, ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, strict=True, ge=0, le=1000000)
    source: Literal["gps", "manual", "network", "unknown"] = "unknown"
    geojson: GeoJSONPoint | None = None

    @model_validator(mode="after")
    def validate_coords(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must both be provided or both omitted")
        if self.geojson is not None:
            glon, glat = self.geojson.coordinates
            if self.latitude is not None and (
                abs(self.latitude - glat) > 1e-6 or abs(self.longitude - glon) > 1e-6
            ):
                raise ValueError("geojson [lon, lat] disagrees with latitude/longitude fields")
        return self

    def resolved_lat_lon(self) -> tuple[float | None, float | None]:
        """Return canonical (latitude, longitude), swapping GeoJSON [lon, lat] when provided."""
        if self.geojson is not None:
            lon, lat = self.geojson.coordinates
            return float(lat), float(lon)
        return (
            float(self.latitude) if self.latitude is not None else None,
            float(self.longitude) if self.longitude is not None else None,
        )


class RoadNodeUpsertRequest(Command):
    expected_version: StrictInt = Field(ge=0, le=2147483647)
    name: str = Field(min_length=1, max_length=128)
    kind: NodeKind
    zone_id: UUID | None = None
    location: CoordinateEnvelope | None = None
    simulation_mode: StrictBool = False
    scenario_id: str | None = Field(default=None, min_length=1, max_length=64)


class PolylineVertex(Model):
    latitude: StrictFloat | StrictInt = Field(ge=-90, le=90)
    longitude: StrictFloat | StrictInt = Field(ge=-180, le=180)

    @model_validator(mode="after")
    def validate_finite(self):
        if any(
            isinstance(x, bool) or not math.isfinite(float(x))
            for x in (self.latitude, self.longitude)
        ):
            raise ValueError("Non-finite coordinate")
        return self


class RoadEdgeUpsertRequest(Command):
    expected_version: StrictInt = Field(ge=0, le=2147483647)
    source_node_id: UUID
    destination_node_id: UUID
    distance_m: StrictInt = Field(ge=1, le=10_000_000)
    baseline_hazard_severity: StrictFloat | StrictInt = Field(default=0.0, ge=0.0, le=1.0)
    allowed_modes: tuple[TravelMode, ...] = Field(default=DEFAULT_ALLOWED_MODES, min_length=1)
    mass_limit_kg: StrictInt | None = Field(default=None, ge=1, le=1_000_000)
    simulation_mode: StrictBool = False
    scenario_id: str | None = Field(default=None, min_length=1, max_length=64)
    polyline: list[PolylineVertex] | None = Field(default=None, min_length=2, max_length=200)
    way_id: str | None = Field(default=None, min_length=1, max_length=64)
    road_name: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_endpoints(self):
        if self.source_node_id == self.destination_node_id:
            raise ValueError("source_node_id and destination_node_id must differ")
        if any(
            isinstance(x, bool) or not math.isfinite(float(x))
            for x in (self.baseline_hazard_severity,)
        ):
            raise ValueError("Non-finite severity")
        return self


class HazardObservationRequest(V1):
    event_id: UUID
    hazard_id: UUID | None = None
    road_id: UUID | None = None
    zone_id: UUID | None = None
    hazard_type: HazardType
    reported_severity: StrictFloat | StrictInt = Field(ge=0.0, le=1.0)
    affected_modes: tuple[AllBlockedMode, ...] = Field(default=())
    location: CoordinateEnvelope | None = None
    observed_at: ClientTime
    evidence_refs: tuple[str, ...] = Field(default=(), max_length=20)
    description: str = Field(min_length=3, max_length=1000)
    simulation_mode: StrictBool = False
    scenario_id: str | None = Field(default=None, min_length=1, max_length=64)


class HazardDecisionRequest(Command):
    decision: OperationalHazardState
    effective_severity: StrictFloat | StrictInt = Field(ge=0.0, le=1.0)
    blocked_modes: tuple[AllBlockedMode, ...] = Field(default=())
    mass_limit_override_kg: StrictInt | None = Field(default=None, ge=1, le=1_000_000)
    review_deadline_hours: StrictInt | None = Field(default=None, ge=1, le=168)
    staleness_hours: StrictInt = Field(default=6, ge=1, le=168)
    source_event_ids: tuple[UUID, ...] = Field(default=(), max_length=50)
    reason: str = Field(min_length=3, max_length=500)


class HazardObservationResult(V1):
    event_id: UUID
    hazard_id: UUID
    verification_status: str
    operational_state: OperationalHazardState
    precautionary: bool
    conflict_flag: bool
    hazard_version: int
    graph_version: int
    invalidated_routes: int


class HazardDecisionResult(V1):
    hazard_id: UUID
    operational_state: OperationalHazardState
    version: int
    hazard_version: int
    invalidated_routes: int
    conflict_flag: bool


class HazardSummaryView(Model):
    hazard_id: UUID
    road_id: UUID | None
    zone_id: UUID | None
    hazard_type: HazardType
    operational_state: OperationalHazardState
    effective_severity: float
    blocked_modes: list[str]
    mass_limit_override_kg: int | None
    precautionary: bool
    conflict_flag: bool
    stale: bool
    last_observed_at: AwareDatetime | None
    last_verified_at: AwareDatetime | None
    review_deadline_at: AwareDatetime | None
    version: int
    simulation_mode: bool
    scenario_id: str | None
    reason: str
    observation_count: int


def _ensure_graph_header(s, scope: str, *, simulation_mode: bool, scenario_id: str | None, at: str):
    """Fetch or create disaster road_graphs row and forbid mixing live and simulation data."""
    row = s.execute(select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)).first()
    if row is None:
        s.execute(
            road_graphs.insert().values(
                disaster_id=scope,
                graph_id=scope,
                graph_version=1,
                hazard_version=1,
                simulation_mode=int(simulation_mode),
                scenario_id=scenario_id if simulation_mode else None,
                updated_at=at,
            )
        )
        return s.execute(select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)).first()
    if bool(row.simulation_mode) != bool(simulation_mode):
        raise Problem(409, "simulation_contamination_blocked")
    if simulation_mode and scenario_id and row.scenario_id and row.scenario_id != scenario_id:
        raise Problem(409, "simulation_contamination_blocked")
    return row


def is_hazard_stale(hazard_row, as_of: datetime) -> bool:
    """Return True if verification/observation timestamp exceeded staleness_hours or review_deadline_at."""
    cutoff = as_of.astimezone(UTC)
    if hazard_row.review_deadline_at:
        deadline = datetime.fromisoformat(hazard_row.review_deadline_at).astimezone(UTC)
        if cutoff >= deadline:
            return True
    ref_str = hazard_row.last_verified_at or hazard_row.last_observed_at
    if not ref_str:
        return True
    ref_time = datetime.fromisoformat(ref_str).astimezone(UTC)
    return cutoff - ref_time >= timedelta(hours=hazard_row.staleness_hours)


def invalidate_affected_routes(
    s,
    scope: str,
    *,
    graph_version: int,
    hazard_version: int,
    trigger_kind: Literal["hazard_changed", "graph_changed"],
    reason_code: str,
    at: str,
) -> int:
    """Mark affected active routes stale and enqueue atomic recalculation jobs without redirecting dispatches."""
    route_states = s.execute(
        select(assignment_route_states)
        .filter_by(disaster_id=scope)
        .order_by(assignment_route_states.c.assignment_id)
    ).all()
    # Dispatch uses disaster-wide revisions. A closure may change an alternative
    # and clearance can restore a route whose previous road list was empty.
    affected = [
        r
        for r in route_states
        if r.graph_version != graph_version or r.hazard_version != hazard_version
    ]
    for rs in affected:
        aid = rs.assignment_id
        s.execute(
            update(assignment_route_states)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .values(
                status="stale",
                reason_code=reason_code,
                requires_manual_review=1,
                requires_acknowledgement=1,
                updated_at=at,
            )
        )
        s.execute(
            route_recalculation_jobs.insert().values(
                disaster_id=scope,
                job_id=str(uuid4()),
                assignment_id=aid,
                trigger_kind=trigger_kind,
                trigger_hazard_version=hazard_version,
                trigger_graph_version=graph_version,
                status="pending",
                fence=rs.calc_fence,
                created_at=at,
            )
        )
    return len(affected)


def upsert_road_node(
    engine, scope: str, node_id: UUID, identity, item: RoadNodeUpsertRequest, correlation: UUID
):
    from backend.inventory_ops import _run_idempotent
    from backend.requests import Changed

    nid = str(node_id)

    def apply(s, sc, actor, _req_id):
        at = stamp(now())
        graph = _ensure_graph_header(
            s, sc, simulation_mode=item.simulation_mode, scenario_id=item.scenario_id, at=at
        )
        zid = str(item.zone_id) if item.zone_id else None
        if zid and not s.scalar(select(zones.c.zone_id).filter_by(disaster_id=sc, zone_id=zid)):
            raise Problem(404, "not_found")
        lat, lon = item.location.resolved_lat_lon() if item.location else (None, None)
        acc = item.location.accuracy_m if item.location else None
        existing = s.execute(select(road_nodes).filter_by(disaster_id=sc, node_id=nid)).first()
        if existing:
            if existing.version != item.expected_version:
                raise Problem(409, "stale_version")
            new_ver = existing.version + 1
            s.execute(
                update(road_nodes)
                .filter_by(disaster_id=sc, node_id=nid, version=existing.version)
                .values(
                    zone_id=zid,
                    name=item.name,
                    kind=item.kind,
                    latitude=lat,
                    longitude=lon,
                    accuracy_m=acc,
                    version=new_ver,
                    updated_at=at,
                )
            )
        else:
            if item.expected_version != 0:
                raise Problem(409, "stale_version")
            new_ver = 1
            s.execute(
                road_nodes.insert().values(
                    disaster_id=sc,
                    node_id=nid,
                    zone_id=zid,
                    name=item.name,
                    kind=item.kind,
                    latitude=lat,
                    longitude=lon,
                    accuracy_m=acc,
                    simulation_mode=int(item.simulation_mode),
                    scenario_id=item.scenario_id if item.simulation_mode else None,
                    version=1,
                    updated_at=at,
                )
            )
        new_gv = graph.graph_version + 1
        s.execute(
            update(road_graphs)
            .filter_by(disaster_id=sc, graph_id=sc)
            .values(graph_version=new_gv, updated_at=at)
        )
        invalidate_affected_routes(
            s,
            sc,
            graph_version=new_gv,
            hazard_version=graph.hazard_version,
            trigger_kind="graph_changed",
            reason_code="GRAPH_UPDATED",
            at=at,
        )
        trace(s, sc, "road.node_updated", nid, correlation, actor.user)
        return Changed(schema_version=1, entity_id=node_id, version=new_ver)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        nid,
        "road.node_updated",
        item.request_id,
        item.model_dump(mode="json"),
        Changed,
        apply,
    )


def upsert_road_edge(
    engine, scope: str, road_id: UUID, identity, item: RoadEdgeUpsertRequest, correlation: UUID
):
    from backend.inventory_ops import _run_idempotent
    from backend.requests import Changed

    rid = str(road_id)
    src_id, dst_id = str(item.source_node_id), str(item.destination_node_id)

    def apply(s, sc, actor, _req_id):
        at = stamp(now())
        graph = _ensure_graph_header(
            s, sc, simulation_mode=item.simulation_mode, scenario_id=item.scenario_id, at=at
        )
        for nid in (src_id, dst_id):
            if not s.scalar(select(road_nodes.c.node_id).filter_by(disaster_id=sc, node_id=nid)):
                raise Problem(404, "not_found")
        if item.polyline:
            for node_id, point in ((src_id, item.polyline[0]), (dst_id, item.polyline[-1])):
                node = s.execute(
                    select(road_nodes).filter_by(disaster_id=sc, node_id=node_id)
                ).one()
                if (
                    node.latitude is None
                    or node.longitude is None
                    or _haversine_m(node.latitude, node.longitude, point.latitude, point.longitude)
                    > 15
                ):
                    raise Problem(422, "geometry_endpoint_mismatch")
        modes_json = json.dumps(sorted(set(item.allowed_modes)))
        existing = s.execute(select(road_edges).filter_by(disaster_id=sc, road_id=rid)).first()
        if existing:
            if existing.version != item.expected_version:
                raise Problem(409, "stale_version")
            new_ver = existing.version + 1
            s.execute(
                update(road_edges)
                .filter_by(disaster_id=sc, road_id=rid, version=existing.version)
                .values(
                    source_node_id=src_id,
                    destination_node_id=dst_id,
                    distance_m=item.distance_m,
                    baseline_hazard_severity=float(item.baseline_hazard_severity),
                    allowed_modes_json=modes_json,
                    mass_limit_kg=item.mass_limit_kg,
                    version=new_ver,
                    updated_at=at,
                )
            )
        else:
            if item.expected_version != 0:
                raise Problem(409, "stale_version")
            new_ver = 1
            s.execute(
                road_edges.insert().values(
                    disaster_id=sc,
                    road_id=rid,
                    source_node_id=src_id,
                    destination_node_id=dst_id,
                    distance_m=item.distance_m,
                    baseline_hazard_severity=float(item.baseline_hazard_severity),
                    allowed_modes_json=modes_json,
                    mass_limit_kg=item.mass_limit_kg,
                    simulation_mode=int(item.simulation_mode),
                    scenario_id=item.scenario_id if item.simulation_mode else None,
                    version=1,
                    updated_at=at,
                )
            )
        if item.polyline is not None or item.way_id is not None or item.road_name is not None:
            poly_json = (
                json.dumps(
                    [
                        {"latitude": float(pt.latitude), "longitude": float(pt.longitude)}
                        for pt in item.polyline
                    ]
                )
                if item.polyline is not None
                else None
            )
            geom_row = s.execute(
                select(road_edge_geometries).filter_by(disaster_id=sc, road_id=rid)
            ).first()
            if geom_row:
                s.execute(
                    update(road_edge_geometries)
                    .filter_by(disaster_id=sc, road_id=rid)
                    .values(
                        polyline_json=poly_json
                        if poly_json is not None
                        else geom_row.polyline_json,
                        way_id=item.way_id if item.way_id is not None else geom_row.way_id,
                        road_name=item.road_name
                        if item.road_name is not None
                        else geom_row.road_name,
                        version=geom_row.version + 1,
                        updated_at=at,
                    )
                )
            else:
                s.execute(
                    road_edge_geometries.insert().values(
                        disaster_id=sc,
                        road_id=rid,
                        polyline_json=poly_json,
                        way_id=item.way_id,
                        road_name=item.road_name,
                        version=1,
                        updated_at=at,
                    )
                )
        new_gv = graph.graph_version + 1
        s.execute(
            update(road_graphs)
            .filter_by(disaster_id=sc, graph_id=sc)
            .values(graph_version=new_gv, updated_at=at)
        )
        invalidate_affected_routes(
            s,
            sc,
            graph_version=new_gv,
            hazard_version=graph.hazard_version,
            trigger_kind="graph_changed",
            reason_code="GRAPH_UPDATED",
            at=at,
        )
        trace(s, sc, "road.edge_updated", rid, correlation, actor.user)
        return Changed(schema_version=1, entity_id=road_id, version=new_ver)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        rid,
        "road.edge_updated",
        item.request_id,
        item.model_dump(mode="json"),
        Changed,
        apply,
    )


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin(dl / 2) ** 2)
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def nearest_road_nodes(
    engine,
    scope: str,
    identity,
    *,
    latitude: float,
    longitude: float,
    max_distance_m: float = 5000.0,
    accuracy_m: float | None = None,
    limit: int = 5,
) -> dict:
    """Match GPS coordinates to nearest mapped road_nodes without fabricating missing edges."""
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not math.isfinite(max_distance_m)
        or not (-90 <= latitude <= 90)
        or not (-180 <= longitude <= 180)
        or max_distance_m < 0
    ):
        raise Problem(422, "invalid_coordinates")
    with reading(engine) as s:
        authorize(s, scope, identity, "volunteer", "coordinator")
        nodes = s.execute(select(road_nodes).filter_by(disaster_id=scope)).all()
        matches = []
        for n in nodes:
            if n.latitude is None or n.longitude is None:
                continue
            dist = round(
                _haversine_m(latitude, longitude, float(n.latitude), float(n.longitude)), 2
            )
            if dist + (accuracy_m or 0) <= max_distance_m:
                matches.append(
                    {
                        "node_id": n.node_id,
                        "name": n.name,
                        "kind": n.kind,
                        "zone_id": n.zone_id,
                        "latitude": n.latitude,
                        "longitude": n.longitude,
                        "distance_m": dist,
                    }
                )
        matches.sort(key=lambda item: (item["distance_m"], item["node_id"]))
        return {
            "schema_version": 1,
            "disaster_id": scope,
            "query": {
                "latitude": latitude,
                "longitude": longitude,
                "max_distance_m": max_distance_m,
                "accuracy_m": accuracy_m,
            },
            "status": "candidates" if matches else "location_not_routable",
            "matches": matches[:limit],
            "matched": bool(matches[:limit]),
        }


def submit_hazard_observation(
    engine, scope: str, identity, item: HazardObservationRequest, correlation: UUID
) -> HazardObservationResult:
    """Ingest a citizen, volunteer, or coordinator hazard observation without letting citizens force closure."""
    ev_id = str(item.event_id)
    fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()

    with write(engine) as s:
        actor = authorize(s, scope, identity, "citizen", "volunteer", "coordinator")
        at_dt = now()
        at = stamp(at_dt)
        graph = _ensure_graph_header(
            s, scope, simulation_mode=item.simulation_mode, scenario_id=item.scenario_id, at=at
        )

        existing_rep = s.execute(
            select(hazard_reports).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        if existing_rep:
            if existing_rep.reporter_id != actor.user or existing_rep.fingerprint != fp:
                raise Problem(409, "conflict")
            hz = s.execute(
                select(authoritative_hazards).filter_by(
                    disaster_id=scope, hazard_id=existing_rep.target_hazard_id
                )
            ).first()
            return HazardObservationResult(
                schema_version=1,
                event_id=item.event_id,
                hazard_id=UUID(hz.hazard_id),
                verification_status=existing_rep.verification_status,
                operational_state=hz.operational_state,
                precautionary=bool(hz.precautionary),
                conflict_flag=bool(hz.conflict_flag),
                hazard_version=hz.version,
                graph_version=graph.graph_version,
                invalidated_routes=0,
            )

        rid = str(item.road_id) if item.road_id else None
        zid = str(item.zone_id) if item.zone_id else None
        if rid:
            edge = s.execute(select(road_edges).filter_by(disaster_id=scope, road_id=rid)).first()
            if not edge:
                raise Problem(404, "not_found")
            if zid is None:
                zid = s.scalar(
                    select(road_nodes.c.zone_id).filter_by(
                        disaster_id=scope, node_id=edge.destination_node_id
                    )
                )
        if zid and not s.scalar(select(zones.c.zone_id).filter_by(disaster_id=scope, zone_id=zid)):
            raise Problem(404, "not_found")

        # Resolve target authoritative hazard row if already present by explicit ID or road_id.
        hz = None
        if item.hazard_id:
            hz = s.execute(
                select(authoritative_hazards).filter_by(
                    disaster_id=scope, hazard_id=str(item.hazard_id)
                )
            ).first()
            if not hz:
                raise Problem(404, "not_found")
        elif rid:
            hz = s.execute(
                select(authoritative_hazards).filter_by(disaster_id=scope, road_id=rid)
            ).first()

        lat, lon = item.location.resolved_lat_lon() if item.location else (None, None)
        acc = item.location.accuracy_m if item.location else None
        loc_src = item.location.source if item.location else "unknown"
        sev = float(item.reported_severity)
        modes = sorted(set(item.affected_modes))
        life_threatening = sev >= 0.85 or (
            item.hazard_type in LIFE_THREATENING_TYPES and sev >= 0.80
        )

        obs_iso = stamp(item.observed_at)
        v2_hid = hz.v2_hazard_id if hz else None
        if v2_hid is None and zid:
            v2_hid = str(uuid4())
            s.execute(
                v2_hazards.insert().values(
                    disaster_id=scope,
                    hazard_id=v2_hid,
                    zone_id=zid,
                    status="unknown",
                    updated_at=at,
                )
            )
        if v2_hid:
            s.execute(
                v2_observations.insert().values(
                    disaster_id=scope,
                    event_id=ev_id,
                    hazard_id=v2_hid,
                    original_json=item.model_dump_json(),
                    captured_at=obs_iso,
                    received_at=at,
                )
            )

        verif_status = "unverified"
        invalidated = 0
        if hz is None:
            hid = str(item.hazard_id or uuid4())
            if life_threatening:
                new_state: OperationalHazardState = "temporarily_restricted"
                precaut = 1
                blocked_modes = modes or ["walking", "motorcycle", "car", "truck"]
                deadline = stamp(at_dt + timedelta(hours=2))
                reason = (
                    f"Precautionary temporary restriction from report: {item.description[:120]}"
                )
            else:
                new_state = "unverified"
                precaut = 0
                blocked_modes = modes
                deadline = None
                reason = f"Unverified observation: {item.description[:120]}"

            s.execute(
                authoritative_hazards.insert().values(
                    disaster_id=scope,
                    hazard_id=hid,
                    road_id=rid,
                    zone_id=zid,
                    v2_hazard_id=v2_hid,
                    hazard_type=item.hazard_type,
                    operational_state=new_state,
                    effective_severity=sev,
                    blocked_modes_json=json.dumps(blocked_modes),
                    mass_limit_override_kg=None,
                    precautionary=precaut,
                    conflict_flag=0,
                    reason=reason,
                    last_observed_at=obs_iso,
                    last_verified_at=None,
                    review_deadline_at=deadline,
                    staleness_hours=6,
                    simulation_mode=int(item.simulation_mode),
                    scenario_id=item.scenario_id if item.simulation_mode else None,
                    actor_id=actor.user,
                    version=1,
                    updated_at=at,
                )
            )
            s.execute(
                hazard_state_history.insert().values(
                    disaster_id=scope,
                    history_id=str(uuid4()),
                    hazard_id=hid,
                    request_id=ev_id,
                    actor_id=actor.user,
                    previous_state="none",
                    new_state=new_state,
                    reason=reason,
                    source_event_ids_json=json.dumps([ev_id]),
                    version=1,
                    recorded_at=at,
                )
            )
            if v2_hid and new_state == "temporarily_restricted":
                s.execute(
                    update(v2_hazards)
                    .filter_by(disaster_id=scope, hazard_id=v2_hid)
                    .values(status="restricted", version=v2_hazards.c.version + 1, updated_at=at)
                )
            hz_ver = 1
            new_precaut = bool(precaut)
            new_conflict = False
        else:
            hid = hz.hazard_id
            prior_reports = s.execute(
                select(hazard_reports).filter_by(disaster_id=scope, target_hazard_id=hid)
            ).all()
            contradicts = (
                (hz.operational_state == "cleared" and (sev >= 0.4 or bool(modes)))
                or (
                    hz.operational_state
                    in ("confirmed_blocked", "confirmed_restricted", "temporarily_restricted")
                    and sev <= 0.25
                    and not modes
                )
                or any(abs(r.reported_severity - sev) >= 0.45 for r in prior_reports)
            )
            conflict = bool(hz.conflict_flag or contradicts)
            prev_state = hz.operational_state

            # Precautionary policy: unverified reports never clear a confirmed block or downgrade restriction.
            if prev_state == "confirmed_blocked":
                next_state = "confirmed_blocked"
                next_sev = hz.effective_severity
                next_modes = json.loads(hz.blocked_modes_json)
                next_precaut = hz.precautionary
                reason = (
                    f"Contradictory report recorded; retaining confirmed block ({item.description[:80]})"
                    if contradicts
                    else hz.reason
                )
            elif prev_state in ("confirmed_restricted", "temporarily_restricted"):
                next_state = (
                    "temporarily_restricted"
                    if (prev_state == "temporarily_restricted" or life_threatening)
                    else "confirmed_restricted"
                )
                next_sev = (
                    max(hz.effective_severity, sev) if not contradicts else hz.effective_severity
                )
                existing_modes = json.loads(hz.blocked_modes_json)
                next_modes = (
                    sorted(set(existing_modes) | set(modes)) if not contradicts else existing_modes
                )
                next_precaut = 1 if (hz.precautionary or life_threatening) else 0
                reason = (
                    "Contradictory observation under review; precautionary restriction kept"
                    if contradicts
                    else item.description[:120]
                )
            elif life_threatening:
                next_state = "temporarily_restricted"
                next_sev = max(hz.effective_severity, sev)
                next_modes = modes or ["walking", "motorcycle", "car", "truck"]
                next_precaut = 1
                reason = f"Precautionary restriction triggered by severe report: {item.description[:100]}"
            elif contradicts:
                next_state = "under_review"
                next_sev = max(hz.effective_severity, sev)
                next_modes = sorted(set(json.loads(hz.blocked_modes_json)) | set(modes))
                next_precaut = 0
                reason = f"Conflicting observations retained for review: {item.description[:100]}"
            else:
                next_state = prev_state
                next_sev = max(hz.effective_severity, sev)
                next_modes = sorted(set(json.loads(hz.blocked_modes_json)) | set(modes))
                next_precaut = hz.precautionary
                reason = item.description[:120]

            if contradicts:
                verif_status = "under_review"
            hz_ver = hz.version + 1
            deadline = (
                stamp(at_dt + timedelta(hours=2))
                if next_state == "temporarily_restricted"
                else hz.review_deadline_at
            )
            s.execute(
                update(authoritative_hazards)
                .filter_by(disaster_id=scope, hazard_id=hid, version=hz.version)
                .values(
                    operational_state=next_state,
                    effective_severity=next_sev,
                    blocked_modes_json=json.dumps(next_modes),
                    precautionary=next_precaut,
                    conflict_flag=int(conflict),
                    reason=reason,
                    last_observed_at=obs_iso,
                    review_deadline_at=deadline,
                    actor_id=actor.user,
                    version=hz_ver,
                    updated_at=at,
                )
            )
            s.execute(
                hazard_state_history.insert().values(
                    disaster_id=scope,
                    history_id=str(uuid4()),
                    hazard_id=hid,
                    request_id=ev_id,
                    actor_id=actor.user,
                    previous_state=prev_state,
                    new_state=next_state,
                    reason=reason,
                    source_event_ids_json=json.dumps([ev_id]),
                    version=hz_ver,
                    recorded_at=at,
                )
            )
            new_state = next_state
            new_precaut = bool(next_precaut)
            new_conflict = conflict

        # Insert immutable raw observation row after authoritative hazard target exists.
        s.execute(
            hazard_reports.insert().values(
                disaster_id=scope,
                event_id=ev_id,
                target_hazard_id=hid,
                road_id=rid,
                zone_id=zid,
                reporter_id=actor.user,
                reporter_role=actor.role,
                hazard_type=item.hazard_type,
                reported_severity=sev,
                affected_modes_json=json.dumps(modes),
                latitude=lat,
                longitude=lon,
                accuracy_m=acc,
                location_source=loc_src,
                verification_status=verif_status,
                evidence_refs_json=json.dumps(list(item.evidence_refs)),
                original_json=item.model_dump_json(),
                fingerprint=fp,
                simulation_mode=int(item.simulation_mode),
                scenario_id=item.scenario_id if item.simulation_mode else None,
                observed_at=obs_iso,
                received_at=at,
            )
        )

        # Dispatch and route views share the same disaster-wide version.
        new_hv = graph.hazard_version + 1
        s.execute(
            update(road_graphs)
            .filter_by(disaster_id=scope, graph_id=scope)
            .values(hazard_version=new_hv, updated_at=at)
        )
        invalidated = invalidate_affected_routes(
            s,
            scope,
            graph_version=graph.graph_version,
            hazard_version=new_hv,
            trigger_kind="hazard_changed",
            reason_code="HAZARD_UPDATED",
            at=at,
        )
        trace(s, scope, "hazard.observed", ev_id, correlation, actor.user)
        return HazardObservationResult(
            schema_version=1,
            event_id=item.event_id,
            hazard_id=UUID(hid),
            verification_status=verif_status,
            operational_state=new_state,
            precautionary=new_precaut,
            conflict_flag=new_conflict,
            hazard_version=hz_ver,
            graph_version=graph.graph_version,
            invalidated_routes=invalidated,
        )


def decide_hazard(
    engine, scope: str, hazard_id: UUID, identity, item: HazardDecisionRequest, correlation: UUID
) -> HazardDecisionResult:
    """Authorized coordinator transition confirming, restricting, or clearing an authoritative hazard."""
    hid = str(hazard_id)
    req_id = str(item.request_id)
    fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()

    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                hid,
                "hazard.decided",
                fp,
            ):
                raise Problem(409, "conflict")
            return HazardDecisionResult.model_validate_json(prior.result_json)

        hz = s.execute(
            select(authoritative_hazards).filter_by(disaster_id=scope, hazard_id=hid)
        ).first()
        if not hz:
            raise Problem(404, "not_found")
        if hz.version != item.expected_version:
            raise Problem(409, "stale_version")

        if item.source_event_ids:
            found = s.scalars(
                select(hazard_reports.c.event_id).where(
                    hazard_reports.c.disaster_id == scope,
                    hazard_reports.c.event_id.in_([str(x) for x in item.source_event_ids]),
                )
            ).all()
            if len(set(found)) != len(set(item.source_event_ids)):
                raise Problem(404, "not_found")

        at_dt = now()
        at = stamp(at_dt)
        graph = _ensure_graph_header(
            s, scope, simulation_mode=bool(hz.simulation_mode), scenario_id=hz.scenario_id, at=at
        )
        new_ver = hz.version + 1
        precaut = 1 if item.decision == "temporarily_restricted" else 0
        clear_conflict = (
            0
            if item.decision in ("confirmed_blocked", "confirmed_restricted", "cleared")
            else hz.conflict_flag
        )
        verified_at = (
            at
            if item.decision in ("confirmed_blocked", "confirmed_restricted", "cleared")
            else hz.last_verified_at
        )
        deadline = (
            stamp(at_dt + timedelta(hours=item.review_deadline_hours))
            if item.review_deadline_hours
            else None
        )
        modes = (
            []
            if item.decision == "cleared"
            else (
                list(dict.fromkeys(item.blocked_modes))
                if item.blocked_modes
                else (
                    ["all"]
                    if item.decision == "confirmed_blocked"
                    else json.loads(hz.blocked_modes_json)
                )
            )
        )
        s.execute(
            update(authoritative_hazards)
            .filter_by(disaster_id=scope, hazard_id=hid, version=hz.version)
            .values(
                operational_state=item.decision,
                effective_severity=0.0
                if item.decision == "cleared"
                else float(item.effective_severity),
                blocked_modes_json=json.dumps(modes),
                mass_limit_override_kg=item.mass_limit_override_kg,
                precautionary=precaut,
                conflict_flag=clear_conflict,
                reason=item.reason,
                last_verified_at=verified_at,
                review_deadline_at=deadline,
                staleness_hours=item.staleness_hours,
                actor_id=actor.user,
                version=new_ver,
                updated_at=at,
            )
        )
        s.execute(
            hazard_state_history.insert().values(
                disaster_id=scope,
                history_id=str(uuid4()),
                hazard_id=hid,
                request_id=req_id,
                actor_id=actor.user,
                previous_state=hz.operational_state,
                new_state=item.decision,
                reason=item.reason,
                source_event_ids_json=json.dumps([str(x) for x in item.source_event_ids]),
                version=new_ver,
                recorded_at=at,
            )
        )
        if hz.v2_hazard_id:
            v2_status = {
                "confirmed_blocked": "blocked",
                "confirmed_restricted": "restricted",
                "temporarily_restricted": "restricted",
                "cleared": "clear",
                "unverified": "unknown",
                "under_review": "unknown",
                "stale_unknown": "unknown",
            }[item.decision]
            s.execute(
                update(v2_hazards)
                .filter_by(disaster_id=scope, hazard_id=hz.v2_hazard_id)
                .values(status=v2_status, version=v2_hazards.c.version + 1, updated_at=at)
            )

        new_hv = graph.hazard_version + 1
        s.execute(
            update(road_graphs)
            .filter_by(disaster_id=scope, graph_id=scope)
            .values(hazard_version=new_hv, updated_at=at)
        )
        inv = invalidate_affected_routes(
            s,
            scope,
            graph_version=graph.graph_version,
            hazard_version=new_hv,
            trigger_kind="hazard_changed",
            reason_code="HAZARD_UPDATED",
            at=at,
        )
        res = HazardDecisionResult(
            schema_version=1,
            hazard_id=hazard_id,
            operational_state=item.decision,
            version=new_ver,
            hazard_version=new_hv,
            invalidated_routes=inv,
            conflict_flag=bool(clear_conflict),
        )
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=hid,
                action="hazard.decided",
                fingerprint=fp,
                result_json=res.model_dump_json(),
            )
        )
        trace(s, scope, f"hazard.{item.decision}", hid, correlation, actor.user)
        return res


def expire_stale_hazards(engine, scope: str, identity, correlation: UUID) -> dict:
    """Flag expired 'cleared' hazards as stale_unknown without ever assuming blocked roads became safe."""
    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        at_dt = now()
        at = stamp(at_dt)
        rows = s.execute(select(authoritative_hazards).filter_by(disaster_id=scope)).all()
        expired_ids: list[str] = []
        for hz in rows:
            if not is_hazard_stale(hz, at_dt):
                continue
            # Never auto-clear blocked/restricted hazards when stale! Only mark prior clearances stale_unknown.
            if hz.operational_state in ("cleared", "unverified"):
                new_ver = hz.version + 1
                s.execute(
                    update(authoritative_hazards)
                    .filter_by(disaster_id=scope, hazard_id=hz.hazard_id, version=hz.version)
                    .values(
                        operational_state="stale_unknown",
                        actor_id=actor.user,
                        reason=f"Prior state '{hz.operational_state}' became stale without reassessment",
                        version=new_ver,
                        updated_at=at,
                    )
                )
                s.execute(
                    hazard_state_history.insert().values(
                        disaster_id=scope,
                        history_id=str(uuid4()),
                        hazard_id=hz.hazard_id,
                        request_id=str(uuid4()),
                        actor_id=actor.user,
                        previous_state=hz.operational_state,
                        new_state="stale_unknown",
                        reason="Hazard freshness expired; road safety unknown",
                        source_event_ids_json="[]",
                        version=new_ver,
                        recorded_at=at,
                    )
                )
                expired_ids.append(hz.hazard_id)
        if expired_ids:
            graph = s.execute(
                select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)
            ).first()
            if graph:
                new_hv = graph.hazard_version + 1
                s.execute(
                    update(road_graphs)
                    .filter_by(disaster_id=scope, graph_id=scope)
                    .values(hazard_version=new_hv, updated_at=at)
                )
                invalidate_affected_routes(
                    s,
                    scope,
                    graph_version=graph.graph_version,
                    hazard_version=new_hv,
                    trigger_kind="hazard_changed",
                    reason_code="HAZARD_STALE",
                    at=at,
                )
        trace(s, scope, "hazard.expire_stale", scope, correlation, actor.user)
        return {"schema_version": 1, "expired_hazard_ids": expired_ids}


def list_hazards(engine, scope: str, identity) -> list[HazardSummaryView]:
    with reading(engine) as s:
        authorize(s, scope, identity, "volunteer", "coordinator")
        at_dt = now()
        hz_rows = s.execute(
            select(authoritative_hazards)
            .filter_by(disaster_id=scope)
            .order_by(authoritative_hazards.c.updated_at.desc(), authoritative_hazards.c.hazard_id)
        ).all()
        rep_counts: dict[str, int] = {}
        for r in s.execute(
            select(hazard_reports.c.target_hazard_id).filter_by(disaster_id=scope)
        ).all():
            if r.target_hazard_id:
                rep_counts[r.target_hazard_id] = rep_counts.get(r.target_hazard_id, 0) + 1
        return [
            HazardSummaryView(
                hazard_id=UUID(h.hazard_id),
                road_id=UUID(h.road_id) if h.road_id else None,
                zone_id=UUID(h.zone_id) if h.zone_id else None,
                hazard_type=h.hazard_type,
                operational_state=h.operational_state,
                effective_severity=h.effective_severity,
                blocked_modes=json.loads(h.blocked_modes_json),
                mass_limit_override_kg=h.mass_limit_override_kg,
                precautionary=bool(h.precautionary),
                conflict_flag=bool(h.conflict_flag),
                stale=is_hazard_stale(h, at_dt),
                last_observed_at=h.last_observed_at,
                last_verified_at=h.last_verified_at,
                review_deadline_at=h.review_deadline_at,
                version=h.version,
                simulation_mode=bool(h.simulation_mode),
                scenario_id=h.scenario_id,
                reason=h.reason,
                observation_count=rep_counts.get(h.hazard_id, 0),
            )
            for h in hz_rows
        ]
