"""Versioned routing snapshots, Arpit NetworkX adapter validation, and offline volunteer views."""

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import Any, Literal
from uuid import UUID, uuid4

import networkx as nx
from pydantic import Field, StrictBool, StrictInt
from sqlalchemy import select, update

from backend.canonical import canonical_json
from backend.config import Settings
from backend.engine_adapter import BoundedEngineRunner
from backend.errors import Problem
from backend.hazards_ops import (
    TravelMode,
    _ensure_graph_header,
    is_hazard_stale,
)
from backend.integrations import (
    EngineBusyError,
    EngineTimeoutError,
    EngineUnavailableError,
    PermanentFailure,
)
from backend.persistence.db import now, stamp, write
from backend.persistence.v2 import assignments
from backend.persistence.v2 import routes as v2_routes
from backend.persistence.v3 import commands
from backend.persistence.v7 import (
    assignment_route_states,
    authoritative_hazards,
    road_edges,
    road_graphs,
    road_nodes,
    route_recalculation_jobs,
    route_records,
)
from backend.persistence.v9 import road_edge_geometries
from backend.requests import Command
from backend.schemas import V1, AwareDatetime, Confidence, Model
from backend.security import authorize, reading
from backend.service import trace

ALGORITHM_VERSION = "networkx-dijkstra-hazard-v1"


class RouteTargetRequest(Command):
    from_node_id: UUID
    to_node_id: UUID
    transport_mode: TravelMode
    vehicle_mass_kg: StrictInt | None = Field(default=None, ge=1, le=1_000_000)
    max_hazard: Confidence | None = None


class RouteCalculateRequest(V1):
    request_id: UUID | None = None
    include_precautionary_blocks: StrictBool = True
    as_of: AwareDatetime | None = None


class RouteAckRequest(Command):
    route_id: UUID


class RouteExcludeItem(Model):
    road_id: UUID
    reason: str


class AssignmentRouteView(V1):
    assignment_id: UUID
    assignment_version: int
    route_id: UUID | None = None
    route_version: int
    graph_version: int
    hazard_version: int
    status: Literal["pending", "feasible", "no_feasible_route", "stale"]
    reason_code: str | None = None
    requires_manual_review: bool
    superseded: bool = False
    transport_mode: TravelMode
    vehicle_mass_kg: int | None
    from_node_id: UUID
    to_node_id: UUID
    path_node_ids: list[UUID] = Field(default_factory=list)
    road_ids: list[UUID] = Field(default_factory=list)
    geometry: list[dict[str, float]] = Field(default_factory=list)
    distance_m: int | None = None
    travel_time_s: int | None = None
    alternative: dict[str, Any] | None = None
    excluded_roads: list[RouteExcludeItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    uncertainty: dict[str, Any] = Field(default_factory=dict)
    geometry_status: Literal["polyline", "straight_endpoints", "unavailable_no_coordinates"] = (
        "unavailable_no_coordinates"
    )
    routing_feasibility: Literal[
        "polyline", "straight_endpoints", "coarse_zone_only", "staging_fallback", "not_routable"
    ] = "not_routable"
    travel_time_note: str | None = None
    calculated_at: AwareDatetime | None = None
    server_as_of: AwareDatetime | None = None
    last_synced_at: AwareDatetime | None = None
    freshness_status: Literal["fresh", "aging", "stale", "unknown"]
    volunteer_ack_at: AwareDatetime | None = None
    volunteer_ack_route_id: UUID | None = None
    requires_acknowledgement: bool = False
    offline_caveat: str
    map_tiles_status: Literal["unavailable_degraded", "cached_snapshot"] = "unavailable_degraded"
    simulation_mode: bool
    scenario_id: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)


@dataclass(frozen=True)
class RouteSnapshot:
    disaster_id: str
    assignment_id: str
    assignment_version: int
    base_route_version: int
    graph_version: int
    hazard_version: int
    calc_fence: int
    from_node_id: UUID
    to_node_id: UUID
    transport_mode: TravelMode
    vehicle_mass_kg: int | None
    max_hazard: float | None
    as_of: datetime
    edges_by_id: dict[str, tuple[str, str, int, set[str], int | None]]
    hard_blocked_road_ids: frozenset[str]
    hard_blocked_reasons: dict[str, str]
    stale_hazard_edges: tuple[str, ...]
    unknown_condition_edges: tuple[str, ...]
    incomplete_coord_nodes: tuple[str, ...]
    simulation_mode: bool
    scenario_id: str | None
    fingerprint: str
    route_request: Any
    route_options: Any


@dataclass(frozen=True)
class ValidatedRouteOutcome:
    status: Literal["feasible", "no_feasible_route"]
    reason_code: str | None
    requires_manual_review: bool
    path_node_ids: tuple[str, ...]
    road_ids: tuple[str, ...]
    geometry: tuple[dict[str, float], ...]
    distance_m: int | None
    travel_time_s: int | None
    alternative: dict[str, Any] | None
    excluded_roads: tuple[dict[str, str], ...]
    warnings: tuple[str, ...]
    uncertainty: dict[str, Any]


def _load(name: str):
    try:
        return import_module(name)
    except Exception as exc:
        raise EngineUnavailableError(f"Module {name} unavailable") from exc


def _route_freshness(
    calculated_at: str | None,
    route_status: str,
    uncertainty: dict[str, Any],
    cutoff: datetime,
) -> Literal["fresh", "aging", "stale", "unknown"]:
    if not calculated_at:
        return "unknown"
    if route_status in ("stale", "no_feasible_route"):
        return "stale"
    if uncertainty.get("stale_hazard_edges"):
        return "stale"
    age = cutoff.astimezone(UTC) - datetime.fromisoformat(calculated_at).astimezone(UTC)
    if age >= timedelta(hours=6):
        return "stale"
    if uncertainty.get("unknown_condition_edges") or age >= timedelta(hours=2):
        return "aging"
    return "fresh"


def set_assignment_route_target(
    engine,
    scope: str,
    assignment_id: UUID,
    identity,
    item: RouteTargetRequest,
    correlation: UUID,
) -> AssignmentRouteView:
    aid = str(assignment_id)
    from_id, to_id = str(item.from_node_id), str(item.to_node_id)
    req_id = str(item.request_id)
    fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()

    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                aid,
                "assignment.route_target",
                fp,
            ):
                raise Problem(409, "conflict")
            return AssignmentRouteView.model_validate_json(prior.result_json)

        task = s.execute(
            select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not task:
            raise Problem(404, "not_found")
        if task.version != item.expected_version:
            raise Problem(409, "stale_version")
        for nid in (from_id, to_id):
            if not s.scalar(select(road_nodes.c.node_id).filter_by(disaster_id=scope, node_id=nid)):
                raise Problem(404, "not_found")

        at = stamp(now())
        graph = s.execute(select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)).first()
        if not graph:
            graph = _ensure_graph_header(s, scope, simulation_mode=False, scenario_id=None, at=at)

        existing = s.execute(
            select(assignment_route_states).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        new_task_ver = task.version + 1
        s.execute(
            update(assignments)
            .filter_by(disaster_id=scope, assignment_id=aid, version=task.version)
            .values(version=new_task_ver, updated_at=at)
        )
        if existing:
            changed = (
                existing.from_node_id != from_id
                or existing.to_node_id != to_id
                or existing.transport_mode != item.transport_mode
                or existing.vehicle_mass_kg != item.vehicle_mass_kg
                or existing.max_hazard != item.max_hazard
            )
            new_fence = existing.calc_fence + 1
            next_status = "stale" if (changed and existing.current_route_id) else existing.status
            reason = "DESTINATION_CHANGED" if changed else existing.reason_code
            s.execute(
                update(assignment_route_states)
                .filter_by(disaster_id=scope, assignment_id=aid)
                .values(
                    from_node_id=from_id,
                    to_node_id=to_id,
                    transport_mode=item.transport_mode,
                    vehicle_mass_kg=item.vehicle_mass_kg,
                    max_hazard=item.max_hazard,
                    status=next_status,
                    reason_code=reason,
                    requires_manual_review=1 if changed else existing.requires_manual_review,
                    requires_acknowledgement=1 if changed else existing.requires_acknowledgement,
                    calc_fence=new_fence,
                    updated_at=at,
                )
            )
            if changed:
                s.execute(
                    route_recalculation_jobs.insert().values(
                        disaster_id=scope,
                        job_id=str(uuid4()),
                        assignment_id=aid,
                        trigger_kind="destination_changed",
                        trigger_hazard_version=graph.hazard_version,
                        trigger_graph_version=graph.graph_version,
                        status="pending",
                        fence=new_fence,
                        created_at=at,
                    )
                )
        else:
            s.execute(
                assignment_route_states.insert().values(
                    disaster_id=scope,
                    assignment_id=aid,
                    from_node_id=from_id,
                    to_node_id=to_id,
                    transport_mode=item.transport_mode,
                    vehicle_mass_kg=item.vehicle_mass_kg,
                    max_hazard=item.max_hazard,
                    current_route_id=None,
                    route_version=0,
                    graph_version=graph.graph_version,
                    hazard_version=graph.hazard_version,
                    status="pending",
                    reason_code=None,
                    requires_manual_review=1,
                    calc_fence=1,
                    last_calculated_at=None,
                    last_synced_at=None,
                    volunteer_ack_at=None,
                    volunteer_ack_route_id=None,
                    requires_acknowledgement=0,
                    simulation_mode=graph.simulation_mode,
                    scenario_id=graph.scenario_id,
                    updated_at=at,
                )
            )
        view = _build_route_view(s, scope, aid, now())
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=aid,
                action="assignment.route_target",
                fingerprint=fp,
                result_json=view.model_dump_json(),
            )
        )
        trace(s, scope, "assignment.route_target", aid, correlation, actor.user)
        return view


def prepare_route_snapshot(
    engine,
    settings: Settings,
    scope: str,
    assignment_id: UUID,
    identity,
    *,
    include_precautionary_blocks: bool = True,
    as_of: datetime | None = None,
    loader: Any = _load,
) -> RouteSnapshot:
    """Bump monotonic calc_fence briefly and assemble immutable routing snapshot OUTSIDE computation."""
    aid = str(assignment_id)
    rt_mod = loader("decision_engine.routing")
    if_mod = loader("decision_engine.interfaces")

    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        task = s.execute(
            select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not task:
            raise Problem(404, "not_found")
        if actor.role == "volunteer" and task.user_id != actor.user:
            raise Problem(404, "not_found")
        rs = s.execute(
            select(assignment_route_states).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not rs:
            raise Problem(409, "route_target_missing")
        graph = s.execute(select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)).first()
        if not graph:
            raise Problem(409, "graph_missing")
        if bool(graph.simulation_mode) != bool(rs.simulation_mode):
            raise Problem(409, "simulation_contamination_blocked")

        at_dt = as_of.astimezone(UTC) if as_of else now()
        at_iso = stamp(at_dt)
        new_fence = rs.calc_fence + 1
        s.execute(
            update(assignment_route_states)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .values(calc_fence=new_fence, updated_at=at_iso)
        )

        nodes = s.execute(
            select(road_nodes).filter_by(disaster_id=scope).order_by(road_nodes.c.node_id)
        ).all()
        edges = s.execute(
            select(road_edges).filter_by(disaster_id=scope).order_by(road_edges.c.road_id)
        ).all()
        hazards_all = s.execute(select(authoritative_hazards).filter_by(disaster_id=scope)).all()

        # Guard against simulation contamination across mixed rows.
        sim = bool(graph.simulation_mode)
        if (
            any(bool(n.simulation_mode) != sim for n in nodes)
            or any(bool(e.simulation_mode) != sim for e in edges)
            or any(bool(h.simulation_mode) != sim for h in hazards_all)
        ):
            raise Problem(409, "simulation_contamination_blocked")

        node_zone = {n.node_id: n.zone_id for n in nodes}
        hz_by_road: dict[str, list] = {}
        hz_by_zone: dict[str, list] = {}
        max_obs_dt: datetime | None = None
        for h in hazards_all:
            obs_s = h.last_verified_at or h.last_observed_at
            if obs_s:
                dt = datetime.fromisoformat(obs_s).astimezone(UTC)
                if max_obs_dt is None or dt > max_obs_dt:
                    max_obs_dt = dt
            if h.road_id:
                hz_by_road.setdefault(h.road_id, []).append(h)
            elif h.zone_id:
                hz_by_zone.setdefault(h.zone_id, []).append(h)

        # Ensure snapshot cutoff >= latest observation time so Arpit's routing validator never trips.
        cutoff = max(at_dt, max_obs_dt) if max_obs_dt else at_dt

        node_ids = tuple(UUID(n.node_id) for n in nodes)
        locations = tuple(
            rt_mod.NodeLocation(UUID(n.node_id), float(n.latitude), float(n.longitude))
            for n in nodes
            if n.latitude is not None and n.longitude is not None
        )
        incomplete_nodes = tuple(
            n.node_id for n in nodes if n.latitude is None or n.longitude is None
        )

        roads_objs = []
        road_info_objs = []
        edges_by_id: dict[str, tuple[str, str, int, set[str], int | None]] = {}
        hard_blocked: set[str] = set()
        hard_reasons: dict[str, str] = {}
        stale_edges: list[str] = []
        unknown_edges: list[str] = []

        mode = rs.transport_mode
        for e in edges:
            allowed_modes = set(json.loads(e.allowed_modes_json))
            edges_by_id[e.road_id] = (
                e.source_node_id,
                e.destination_node_id,
                e.distance_m,
                allowed_modes,
                e.mass_limit_kg,
            )
            eff_sev = float(e.baseline_hazard_severity)
            eff_mass = e.mass_limit_kg
            blocked = False
            block_reason = None
            obs_latest: datetime | None = None

            if mode not in allowed_modes:
                blocked = True
                block_reason = f"Incompatible travel mode '{mode}'"

            relevant_hz = list(hz_by_road.get(e.road_id, []))
            for zid in (node_zone.get(e.source_node_id), node_zone.get(e.destination_node_id)):
                if zid:
                    relevant_hz.extend(hz_by_zone.get(zid, []))

            for h in relevant_hz:
                h_stale = is_hazard_stale(h, cutoff)
                obs_s = h.last_verified_at or h.last_observed_at
                if obs_s:
                    dt = datetime.fromisoformat(obs_s).astimezone(UTC)
                    if obs_latest is None or dt > obs_latest:
                        obs_latest = dt
                bmodes = set(json.loads(h.blocked_modes_json))
                mode_hit = ("all" in bmodes) or (mode in bmodes)

                if h.operational_state == "confirmed_blocked":
                    blocked = True
                    eff_sev = max(eff_sev, float(h.effective_severity))
                    block_reason = block_reason or f"Confirmed road closure: {h.reason}"
                elif h.operational_state == "confirmed_restricted":
                    eff_sev = max(eff_sev, float(h.effective_severity))
                    if mode_hit or not bmodes:
                        blocked = True
                        block_reason = block_reason or f"Confirmed mode restriction: {h.reason}"
                elif h.operational_state == "temporarily_restricted":
                    eff_sev = max(eff_sev, float(h.effective_severity))
                    if include_precautionary_blocks and (mode_hit or not bmodes):
                        blocked = True
                        block_reason = block_reason or f"Precautionary restriction: {h.reason}"
                elif h.operational_state == "under_review":
                    eff_sev = max(eff_sev, float(h.effective_severity))
                    unknown_edges.append(e.road_id)
                elif h.operational_state == "stale_unknown":
                    unknown_edges.append(e.road_id)
                elif h.operational_state == "cleared" and h_stale:
                    stale_edges.append(e.road_id)
                    unknown_edges.append(e.road_id)

                if h.operational_state not in ("cleared",) and h_stale:
                    stale_edges.append(e.road_id)
                if h.mass_limit_override_kg is not None and h.operational_state != "cleared":
                    eff_mass = (
                        min(eff_mass, h.mass_limit_override_kg)
                        if eff_mass is not None
                        else h.mass_limit_override_kg
                    )

            if blocked:
                hard_blocked.add(e.road_id)
                hard_reasons[e.road_id] = block_reason or "Blocked edge"

            roads_objs.append(
                if_mod.Road(
                    id=UUID(e.road_id),
                    source_node_id=UUID(e.source_node_id),
                    destination_node_id=UUID(e.destination_node_id),
                    distance_m=e.distance_m,
                    hazard_severity=eff_sev,
                    blocked=blocked,
                )
            )
            road_info_objs.append(
                rt_mod.RoadInfo(
                    road_id=UUID(e.road_id),
                    observed_at=obs_latest,
                    mass_limit_kg=eff_mass,
                )
            )

        route_req = if_mod.RouteRequest(
            from_node_id=UUID(rs.from_node_id),
            to_node_id=UUID(rs.to_node_id),
            node_ids=node_ids,
            roads=tuple(roads_objs),
            as_of=cutoff,
        )
        route_opts = rt_mod.RouteOptions(
            locations=locations,
            road_info=tuple(road_info_objs),
            vehicle_mass_kg=rs.vehicle_mass_kg,
            max_hazard=rs.max_hazard,
        )
        fp_obj = {
            "disaster_id": scope,
            "assignment_id": aid,
            "assignment_version": task.version,
            "graph_version": graph.graph_version,
            "hazard_version": graph.hazard_version,
            "from_node_id": rs.from_node_id,
            "to_node_id": rs.to_node_id,
            "transport_mode": mode,
            "vehicle_mass_kg": rs.vehicle_mass_kg,
            "hard_blocked": sorted(hard_blocked),
        }
        fp = hashlib.sha256(canonical_json(fp_obj)).hexdigest()
        return RouteSnapshot(
            disaster_id=scope,
            assignment_id=aid,
            assignment_version=task.version,
            base_route_version=rs.route_version,
            graph_version=graph.graph_version,
            hazard_version=graph.hazard_version,
            calc_fence=new_fence,
            from_node_id=UUID(rs.from_node_id),
            to_node_id=UUID(rs.to_node_id),
            transport_mode=mode,
            vehicle_mass_kg=rs.vehicle_mass_kg,
            max_hazard=rs.max_hazard,
            as_of=cutoff,
            edges_by_id=edges_by_id,
            hard_blocked_road_ids=frozenset(hard_blocked),
            hard_blocked_reasons=hard_reasons,
            stale_hazard_edges=tuple(sorted(set(stale_edges))),
            unknown_condition_edges=tuple(sorted(set(unknown_edges))),
            incomplete_coord_nodes=incomplete_nodes,
            simulation_mode=sim,
            scenario_id=graph.scenario_id,
            fingerprint=fp,
            route_request=route_req,
            route_options=route_opts,
        )


def compute_route_plan(
    settings: Settings,
    snapshot: RouteSnapshot,
    *,
    runner: BoundedEngineRunner | None = None,
    loader: Any = _load,
    engine_fn: Any = None,
) -> ValidatedRouteOutcome:
    """Execute Arpit's NetworkX routing engine OUTSIDE database write transactions and validate outputs strictly."""
    rt_mod = loader("decision_engine.routing")
    exec_runner = runner or BoundedEngineRunner(settings.engine_concurrency)
    callable_fn = engine_fn or (
        lambda: rt_mod.plan_route(snapshot.route_request, options=snapshot.route_options)
    )
    review = exec_runner.run(callable_fn, timeout_seconds=settings.engine_timeout_seconds)
    return _validate_route_review(snapshot, review)


def _validate_route_review(snapshot: RouteSnapshot, review) -> ValidatedRouteOutcome:
    """Validate returned path geometry, continuity, non-negative bounds, and zero blocked edges."""
    if review is None or not hasattr(review, "primary") or not hasattr(review.primary, "route"):
        raise PermanentFailure("Malformed routing output")

    primary = review.primary
    route = primary.route
    excluded = tuple(
        {"road_id": str(ex.road_id), "reason": str(ex.reason)}
        for ex in getattr(review, "excluded", ())
    )
    warnings = list(getattr(primary, "warnings", ()) or ())
    if snapshot.simulation_mode:
        warnings.append("Simulated scenario route only; not verified field routing.")
    if snapshot.stale_hazard_edges:
        warnings.append(
            f"Stale hazard uncertainty on {len(snapshot.stale_hazard_edges)} road segment(s); not assumed safe."
        )

    uncertainty = {
        "stale_hazard_edges": list(snapshot.stale_hazard_edges),
        "unknown_condition_edges": list(snapshot.unknown_condition_edges),
        "incomplete_coordinates": bool(snapshot.incomplete_coord_nodes),
    }

    if route.status == "unreachable":
        if route.road_ids or route.distance_m is not None:
            raise PermanentFailure("Unreachable route cannot supply edges or distance")
        # Determine structural disconnection vs closures vs vehicle restrictions.
        unblocked_g = nx.DiGraph()
        unblocked_g.add_nodes_from(str(n) for n in snapshot.route_request.node_ids)
        for rid, (src, dst, _, _, _) in snapshot.edges_by_id.items():
            unblocked_g.add_edge(src, dst, rid=rid)
        has_structural_path = nx.has_path(
            unblocked_g, str(snapshot.from_node_id), str(snapshot.to_node_id)
        )
        if not has_structural_path:
            reason_code = "DISCONNECTED_GRAPH"
        elif any(
            "mode" in r.lower() or "mass" in r.lower()
            for r in list(snapshot.hard_blocked_reasons.values()) + [e["reason"] for e in excluded]
        ) and not any(
            "closure" in r.lower() or "restriction" in r.lower()
            for r in snapshot.hard_blocked_reasons.values()
        ):
            reason_code = "VEHICLE_RESTRICTED"
        else:
            reason_code = "KNOWN_ROAD_CLOSURES"
        return ValidatedRouteOutcome(
            status="no_feasible_route",
            reason_code=reason_code,
            requires_manual_review=True,
            path_node_ids=(),
            road_ids=(),
            geometry=(),
            distance_m=None,
            travel_time_s=None,
            alternative=None,
            excluded_roads=excluded,
            warnings=tuple(dict.fromkeys(warnings)),
            uncertainty=uncertainty,
        )

    if route.status != "found":
        raise PermanentFailure(f"Unsupported route status: {route.status}")

    dist = route.distance_m
    if isinstance(dist, bool) or not isinstance(dist, int) or dist < 0:
        raise PermanentFailure("Invalid route distance")
    if primary.weighted_cost is not None:
        if (
            isinstance(primary.weighted_cost, bool)
            or not isinstance(primary.weighted_cost, (int, float))
            or not math.isfinite(primary.weighted_cost)
            or primary.weighted_cost < 0
        ):
            raise PermanentFailure("Invalid route weighted_cost")

    road_ids = tuple(str(rid) for rid in route.road_ids)
    path_nodes = tuple(str(nid) for nid in getattr(primary, "node_ids", ()))
    if len(path_nodes) != len(road_ids) + 1:
        raise PermanentFailure("Inconsistent route node/edge lengths")
    if UUID(path_nodes[0]) != snapshot.from_node_id or UUID(path_nodes[-1]) != snapshot.to_node_id:
        raise PermanentFailure("Route endpoints mismatch snapshot")

    expected_dist = 0
    for idx, rid in enumerate(road_ids):
        if rid in snapshot.hard_blocked_road_ids:
            raise PermanentFailure(f"Returned route illegally traverses blocked edge {rid}")
        edge = snapshot.edges_by_id.get(rid)
        if edge is None:
            raise PermanentFailure(f"Unknown edge in returned route: {rid}")
        src, dst, edge_dist, allowed_modes, mass_lim = edge
        if src != path_nodes[idx] or dst != path_nodes[idx + 1]:
            raise PermanentFailure("Non-contiguous edge sequence in returned route")
        if snapshot.transport_mode not in allowed_modes:
            raise PermanentFailure("Incompatible travel mode in returned route")
        if mass_lim is not None:
            if snapshot.vehicle_mass_kg is None or snapshot.vehicle_mass_kg > mass_lim:
                raise PermanentFailure("Vehicle mass limit violated in returned route")
        expected_dist += edge_dist

    if expected_dist != dist:
        raise PermanentFailure("Distance total mismatch across route edges")

    geom: list[dict[str, float]] = []
    for pt in getattr(primary, "geometry", ()) or ():
        lat, lon = float(pt.latitude), float(pt.longitude)
        if not (
            math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
        ):
            raise PermanentFailure("Invalid coordinates in route geometry")
        geom.append({"latitude": lat, "longitude": lon})

    # The current graph has distances but no measured segment times.
    travel_time_s = None
    if not geom:
        uncertainty["geometry_status"] = "unavailable_no_coordinates"
    warnings.append("No edge timing data available.")

    alt_dict = None
    if getattr(review, "alternative", None) and review.alternative.route.status == "found":
        alt_r = review.alternative.route
        alt_edges = [str(r) for r in alt_r.road_ids]
        if (
            not (set(alt_edges) & snapshot.hard_blocked_road_ids)
            and isinstance(alt_r.distance_m, int)
            and alt_r.distance_m >= 0
        ):
            alt_dict = {
                "road_ids": alt_edges,
                "node_ids": [str(n) for n in review.alternative.node_ids],
                "distance_m": alt_r.distance_m,
                "travel_time_s": None,
            }

    needs_review = bool(snapshot.stale_hazard_edges or snapshot.unknown_condition_edges)
    return ValidatedRouteOutcome(
        status="feasible",
        reason_code=None,
        requires_manual_review=needs_review,
        path_node_ids=path_nodes,
        road_ids=road_ids,
        geometry=tuple(geom),
        distance_m=dist,
        travel_time_s=travel_time_s,
        alternative=alt_dict,
        excluded_roads=excluded,
        warnings=tuple(dict.fromkeys(warnings)),
        uncertainty=uncertainty,
    )


def _expand_route_geometry_tx(
    s, scope: str, outcome: ValidatedRouteOutcome
) -> list[dict[str, float]]:
    """Expand feasible route geometry with stored multi-vertex road polylines when available."""
    if (
        outcome.status != "feasible"
        or not outcome.road_ids
        or len(outcome.path_node_ids) != len(outcome.road_ids) + 1
    ):
        return list(outcome.geometry)
    geom_rows = {
        g.road_id: g.polyline_json
        for g in s.execute(
            select(road_edge_geometries.c.road_id, road_edge_geometries.c.polyline_json)
            .filter_by(disaster_id=scope)
            .where(
                road_edge_geometries.c.road_id.in_(list(outcome.road_ids)),
                road_edge_geometries.c.polyline_json.isnot(None),
            )
        ).all()
    }
    if not geom_rows:
        return list(outcome.geometry)
    edges_map = {
        e.road_id: e
        for e in s.execute(
            select(road_edges)
            .filter_by(disaster_id=scope)
            .where(road_edges.c.road_id.in_(list(outcome.road_ids)))
        ).all()
    }
    nodes_map = {
        n.node_id: n
        for n in s.execute(
            select(road_nodes)
            .filter_by(disaster_id=scope)
            .where(road_nodes.c.node_id.in_(list(outcome.path_node_ids)))
        ).all()
    }
    stitched: list[dict[str, float]] = []
    for idx, rid in enumerate(outcome.road_ids):
        u, v = outcome.path_node_ids[idx], outcome.path_node_ids[idx + 1]
        raw_poly = geom_rows.get(rid)
        if raw_poly:
            pts = json.loads(raw_poly)
            edge = edges_map.get(rid)
            if edge and u == edge.destination_node_id and v == edge.source_node_id:
                pts = list(reversed(pts))
        else:
            pts = []
            for nid in (u, v):
                nd = nodes_map.get(nid)
                if nd and nd.latitude is not None and nd.longitude is not None:
                    pts.append({"latitude": float(nd.latitude), "longitude": float(nd.longitude)})
        if len(pts) < 2:
            return []
        for node_id, point in ((u, pts[0]), (v, pts[-1])):
            from backend.hazards_ops import _haversine_m

            node = nodes_map.get(node_id)
            if (
                not node
                or node.latitude is None
                or node.longitude is None
                or _haversine_m(
                    node.latitude, node.longitude, point["latitude"], point["longitude"]
                )
                > 15
            ):
                return []
        for pt in pts:
            if stitched:
                prev = stitched[-1]
                if (
                    abs(prev["latitude"] - pt["latitude"]) < 1e-9
                    and abs(prev["longitude"] - pt["longitude"]) < 1e-9
                ):
                    continue
            stitched.append(
                {"latitude": float(pt["latitude"]), "longitude": float(pt["longitude"])}
            )
    return stitched or list(outcome.geometry)


def commit_route_result(
    engine,
    scope: str,
    identity,
    snapshot: RouteSnapshot,
    outcome: ValidatedRouteOutcome,
    correlation: UUID,
) -> AssignmentRouteView:
    """Persist computed route atomically under version and fence verification."""
    aid = snapshot.assignment_id
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        task = s.execute(
            select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not task:
            raise Problem(404, "not_found")
        if actor.role == "volunteer" and task.user_id != actor.user:
            raise Problem(404, "not_found")
        rs = s.execute(
            select(assignment_route_states).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        graph = s.execute(select(road_graphs).filter_by(disaster_id=scope, graph_id=scope)).first()
        at = stamp(now())

        stale_race = (
            not rs
            or not graph
            or task.version != snapshot.assignment_version
            or graph.graph_version != snapshot.graph_version
            or graph.hazard_version != snapshot.hazard_version
            or rs.calc_fence > snapshot.calc_fence
            or rs.route_version > snapshot.base_route_version
        )
        route_id = str(uuid4())
        next_v2_ver = (
            s.scalar(
                select(v2_routes.c.version)
                .filter_by(disaster_id=scope, assignment_id=aid)
                .order_by(v2_routes.c.version.desc())
                .limit(1)
            )
            or 0
        ) + 1
        v2_status = (
            "stale" if stale_race else ("feasible" if outcome.status == "feasible" else "blocked")
        )
        record_status = "superseded" if stale_race else outcome.status
        superseded_ref = rs.current_route_id if (stale_race and rs) else None
        route_geometry = _expand_route_geometry_tx(s, scope, outcome)

        s.execute(
            v2_routes.insert().values(
                disaster_id=scope,
                route_id=route_id,
                assignment_id=aid,
                version=next_v2_ver,
                graph_version=snapshot.graph_version,
                hazard_version=snapshot.hazard_version,
                status=v2_status,
                result_json=json.dumps(
                    {
                        "status": record_status,
                        "distance_m": outcome.distance_m,
                        "road_ids": list(outcome.road_ids),
                        "reason_code": outcome.reason_code,
                    }
                ),
                created_at=at,
            )
        )
        s.execute(
            route_records.insert().values(
                disaster_id=scope,
                route_id=route_id,
                assignment_id=aid,
                assignment_version=snapshot.assignment_version,
                route_version=next_v2_ver,
                graph_version=snapshot.graph_version,
                hazard_version=snapshot.hazard_version,
                calc_fence=snapshot.calc_fence,
                transport_mode=snapshot.transport_mode,
                vehicle_mass_kg=snapshot.vehicle_mass_kg,
                from_node_id=str(snapshot.from_node_id),
                to_node_id=str(snapshot.to_node_id),
                status=record_status,
                reason_code=outcome.reason_code,
                requires_manual_review=int(outcome.requires_manual_review),
                path_node_ids_json=json.dumps(list(outcome.path_node_ids)),
                road_ids_json=json.dumps(list(outcome.road_ids)),
                geometry_json=json.dumps(route_geometry),
                distance_m=outcome.distance_m,
                travel_time_s=outcome.travel_time_s,
                uncertainty_json=json.dumps(outcome.uncertainty),
                excluded_roads_json=json.dumps(list(outcome.excluded_roads)),
                warnings_json=json.dumps(list(outcome.warnings)),
                alternative_json=json.dumps(outcome.alternative) if outcome.alternative else None,
                snapshot_fingerprint=snapshot.fingerprint,
                algorithm_version=ALGORITHM_VERSION,
                simulation_mode=int(snapshot.simulation_mode),
                scenario_id=snapshot.scenario_id,
                superseded_route_id=superseded_ref,
                calculated_at=at,
            )
        )

        if stale_race:
            trace(s, scope, "route.superseded", route_id, correlation, actor.user)
            return _build_route_view(s, scope, aid, now(), superseded=True)

        req_ack = int(
            bool(rs.volunteer_ack_route_id and rs.volunteer_ack_route_id != route_id)
            or rs.requires_acknowledgement
        )
        s.execute(
            update(assignment_route_states)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .values(
                current_route_id=route_id,
                route_version=next_v2_ver,
                graph_version=snapshot.graph_version,
                hazard_version=snapshot.hazard_version,
                status=outcome.status,
                reason_code=outcome.reason_code,
                requires_manual_review=int(outcome.requires_manual_review),
                last_calculated_at=at,
                last_synced_at=at,
                requires_acknowledgement=req_ack,
                updated_at=at,
            )
        )
        s.execute(
            update(route_recalculation_jobs)
            .where(
                route_recalculation_jobs.c.disaster_id == scope,
                route_recalculation_jobs.c.assignment_id == aid,
                route_recalculation_jobs.c.status == "pending",
            )
            .values(status="completed", completed_at=at)
        )
        trace(s, scope, f"route.{outcome.status}", route_id, correlation, actor.user)
        return _build_route_view(s, scope, aid, now(), superseded=False)


def calculate_assignment_route(
    engine,
    settings: Settings,
    scope: str,
    assignment_id: UUID,
    identity,
    item: RouteCalculateRequest,
    correlation: UUID,
    *,
    runner: BoundedEngineRunner | None = None,
    loader: Any = _load,
    engine_fn: Any = None,
) -> AssignmentRouteView:
    if item.request_id is not None:
        fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()
        with reading(engine) as s:
            actor = authorize(s, scope, identity, "volunteer", "coordinator")
            prior = s.execute(
                select(commands).filter_by(disaster_id=scope, request_id=str(item.request_id))
            ).first()
            if prior:
                if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                    actor.user,
                    str(assignment_id),
                    "assignment.route_calculate",
                    fp,
                ):
                    raise Problem(409, "conflict")
                return AssignmentRouteView.model_validate_json(prior.result_json)

    snap = prepare_route_snapshot(
        engine,
        settings,
        scope,
        assignment_id,
        identity,
        include_precautionary_blocks=item.include_precautionary_blocks,
        as_of=item.as_of,
        loader=loader,
    )
    try:
        outcome = compute_route_plan(
            settings, snap, runner=runner, loader=loader, engine_fn=engine_fn
        )
    except EngineUnavailableError as exc:
        raise Problem(503, "engine_unavailable") from exc
    except EngineTimeoutError as exc:
        raise Problem(504, "request_timeout") from exc
    except EngineBusyError as exc:
        raise Problem(429, "rate_limited") from exc
    except (PermanentFailure, ValueError) as exc:
        raise Problem(422, "invalid_route_output") from exc

    view = commit_route_result(engine, scope, identity, snap, outcome, correlation)
    if item.request_id is not None and not view.superseded:
        with write(engine) as s:
            actor = authorize(s, scope, identity, "volunteer", "coordinator")
            fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()
            existing_cmd = s.execute(
                select(commands).filter_by(disaster_id=scope, request_id=str(item.request_id))
            ).first()
            if not existing_cmd:
                s.execute(
                    commands.insert().values(
                        disaster_id=scope,
                        request_id=str(item.request_id),
                        user_id=actor.user,
                        entity_id=str(assignment_id),
                        action="assignment.route_calculate",
                        fingerprint=fp,
                        result_json=view.model_dump_json(),
                    )
                )
    return view


def recalculate_pending_routes(
    engine,
    settings: Settings,
    scope: str,
    identity,
    correlation: UUID,
    *,
    runner: BoundedEngineRunner | None = None,
    loader: Any = _load,
) -> dict[str, Any]:
    with reading(engine) as s:
        authorize(s, scope, identity, "coordinator")
        pending_aids = list(
            dict.fromkeys(
                s.scalars(
                    select(route_recalculation_jobs.c.assignment_id)
                    .filter_by(disaster_id=scope, status="pending")
                    .order_by(route_recalculation_jobs.c.created_at)
                ).all()
            )
        )
    results = []
    for aid in pending_aids:
        view = calculate_assignment_route(
            engine,
            settings,
            scope,
            UUID(aid),
            identity,
            RouteCalculateRequest(schema_version=1),
            correlation,
            runner=runner,
            loader=loader,
        )
        results.append(
            {
                "assignment_id": aid,
                "status": view.status,
                "route_id": str(view.route_id) if view.route_id else None,
                "reason_code": view.reason_code,
            }
        )
    return {"schema_version": 1, "recalculated": results}


def acknowledge_assignment_route(
    engine, scope: str, assignment_id: UUID, identity, item: RouteAckRequest, correlation: UUID
) -> AssignmentRouteView:
    aid = str(assignment_id)
    rid = str(item.route_id)
    req_id = str(item.request_id)
    fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()

    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                aid,
                "assignment.route_ack",
                fp,
            ):
                raise Problem(409, "conflict")
            return AssignmentRouteView.model_validate_json(prior.result_json)

        task = s.execute(
            select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not task:
            raise Problem(404, "not_found")
        if actor.role == "volunteer" and task.user_id != actor.user:
            raise Problem(404, "not_found")
        if task.version != item.expected_version:
            raise Problem(409, "stale_version")
        rs = s.execute(
            select(assignment_route_states).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not rs or rs.current_route_id != rid:
            raise Problem(409, "stale_version")

        at = stamp(now())
        s.execute(
            update(assignment_route_states)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .values(
                volunteer_ack_at=at,
                volunteer_ack_route_id=rid,
                last_synced_at=at,
                requires_acknowledgement=0,
                updated_at=at,
            )
        )
        view = _build_route_view(s, scope, aid, now())
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=aid,
                action="assignment.route_ack",
                fingerprint=fp,
                result_json=view.model_dump_json(),
            )
        )
        trace(s, scope, "route.acknowledged", rid, correlation, actor.user)
        return view


def get_assignment_route(engine, scope: str, assignment_id: UUID, identity) -> AssignmentRouteView:
    aid = str(assignment_id)
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        task = s.execute(
            select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if not task:
            raise Problem(404, "not_found")
        if actor.role == "volunteer" and task.user_id != actor.user:
            raise Problem(404, "not_found")
        return _build_route_view(s, scope, aid, now())


def _build_route_view(
    s, scope: str, aid: str, cutoff: datetime, *, superseded: bool = False
) -> AssignmentRouteView:
    task = s.execute(select(assignments).filter_by(disaster_id=scope, assignment_id=aid)).first()
    rs = s.execute(
        select(assignment_route_states).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    if not rs:
        raise Problem(404, "not_found")
    rec = (
        s.execute(
            select(route_records).filter_by(disaster_id=scope, route_id=rs.current_route_id)
        ).first()
        if rs.current_route_id
        else None
    )
    hist_rows = s.execute(
        select(route_records)
        .filter_by(disaster_id=scope, assignment_id=aid)
        .order_by(route_records.c.route_version.desc())
        .limit(25)
    ).all()
    history = [
        {
            "route_id": h.route_id,
            "route_version": h.route_version,
            "graph_version": h.graph_version,
            "hazard_version": h.hazard_version,
            "status": h.status,
            "reason_code": h.reason_code,
            "distance_m": h.distance_m,
            "superseded_route_id": h.superseded_route_id,
            "calculated_at": h.calculated_at,
        }
        for h in hist_rows
    ]
    uncertainty = json.loads(rec.uncertainty_json) if rec else {}
    uncertainty.update(destination_basis="coordinator_selected_node", incident_site_verified=False)
    freshness = _route_freshness(
        rs.last_calculated_at,
        rs.status,
        uncertainty,
        cutoff,
    )
    warnings = json.loads(rec.warnings_json) if rec else []
    if rs.status == "stale":
        warnings.append(
            "Route marked stale after hazard or graph update; recalculate before dispatch."
        )
    if rs.requires_acknowledgement and task.status == "dispatched":
        warnings.append(
            "Volunteer has not acknowledged updated route status; offline device may hold stale cache."
        )
    caveat = (
        "Cached route reflects server state at last_synced_at only; "
        "server cannot confirm hazard delivery to offline volunteers without acknowledgement."
    )
    geom_list = json.loads(rec.geometry_json) if rec else []
    rids_list = json.loads(rec.road_ids_json) if rec else []
    if rs.status == "no_feasible_route" or not rec:
        geom_status: Literal["polyline", "straight_endpoints", "unavailable_no_coordinates"] = (
            "unavailable_no_coordinates"
        )
        route_feasibility: Literal[
            "polyline", "straight_endpoints", "coarse_zone_only", "staging_fallback", "not_routable"
        ] = "not_routable" if rs.status == "no_feasible_route" else "staging_fallback"
    elif not geom_list:
        geom_status = "unavailable_no_coordinates"
        route_feasibility = "coarse_zone_only"
    elif len(geom_list) > len(rids_list) + 1:
        geom_status = "polyline"
        route_feasibility = "polyline"
    else:
        geom_status = "straight_endpoints"
        route_feasibility = "straight_endpoints"

    return AssignmentRouteView(
        schema_version=1,
        assignment_id=UUID(aid),
        assignment_version=task.version,
        route_id=UUID(rs.current_route_id) if rs.current_route_id else None,
        route_version=rs.route_version,
        graph_version=rs.graph_version,
        hazard_version=rs.hazard_version,
        status=rs.status,
        reason_code=rs.reason_code,
        requires_manual_review=bool(rs.requires_manual_review),
        superseded=superseded,
        transport_mode=rs.transport_mode,
        vehicle_mass_kg=rs.vehicle_mass_kg,
        from_node_id=UUID(rs.from_node_id),
        to_node_id=UUID(rs.to_node_id),
        path_node_ids=[UUID(x) for x in json.loads(rec.path_node_ids_json)] if rec else [],
        road_ids=[UUID(x) for x in rids_list],
        geometry=geom_list,
        geometry_status=geom_status,
        routing_feasibility=route_feasibility,
        distance_m=rec.distance_m if rec else None,
        travel_time_s=None,
        travel_time_note=(
            "No segment timing data. A nominal mode speed alone cannot establish travel time."
            if rec
            else None
        ),
        alternative=json.loads(rec.alternative_json) if rec and rec.alternative_json else None,
        excluded_roads=[
            RouteExcludeItem(**e) for e in (json.loads(rec.excluded_roads_json) if rec else [])
        ],
        warnings=list(dict.fromkeys(warnings)),
        uncertainty=uncertainty,
        calculated_at=rs.last_calculated_at,
        server_as_of=stamp(cutoff),
        last_synced_at=rs.last_synced_at,
        freshness_status=freshness,
        volunteer_ack_at=rs.volunteer_ack_at,
        volunteer_ack_route_id=UUID(rs.volunteer_ack_route_id)
        if rs.volunteer_ack_route_id
        else None,
        requires_acknowledgement=bool(rs.requires_acknowledgement),
        offline_caveat=caveat,
        map_tiles_status="unavailable_degraded",
        simulation_mode=bool(rs.simulation_mode),
        scenario_id=rs.scenario_id,
        history=history,
    )
