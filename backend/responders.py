"""Responder mission lifecycle, availability, and consented foreground telemetry."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, field_validator
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.exc import IntegrityError

from backend.canonical import canonical_json
from backend.errors import Problem
from backend.inventory_ops import (
    AssignmentItemCustodyView,
    AssignmentLifecycle,
    _assignment_detail_tx,
    _verify_dispatch_route_gate,
)
from backend.logs import record
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import incidents, links, memberships, reports, users
from backend.persistence.v2 import assignments
from backend.persistence.v3 import changes, commands, credentials, grants
from backend.persistence.v4 import transitions
from backend.persistence.v5 import incident_intelligence_state
from backend.persistence.v6 import assignment_item_custody, assignment_states
from backend.persistence.v7 import assignment_route_states, road_nodes, route_records
from backend.persistence.v9 import (
    assignment_mission_events,
    assignment_mission_states,
    report_locations,
    responder_profiles,
    responder_telemetry_events,
    responder_telemetry_idempotency,
)
from backend.persistence.v10 import (
    mission_lifecycle_extensions,
    responder_active_missions,
    responder_telemetry_metadata,
)
from backend.schemas import V1, ClientTime, Model
from backend.security import Identity, authorize, reading
from backend.service import trace

Availability = Literal["available", "on_mission", "off_duty"]
SharingStatus = Literal["active", "stopped", "unavailable"]
LocationSource = Literal["gps", "manual", "network", "unknown"]
TransportMode = Literal["foot", "walking", "motorcycle", "car", "truck", "boat", "unknown"]
MissionStatus = Literal[
    "assigned",
    "acknowledged",
    "en_route",
    "arrived",
    "completed",
    "cancelled",
    "reconciliation_required",
]
PositionStatus = Literal["fresh", "stale", "last_known", "sharing_stopped", "unavailable"]

FRESH_SECONDS = 120
STALE_SECONDS = 300
MAX_FUTURE_SKEW = timedelta(seconds=120)
MAX_TELEMETRY_WINDOW = 50


def _digest_payload(payload: dict) -> str:
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _finite(val: float, name: str) -> float:
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite")
    return float(val)


class GeoPointView(Model):
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    location_status: Literal["reported", "unavailable"]
    observed_at: datetime | None = None


class MissionView(V1):
    assignment_id: UUID
    disaster_id: UUID
    incident_id: UUID
    plan_id: UUID
    volunteer_id: UUID
    assignment_status: Literal["planned", "dispatched", "completed", "cancelled"]
    lifecycle_status: AssignmentLifecycle
    mission_status: MissionStatus
    version: int
    mission_version: int
    acknowledged_at: datetime | None = None
    en_route_at: datetime | None = None
    arrived_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime
    incident_state: str
    urgency_score: float | None = None
    confidence_score: float | None = None
    priority_score: float | None = None
    estimated_people: int | None = None
    incident_location: GeoPointView
    incident_location_basis: Literal["reported_centroid", "unknown"] = "unknown"
    destination_basis: Literal["coordinator_selected_node", "unselected"] = "unselected"
    incident_site_verified: Literal[False] = False
    destination_node_id: UUID | None = None
    destination_location: GeoPointView | None = None
    route_status: str | None = None
    route_version: int | None = None
    route_requires_acknowledgement: bool = False
    routing_feasibility: Literal[
        "polyline", "straight_endpoints", "coarse_zone_only", "staging_fallback", "not_routable"
    ] = "not_routable"
    extended_status: str | None = None
    decline_reason: str | None = None
    reassignment_required: bool = False
    last_note: str | None = None
    items: list[AssignmentItemCustodyView]


class MissionListResponse(V1):
    disaster_id: UUID
    missions: list[MissionView]


class MissionAckRequest(V1):
    request_id: UUID
    expected_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    expected_mission_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    observed_at: ClientTime | None = None
    note: str | None = Field(None, min_length=1, max_length=512)


class MissionStatusRequest(V1):
    request_id: UUID
    status: Literal["en_route", "arrived", "held", "resumed", "aborted", "reassignment_required"]
    expected_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    expected_mission_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    observed_at: ClientTime | None = None
    override_reason: str | None = Field(None, min_length=3, max_length=512)
    reason: str | None = Field(None, min_length=3, max_length=512)
    note: str | None = Field(None, min_length=1, max_length=512)


class MissionDeclineRequest(V1):
    request_id: UUID
    expected_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    expected_mission_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    reason: str = Field(min_length=3, max_length=512, pattern=r"\S")
    observed_at: ClientTime | None = None


class ResponderAvailabilityRequest(V1):
    request_id: UUID
    availability: Availability
    transport_mode: TransportMode | None = None
    expected_version: StrictInt | None = Field(None, ge=1, le=2147483647)


class LocationSharingStartRequest(V1):
    request_id: UUID
    observed_at: ClientTime | None = None
    transport_mode: TransportMode | None = None


class LocationSharingStopRequest(V1):
    request_id: UUID
    observed_at: ClientTime | None = None
    clear_latest: StrictBool = False


class ResponderHeartbeatRequest(V1):
    request_id: UUID
    availability: Availability | None = None
    transport_mode: TransportMode | None = None
    observed_at: ClientTime | None = None


class ResponderProfileView(V1):
    disaster_id: UUID
    user_id: UUID
    availability: Availability | Literal["unknown"]
    availability_updated_at: datetime
    sharing_status: SharingStatus
    sharing_seq: int
    sharing_started_at: datetime | None = None
    sharing_stopped_at: datetime | None = None
    latest_event_id: UUID | None = None
    latest_assignment_id: UUID | None = None
    latest_latitude: float | None = None
    latest_longitude: float | None = None
    latest_accuracy_m: float | None = None
    latest_observed_at: datetime | None = None
    latest_received_at: datetime | None = None
    location_source: LocationSource = "unknown"
    transport_mode: TransportMode = "unknown"
    last_heartbeat_at: datetime | None = None
    latest_sharing_seq: int = 0
    latest_client_seq: int | None = None
    version: int
    updated_at: datetime


class TelemetrySubmitRequest(V1):
    event_id: UUID
    assignment_id: UUID | None = None
    latitude: float = Field(strict=True, ge=-90, le=90)
    longitude: float = Field(strict=True, ge=-180, le=180)
    accuracy_m: float = Field(strict=True, ge=0, le=1000000)
    observed_at: ClientTime
    sharing_active: StrictBool = True
    location_source: LocationSource = "unknown"
    transport_mode: TransportMode | None = None
    sharing_seq: StrictInt | None = Field(None, ge=1, le=2147483647)
    client_seq: StrictInt | None = Field(None, ge=0, le=2147483647)

    @field_validator("latitude", "longitude", "accuracy_m")
    @classmethod
    def check_finite(cls, value: float, info) -> float:
        return _finite(value, info.field_name)


class TelemetryIngestResult(V1):
    disaster_id: UUID
    user_id: UUID
    event_id: UUID
    assignment_id: UUID | None = None
    status: Literal["accepted", "duplicate", "ignored_stale", "rejected_sharing_stopped"]
    accepted_as_latest: bool
    rejection_reason: str | None = None
    sharing_status: SharingStatus
    position_status: PositionStatus
    location_source: LocationSource = "unknown"
    observed_at: datetime
    received_at: datetime


class ResponderPositionView(Model):
    user_id: UUID
    username: str
    availability: Availability | Literal["unknown"]
    sharing_status: SharingStatus
    position_status: PositionStatus
    assignment_id: UUID | None = None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    location_source: LocationSource = "unknown"
    transport_mode: TransportMode = "unknown"
    observed_at: datetime | None = None
    received_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    age_seconds: int | None = None


class ResponderPositionsResponse(V1):
    disaster_id: UUID
    retrieved_at: datetime
    positions: list[ResponderPositionView]


@dataclass(frozen=True)
class _RouteGateOpts:
    require_verified_route: bool = False
    override_reason: str | None = None


def incident_locations_tx(s, scope: str, incident_ids: list[str] | None = None) -> dict[str, dict]:
    """Compute conservative incident centroids and uncertainty from linked citizen SOS reports."""
    all_links = s.execute(
        select(links.c.event_id, links.c.incident_id, links.c.version)
        .filter_by(disaster_id=scope)
        .order_by(links.c.event_id, links.c.version)
    ).all()
    latest_link: dict[str, str | None] = {}
    for row in all_links:
        latest_link[row.event_id] = row.incident_id

    target_set = set(incident_ids) if incident_ids is not None else None
    event_to_inc = {
        ev: inc
        for ev, inc in latest_link.items()
        if inc and (target_set is None or inc in target_set)
    }
    if not event_to_inc:
        return {}

    rl = report_locations
    rows = s.execute(
        select(
            reports.c.event_id,
            reports.c.latitude,
            reports.c.longitude,
            reports.c.accuracy_m,
            reports.c.captured_at,
            rl.c.latitude.label("rl_lat"),
            rl.c.longitude.label("rl_lon"),
            rl.c.accuracy_m.label("rl_acc"),
            rl.c.location_captured_at.label("rl_cap"),
        )
        .select_from(
            reports.outerjoin(
                rl,
                (rl.c.disaster_id == reports.c.disaster_id) & (rl.c.event_id == reports.c.event_id),
            )
        )
        .where(reports.c.disaster_id == scope, reports.c.event_id.in_(list(event_to_inc.keys())))
    ).all()

    grouped: dict[str, list[tuple[float, float, float | None, str | None]]] = {}
    for r in rows:
        lat = r.rl_lat if r.rl_lat is not None else r.latitude
        lon = r.rl_lon if r.rl_lon is not None else r.longitude
        if lat is None or lon is None:
            continue
        acc = r.rl_acc if r.rl_acc is not None else r.accuracy_m
        cap = r.rl_cap or r.captured_at
        inc = event_to_inc[r.event_id]
        grouped.setdefault(inc, []).append((float(lat), float(lon), acc, cap))

    result: dict[str, dict] = {}
    for inc_id, pts in grouped.items():
        avg_lat = sum(p[0] for p in pts) / len(pts)
        avg_lon = sum(p[1] for p in pts) / len(pts)
        accs = [p[2] for p in pts if p[2] is not None]
        caps = [p[3] for p in pts if p[3]]
        result[inc_id] = {
            "latitude": round(avg_lat, 7),
            "longitude": round(avg_lon, 7),
            "accuracy_m": max(accs) if accs else None,
            "observed_at": max(caps) if caps else None,
            "location_status": "reported",
        }
    return result


def _derive_mission_status(task, st_row) -> MissionStatus:
    lifecycle = st_row.lifecycle_status if st_row else None
    if lifecycle == "fully_delivered" or task.status == "completed":
        return "completed"
    if lifecycle in ("cancelled", "failed", "returned") or task.status == "cancelled":
        return "cancelled"
    if lifecycle == "reconciliation_required":
        return "reconciliation_required"
    return "assigned"


def _ensure_mission_row(s, scope: str, task, st_row, at: str):
    ms = s.execute(
        select(assignment_mission_states).filter_by(
            disaster_id=scope, assignment_id=task.assignment_id
        )
    ).first()
    if ms:
        return ms
    derived = _derive_mission_status(task, st_row)
    s.execute(
        assignment_mission_states.insert().values(
            disaster_id=scope,
            assignment_id=task.assignment_id,
            owner_user_id=task.user_id,
            mission_status=derived,
            version=1,
            completed_at=at if derived == "completed" else None,
            updated_at=at,
        )
    )
    return s.execute(
        select(assignment_mission_states).filter_by(
            disaster_id=scope, assignment_id=task.assignment_id
        )
    ).first()


def _ensure_telemetry_meta_row(s, scope: str, user_id: str, at: str):
    row = s.execute(
        select(responder_telemetry_metadata).filter_by(disaster_id=scope, user_id=user_id)
    ).first()
    if row:
        return row
    s.execute(
        responder_telemetry_metadata.insert().values(
            disaster_id=scope,
            user_id=user_id,
            latest_location_source="unknown",
            transport_mode="unknown",
            last_heartbeat_at=None,
            latest_sharing_seq=0,
            latest_client_seq=None,
            updated_at=at,
        )
    )
    return s.execute(
        select(responder_telemetry_metadata).filter_by(disaster_id=scope, user_id=user_id)
    ).first()


def _upsert_mission_extension_tx(
    s,
    scope: str,
    aid: str,
    *,
    extended_status: str,
    at: str,
    actor_id: str | None = None,
    previous_active_status: str | None = None,
    reason: str | None = None,
) -> None:
    ext = s.execute(
        select(mission_lifecycle_extensions).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    if ext:
        s.execute(
            update(mission_lifecycle_extensions)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .values(
                extended_status=extended_status,
                previous_active_status=previous_active_status,
                reason=reason if reason is not None else ext.reason,
                updated_by=actor_id,
                version=ext.version + 1,
                updated_at=at,
            )
        )
    else:
        s.execute(
            mission_lifecycle_extensions.insert().values(
                disaster_id=scope,
                assignment_id=aid,
                extended_status=extended_status,
                previous_active_status=previous_active_status,
                reason=reason,
                updated_by=actor_id,
                version=1,
                updated_at=at,
            )
        )


def guard_mission_work(s, scope: str, aid: str):
    state = s.scalar(
        select(mission_lifecycle_extensions.c.extended_status).filter_by(
            disaster_id=scope, assignment_id=aid
        )
    )
    if state in ("held", "declined", "aborted", "reassignment_required"):
        raise Problem(409, "mission_inactive")


def accept_on_pickup(s, scope, task, custody, actor, request_id, at, correlation):
    """Legacy clients can take custody without a separate acknowledge call."""
    aid = task.assignment_id
    guard_mission_work(s, scope, aid)
    ms = _ensure_mission_row(s, scope, task, custody, at)
    if ms.mission_status not in ("assigned", "acknowledged", "en_route", "arrived"):
        raise Problem(409, "invalid_transition")
    if (
        s.scalar(
            select(responder_profiles.c.availability).filter_by(
                disaster_id=scope, user_id=task.user_id
            )
        )
        == "off_duty"
    ):
        raise Problem(409, "responder_off_duty")
    status = "acknowledged" if ms.mission_status == "assigned" else ms.mission_status
    _acquire_active_mission_lock_tx(s, scope, task.user_id, aid, status, at)
    if ms.mission_status == "assigned":
        s.execute(
            update(assignment_mission_states)
            .filter_by(disaster_id=scope, assignment_id=aid, version=ms.version)
            .values(
                mission_status=status, acknowledged_at=at, version=ms.version + 1, updated_at=at
            )
        )
        s.execute(
            assignment_mission_events.insert().values(
                disaster_id=scope,
                request_id=request_id,
                assignment_id=aid,
                actor_id=actor.user,
                from_status="assigned",
                to_status=status,
                mission_version=ms.version + 1,
                observed_at=at,
                recorded_at=at,
                note="Accepted at pickup",
            )
        )
        trace(s, scope, "mission.accepted_at_pickup", aid, correlation, actor.user)


def _acquire_active_mission_lock_tx(
    s, scope: str, responder_id: str, aid: str, m_status: str, at: str
) -> None:
    existing = s.execute(
        select(responder_active_missions).filter_by(disaster_id=scope, user_id=responder_id)
    ).first()
    if existing and existing.assignment_id != aid:
        other_ms = s.execute(
            select(assignment_mission_states.c.mission_status).filter_by(
                disaster_id=scope, assignment_id=existing.assignment_id
            )
        ).scalar_one_or_none()
        other_st = s.execute(
            select(assignment_states.c.lifecycle_status).filter_by(
                disaster_id=scope, assignment_id=existing.assignment_id
            )
        ).scalar_one_or_none()
        if other_ms in ("acknowledged", "en_route", "arrived") and other_st not in (
            "cancelled",
            "failed",
            "fully_delivered",
            "returned",
            "reconciliation_required",
        ):
            raise Problem(409, "responder_already_on_mission")
        # Stale lock from completed/cancelled assignment is cleared before claiming new mission.
        s.execute(
            delete(responder_active_missions).where(
                responder_active_missions.c.disaster_id == scope,
                responder_active_missions.c.user_id == responder_id,
                responder_active_missions.c.assignment_id == existing.assignment_id,
            )
        )
        existing = None
    if existing:
        s.execute(
            update(responder_active_missions)
            .filter_by(disaster_id=scope, user_id=responder_id, assignment_id=aid)
            .values(mission_status=m_status)
        )
        return
    try:
        with s.begin_nested():
            s.execute(
                responder_active_missions.insert().values(
                    disaster_id=scope,
                    user_id=responder_id,
                    assignment_id=aid,
                    mission_status=m_status,
                    acquired_at=at,
                )
            )
    except IntegrityError as exc:
        raise Problem(409, "responder_already_on_mission") from exc


def release_active_mission_lock_tx(s, scope: str, aid: str) -> None:
    s.execute(
        delete(responder_active_missions).where(
            responder_active_missions.c.disaster_id == scope,
            responder_active_missions.c.assignment_id == aid,
        )
    )


def _ensure_profile_row(s, scope: str, user_id: str, at: str):
    row = s.execute(
        select(responder_profiles).filter_by(disaster_id=scope, user_id=user_id)
    ).first()
    if row:
        return row
    s.execute(
        responder_profiles.insert().values(
            disaster_id=scope,
            user_id=user_id,
            availability="available",
            availability_updated_at=at,
            sharing_status="unavailable",
            sharing_seq=0,
            version=1,
            updated_at=at,
        )
    )
    return s.execute(
        select(responder_profiles).filter_by(disaster_id=scope, user_id=user_id)
    ).first()


def _mission_view_tx(
    s,
    scope: str,
    task,
    *,
    inc_locs: dict[str, dict] | None = None,
) -> MissionView:
    aid = task.assignment_id
    detail = _assignment_detail_tx(s, scope, aid)
    ms = s.execute(
        select(assignment_mission_states).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    if ms:
        m_status: MissionStatus = ms.mission_status
        m_ver = ms.version
        ack_at = _parse_iso(ms.acknowledged_at)
        en_at = _parse_iso(ms.en_route_at)
        arr_at = _parse_iso(ms.arrived_at)
        comp_at = _parse_iso(ms.completed_at)
        last_note = ms.last_note
        updated_at = datetime.fromisoformat(ms.updated_at)
    else:
        st_row = s.execute(
            select(assignment_states).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        m_status = _derive_mission_status(task, st_row)
        m_ver = 1
        ack_at = en_at = arr_at = None
        comp_at = datetime.fromisoformat(task.updated_at) if m_status == "completed" else None
        last_note = None
        updated_at = datetime.fromisoformat(task.updated_at)

    inc = s.execute(
        select(incidents).filter_by(disaster_id=scope, incident_id=task.incident_id)
    ).first()
    phase = s.execute(
        select(transitions.c.status)
        .filter_by(disaster_id=scope, incident_id=task.incident_id)
        .order_by(transitions.c.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    inc_state = phase or ("resolved" if inc and inc.status == "closed" else "reported")
    intel = s.execute(
        select(incident_intelligence_state).filter_by(
            disaster_id=scope, incident_id=task.incident_id
        )
    ).first()

    if inc_locs is None:
        inc_locs = incident_locations_tx(s, scope, [task.incident_id])
    iloc = inc_locs.get(task.incident_id)
    incident_geo = GeoPointView(
        latitude=iloc["latitude"] if iloc else None,
        longitude=iloc["longitude"] if iloc else None,
        accuracy_m=iloc["accuracy_m"] if iloc else None,
        location_status="reported" if iloc else "unavailable",
        observed_at=_parse_iso(iloc["observed_at"]) if iloc and iloc["observed_at"] else None,
    )

    rs = s.execute(
        select(assignment_route_states).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    dest_geo: GeoPointView | None = None
    dest_node_id: UUID | None = None
    routing_feasibility: Literal[
        "polyline", "straight_endpoints", "coarse_zone_only", "staging_fallback", "not_routable"
    ] = "not_routable"
    if rs and rs.to_node_id:
        dest_node_id = UUID(rs.to_node_id)
        node = s.execute(
            select(road_nodes).filter_by(disaster_id=scope, node_id=rs.to_node_id)
        ).first()
        if node:
            has_coords = node.latitude is not None and node.longitude is not None
            dest_geo = GeoPointView(
                latitude=node.latitude,
                longitude=node.longitude,
                accuracy_m=node.accuracy_m,
                location_status="reported" if has_coords else "unavailable",
                observed_at=_parse_iso(node.updated_at) if has_coords else None,
            )
    if rs is None:
        routing_feasibility = "staging_fallback" if iloc else "not_routable"
    elif rs.status == "no_feasible_route":
        routing_feasibility = "not_routable"
    elif rs.current_route_id:
        rrec = s.execute(
            select(route_records.c.geometry_json, route_records.c.road_ids_json).filter_by(
                disaster_id=scope, route_id=rs.current_route_id
            )
        ).first()
        geom = json.loads(rrec.geometry_json) if rrec and rrec.geometry_json else []
        rids = json.loads(rrec.road_ids_json) if rrec and rrec.road_ids_json else []
        if not geom:
            routing_feasibility = "coarse_zone_only"
        elif len(geom) > len(rids) + 1:
            routing_feasibility = "polyline"
        else:
            routing_feasibility = "straight_endpoints"

    ext_row = s.execute(
        select(mission_lifecycle_extensions).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    ext_status = ext_row.extended_status if ext_row else m_status
    if ext_row is None and detail.lifecycle_status in ("picked_up", "partially_delivered"):
        ext_status = detail.lifecycle_status

    return MissionView(
        schema_version=1,
        assignment_id=UUID(aid),
        disaster_id=UUID(scope),
        incident_id=UUID(task.incident_id),
        plan_id=UUID(task.plan_id),
        volunteer_id=UUID(task.user_id),
        assignment_status=detail.status,
        lifecycle_status=detail.lifecycle_status,
        mission_status=m_status,
        version=detail.version,
        mission_version=m_ver,
        acknowledged_at=ack_at,
        en_route_at=en_at,
        arrived_at=arr_at,
        completed_at=comp_at,
        updated_at=updated_at,
        incident_state=inc_state,
        urgency_score=intel.urgency_score if intel else None,
        confidence_score=intel.confidence_score if intel else None,
        priority_score=intel.priority_score if intel else None,
        estimated_people=intel.people_estimate if intel else None,
        incident_location=incident_geo,
        incident_location_basis="reported_centroid" if iloc else "unknown",
        destination_basis="coordinator_selected_node" if dest_node_id else "unselected",
        destination_node_id=dest_node_id,
        destination_location=dest_geo,
        route_status=rs.status if rs else None,
        route_version=rs.route_version if rs else None,
        route_requires_acknowledgement=bool(rs.requires_acknowledgement) if rs else False,
        routing_feasibility=routing_feasibility,
        extended_status=ext_status,
        decline_reason=ext_row.reason
        if ext_row and ext_row.extended_status == "declined"
        else None,
        reassignment_required=bool(
            (
                ext_row
                and ext_row.extended_status in ("declined", "reassignment_required", "aborted")
            )
            or m_status == "reconciliation_required"
        ),
        last_note=last_note,
        items=detail.items,
    )


def _check_mission_access(s, scope: str, aid: str, actor):
    task = s.execute(select(assignments).filter_by(disaster_id=scope, assignment_id=aid)).first()
    if not task:
        raise Problem(404, "not_found")
    if actor.role == "volunteer" and task.user_id != actor.user:
        reassigned = s.scalar(
            select(changes.c.request_id)
            .filter_by(disaster_id=scope, assignment_id=aid, old_user=actor.user)
            .limit(1)
        )
        if reassigned:
            raise Problem(409, "assignment_reassigned")
        raise Problem(404, "not_found")
    return task


def _run_mission_command(
    engine: Engine,
    scope: str,
    aid: str,
    identity: Identity,
    action: str,
    request_id: UUID,
    payload: dict,
    correlation: UUID,
    apply_fn,
) -> MissionView:
    req_id = str(request_id)
    fp = _digest_payload(payload)
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                aid,
                action,
                fp,
            ):
                raise Problem(409, "conflict")
            return MissionView.model_validate_json(prior.result_json)
        outcome = apply_fn(s, scope, actor, req_id)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                action=action,
                entity_id=aid,
                fingerprint=fp,
                result_json=outcome.model_dump_json(),
            )
        )
    record(action, correlation, disaster_id=scope, entity_id=aid)
    return outcome


def list_missions(
    engine: Engine,
    scope: str,
    identity: Identity,
    *,
    volunteer_id: UUID | None = None,
    mission_status: MissionStatus | None = None,
) -> MissionListResponse:
    """List responder missions scoped strictly by ownership and disaster."""
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        q = select(assignments).filter_by(disaster_id=scope)
        if actor.role == "volunteer":
            q = q.where(assignments.c.user_id == actor.user)
        elif volunteer_id is not None:
            q = q.where(assignments.c.user_id == str(volunteer_id))
        q = q.order_by(assignments.c.updated_at.desc(), assignments.c.assignment_id)
        rows = s.execute(q).all()
        inc_ids = list({r.incident_id for r in rows})
        inc_locs = incident_locations_tx(s, scope, inc_ids) if inc_ids else {}
        out: list[MissionView] = []
        for task in rows:
            view = _mission_view_tx(s, scope, task, inc_locs=inc_locs)
            if mission_status is not None and view.mission_status != mission_status:
                continue
            out.append(view)
        return MissionListResponse(schema_version=1, disaster_id=UUID(scope), missions=out)


def get_mission(engine: Engine, scope: str, assignment_id: UUID, identity: Identity) -> MissionView:
    """Fetch one mission detail if caller is assigned volunteer or coordinator."""
    aid = str(assignment_id)
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        task = _check_mission_access(s, scope, aid, actor)
        return _mission_view_tx(s, scope, task)


def acknowledge_mission(
    engine: Engine,
    scope: str,
    assignment_id: UUID,
    identity: Identity,
    item: MissionAckRequest,
    correlation: UUID,
) -> MissionView:
    """Acknowledge assignment without implicitly picking up inventory custody."""
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task = _check_mission_access(s, sc, aid, actor)
        if actor.role != "volunteer":
            raise Problem(403, "forbidden")
        if item.expected_version is not None and task.version != item.expected_version:
            raise Problem(409, "stale_version")
        st_row = s.execute(
            select(assignment_states).filter_by(disaster_id=sc, assignment_id=aid)
        ).first()
        at_dt = now()
        at = stamp(at_dt)
        ms = _ensure_mission_row(s, sc, task, st_row, at)
        if (
            item.expected_mission_version is not None
            and ms.version != item.expected_mission_version
        ):
            raise Problem(409, "stale_version")
        if (
            st_row
            and st_row.lifecycle_status
            in (
                "cancelled",
                "failed",
                "returned",
                "fully_delivered",
                "held",
                "reconciliation_required",
            )
        ) or ms.mission_status != "assigned":
            raise Problem(409, "invalid_transition")

        prof = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=task.user_id)
        ).first()
        if prof and prof.availability == "off_duty" and actor.role == "volunteer":
            raise Problem(409, "responder_off_duty")
        _acquire_active_mission_lock_tx(s, sc, task.user_id, aid, "acknowledged", at)

        obs = stamp(item.observed_at) if item.observed_at else at
        new_ver = ms.version + 1
        updated = s.execute(
            update(assignment_mission_states)
            .filter_by(disaster_id=sc, assignment_id=aid, version=ms.version)
            .values(
                mission_status="acknowledged",
                acknowledged_at=at,
                last_note=item.note if item.note is not None else ms.last_note,
                version=new_ver,
                updated_at=at,
            )
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        _upsert_mission_extension_tx(
            s, sc, aid, extended_status="acknowledged", at=at, actor_id=actor.user, reason=item.note
        )
        s.execute(
            assignment_mission_events.insert().values(
                disaster_id=sc,
                request_id=req_id,
                assignment_id=aid,
                actor_id=actor.user,
                from_status=ms.mission_status,
                to_status="acknowledged",
                mission_version=new_ver,
                observed_at=obs,
                recorded_at=at,
                note=item.note,
            )
        )
        trace(s, sc, "mission.acknowledged", aid, correlation, actor.user)
        return _mission_view_tx(s, sc, task)

    return _run_mission_command(
        engine,
        scope,
        aid,
        identity,
        "mission.acknowledged",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def decline_mission(
    engine: Engine,
    scope: str,
    assignment_id: UUID,
    identity: Identity,
    item: MissionDeclineRequest,
    correlation: UUID,
) -> MissionView:
    """Explicitly decline an un-picked-up mission without freeing inventory or silent drops."""
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task = _check_mission_access(s, sc, aid, actor)
        if item.expected_version is not None and task.version != item.expected_version:
            raise Problem(409, "stale_version")
        st_row = s.execute(
            select(assignment_states).filter_by(disaster_id=sc, assignment_id=aid)
        ).first()
        at = stamp(now())
        ms = _ensure_mission_row(s, sc, task, st_row, at)
        if (
            item.expected_mission_version is not None
            and ms.version != item.expected_mission_version
        ):
            raise Problem(409, "stale_version")
        if ms.mission_status not in ("assigned", "acknowledged") or (
            st_row
            and st_row.lifecycle_status
            in ("cancelled", "failed", "returned", "fully_delivered", "reconciliation_required")
        ):
            raise Problem(409, "invalid_transition")
        cust = s.execute(
            select(assignment_item_custody).filter_by(disaster_id=sc, assignment_id=aid)
        ).all()
        if any(c.picked_up_qty > 0 or c.in_transit_qty > 0 for c in cust):
            raise Problem(409, "custody_in_transit")

        obs = stamp(item.observed_at) if item.observed_at else at
        new_ver = ms.version + 1
        updated = s.execute(
            update(assignment_mission_states)
            .filter_by(disaster_id=sc, assignment_id=aid, version=ms.version)
            .values(
                mission_status="reconciliation_required",
                last_note=item.reason,
                version=new_ver,
                updated_at=at,
            )
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        release_active_mission_lock_tx(s, sc, aid)
        _upsert_mission_extension_tx(
            s,
            sc,
            aid,
            extended_status="declined",
            at=at,
            actor_id=actor.user,
            previous_active_status=ms.mission_status,
            reason=item.reason,
        )
        s.execute(
            assignment_mission_events.insert().values(
                disaster_id=sc,
                request_id=req_id,
                assignment_id=aid,
                actor_id=actor.user,
                from_status=ms.mission_status,
                to_status="reconciliation_required",
                mission_version=new_ver,
                observed_at=obs,
                recorded_at=at,
                note=f"declined: {item.reason}"[:512],
            )
        )
        trace(s, sc, "mission.declined", aid, correlation, actor.user)
        return _mission_view_tx(s, sc, task)

    return _run_mission_command(
        engine,
        scope,
        aid,
        identity,
        "mission.declined",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def update_mission_status(
    engine: Engine,
    scope: str,
    assignment_id: UUID,
    identity: Identity,
    item: MissionStatusRequest,
    correlation: UUID,
) -> MissionView:
    """Advance responder mission lifecycle with route safety gates, hold/resume, and abort recovery."""
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task = _check_mission_access(s, sc, aid, actor)
        if item.expected_version is not None and task.version != item.expected_version:
            raise Problem(409, "stale_version")
        st_row = s.execute(
            select(assignment_states).filter_by(disaster_id=sc, assignment_id=aid)
        ).first()
        at_dt = now()
        at = stamp(at_dt)
        ms = _ensure_mission_row(s, sc, task, st_row, at)
        ext = s.execute(
            select(mission_lifecycle_extensions).filter_by(disaster_id=sc, assignment_id=aid)
        ).first()
        if (
            item.expected_mission_version is not None
            and ms.version != item.expected_mission_version
        ):
            raise Problem(409, "stale_version")
        if st_row and st_row.lifecycle_status in (
            "cancelled",
            "failed",
            "returned",
            "fully_delivered",
            "reconciliation_required",
        ):
            raise Problem(409, "invalid_transition")
        if st_row and st_row.lifecycle_status == "held" and item.status in ("en_route", "arrived"):
            raise Problem(409, "invalid_transition")

        obs = stamp(item.observed_at) if item.observed_at else at
        new_ver = ms.version + 1
        target_ext = item.status
        prev_ext = ext.extended_status if ext else ms.mission_status

        if item.status == "held":
            if ms.mission_status not in ("acknowledged", "en_route", "arrived") or (
                ext and ext.extended_status == "held"
            ):
                raise Problem(409, "invalid_transition")
            vals = {
                "version": new_ver,
                "updated_at": at,
                **({"last_note": item.reason or item.note} if (item.reason or item.note) else {}),
            }
            event_to = ms.mission_status
            _acquire_active_mission_lock_tx(s, sc, task.user_id, aid, "held", at)
        elif item.status == "resumed":
            if not ext or ext.extended_status != "held" or not ext.previous_active_status:
                raise Problem(409, "invalid_transition")
            resumed_to = ms.mission_status
            if resumed_to in ("en_route", "arrived"):
                rs = s.execute(
                    select(assignment_route_states).filter_by(disaster_id=sc, assignment_id=aid)
                ).first()
                if rs is not None or (
                    st_row and st_row.lifecycle_status in ("picked_up", "in_transit")
                ):
                    _verify_dispatch_route_gate(
                        s,
                        sc,
                        aid,
                        actor,
                        _RouteGateOpts(
                            require_verified_route=False, override_reason=item.override_reason
                        ),
                        correlation,
                    )
            _acquire_active_mission_lock_tx(s, sc, task.user_id, aid, resumed_to, at)
            target_ext = ext.previous_active_status
            event_to = resumed_to
            prev_ext = None
            vals = {
                "mission_status": resumed_to,
                "version": new_ver,
                "updated_at": at,
                **({"last_note": item.note or item.reason} if (item.note or item.reason) else {}),
            }
        elif item.status in ("aborted", "reassignment_required"):
            if ms.mission_status not in ("assigned", "acknowledged", "en_route", "arrived"):
                raise Problem(409, "invalid_transition")
            cust = s.execute(
                select(assignment_item_custody).filter_by(disaster_id=sc, assignment_id=aid)
            ).all()
            in_transit = any(c.in_transit_qty > 0 for c in cust)
            event_to = "reconciliation_required"
            release_active_mission_lock_tx(s, sc, aid)
            if in_transit and st_row and st_row.lifecycle_status != "reconciliation_required":
                s.execute(
                    update(assignment_states)
                    .filter_by(disaster_id=sc, assignment_id=aid)
                    .values(
                        lifecycle_status="reconciliation_required",
                        reconciliation_reason=(item.reason or item.note or item.status)[:512],
                        version=st_row.version + 1,
                        updated_at=at,
                    )
                )
            vals = {
                "mission_status": "reconciliation_required",
                "version": new_ver,
                "updated_at": at,
                "last_note": (item.reason or item.note or item.status)[:512],
            }
        else:
            if ext and ext.extended_status == "held":
                raise Problem(409, "invalid_transition")
            expected_prior = "acknowledged" if item.status == "en_route" else "en_route"
            if ms.mission_status != expected_prior:
                raise Problem(409, "invalid_transition")
            if item.status == "en_route":
                rs = s.execute(
                    select(assignment_route_states).filter_by(disaster_id=sc, assignment_id=aid)
                ).first()
                if rs is not None or (
                    st_row and st_row.lifecycle_status in ("picked_up", "in_transit")
                ):
                    _verify_dispatch_route_gate(
                        s,
                        sc,
                        aid,
                        actor,
                        _RouteGateOpts(
                            require_verified_route=False, override_reason=item.override_reason
                        ),
                        correlation,
                    )
            _acquire_active_mission_lock_tx(s, sc, task.user_id, aid, item.status, at)
            event_to = item.status
            vals = {
                "mission_status": item.status,
                "version": new_ver,
                "updated_at": at,
            }
            if item.note is not None:
                vals["last_note"] = item.note
            if item.status == "en_route":
                vals["en_route_at"] = at
            else:
                vals["arrived_at"] = at

        updated = s.execute(
            update(assignment_mission_states)
            .filter_by(disaster_id=sc, assignment_id=aid, version=ms.version)
            .values(**vals)
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        _upsert_mission_extension_tx(
            s,
            sc,
            aid,
            extended_status=target_ext,
            at=at,
            actor_id=actor.user,
            previous_active_status=prev_ext if item.status == "held" else None,
            reason=item.reason or item.note,
        )
        s.execute(
            assignment_mission_events.insert().values(
                disaster_id=sc,
                request_id=req_id,
                assignment_id=aid,
                actor_id=actor.user,
                from_status=ms.mission_status,
                to_status=event_to,
                mission_version=new_ver,
                observed_at=obs,
                recorded_at=at,
                note=item.note or item.reason,
            )
        )
        trace(s, sc, f"mission.{item.status}", aid, correlation, actor.user)
        return _mission_view_tx(s, sc, task)

    return _run_mission_command(
        engine,
        scope,
        aid,
        identity,
        f"mission.{item.status}",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def _profile_view(scope: str, row, meta=None) -> ResponderProfileView:
    return ResponderProfileView(
        schema_version=1,
        disaster_id=UUID(scope),
        user_id=UUID(row.user_id),
        availability=row.availability
        if (meta and meta.availability_declared_at) or row.availability != "available"
        else "unknown",
        availability_updated_at=datetime.fromisoformat(row.availability_updated_at),
        sharing_status=row.sharing_status,
        sharing_seq=row.sharing_seq,
        sharing_started_at=_parse_iso(row.sharing_started_at),
        sharing_stopped_at=_parse_iso(row.sharing_stopped_at),
        latest_event_id=UUID(row.latest_event_id) if row.latest_event_id else None,
        latest_assignment_id=UUID(row.latest_assignment_id) if row.latest_assignment_id else None,
        latest_latitude=row.latest_latitude,
        latest_longitude=row.latest_longitude,
        latest_accuracy_m=row.latest_accuracy_m,
        latest_observed_at=_parse_iso(row.latest_observed_at),
        latest_received_at=_parse_iso(row.latest_received_at),
        location_source=meta.latest_location_source if meta else "unknown",
        transport_mode=meta.transport_mode if meta else "unknown",
        last_heartbeat_at=_parse_iso(meta.last_heartbeat_at) if meta else None,
        latest_sharing_seq=meta.latest_sharing_seq if meta else 0,
        latest_client_seq=meta.latest_client_seq if meta else None,
        version=row.version,
        updated_at=datetime.fromisoformat(row.updated_at),
    )


def get_my_profile(engine: Engine, scope: str, identity: Identity) -> ResponderProfileView:
    """Return responder availability and sharing status for authenticated responder."""
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        at = stamp(now())
        row = _ensure_profile_row(s, scope, actor.user, at)
        meta = s.execute(
            select(responder_telemetry_metadata).filter_by(disaster_id=scope, user_id=actor.user)
        ).first()
        return _profile_view(scope, row, meta)


def _run_profile_command(
    engine: Engine,
    scope: str,
    identity: Identity,
    action: str,
    request_id: UUID,
    payload: dict,
    correlation: UUID,
    apply_fn,
) -> ResponderProfileView:
    req_id = str(request_id)
    fp = _digest_payload(payload)
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                actor.user,
                action,
                fp,
            ):
                raise Problem(409, "conflict")
            return ResponderProfileView.model_validate_json(prior.result_json)
        outcome = apply_fn(s, scope, actor)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                action=action,
                entity_id=actor.user,
                fingerprint=fp,
                result_json=outcome.model_dump_json(),
            )
        )
    record(action, correlation, disaster_id=scope, entity_id=actor.user)
    return outcome


def set_my_availability(
    engine: Engine,
    scope: str,
    identity: Identity,
    item: ResponderAvailabilityRequest,
    correlation: UUID,
) -> ResponderProfileView:
    def apply(s, sc, actor):
        at = stamp(now())
        row = _ensure_profile_row(s, sc, actor.user, at)
        if item.expected_version is not None and row.version != item.expected_version:
            raise Problem(409, "stale_version")
        updated = s.execute(
            update(responder_profiles)
            .filter_by(disaster_id=sc, user_id=actor.user, version=row.version)
            .values(
                availability=item.availability,
                availability_updated_at=at,
                version=row.version + 1,
                updated_at=at,
            )
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        _ensure_telemetry_meta_row(s, sc, actor.user, at)
        m_vals: dict[str, object] = {"last_heartbeat_at": at, "updated_at": at}
        if item.transport_mode is not None:
            m_vals["transport_mode"] = item.transport_mode
        if item.availability is not None:
            m_vals["availability_declared_at"] = at
        s.execute(
            update(responder_telemetry_metadata)
            .filter_by(disaster_id=sc, user_id=actor.user)
            .values(**m_vals)
        )
        trace(s, sc, "responder.availability", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        meta_ref = s.execute(
            select(responder_telemetry_metadata).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed, meta_ref)

    return _run_profile_command(
        engine,
        scope,
        identity,
        "responder.availability",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def record_heartbeat(
    engine: Engine,
    scope: str,
    identity: Identity,
    item: ResponderHeartbeatRequest,
    correlation: UUID,
) -> ResponderProfileView:
    def apply(s, sc, actor):
        at_dt = now()
        at = stamp(at_dt)
        if item.observed_at and item.observed_at > at_dt + MAX_FUTURE_SKEW:
            raise Problem(422, "future_timestamp")
        row = _ensure_profile_row(s, sc, actor.user, at)
        _ensure_telemetry_meta_row(s, sc, actor.user, at)
        if item.availability is not None:
            s.execute(
                update(responder_profiles)
                .filter_by(disaster_id=sc, user_id=actor.user, version=row.version)
                .values(
                    availability=item.availability,
                    availability_updated_at=at,
                    version=row.version + 1,
                    updated_at=at,
                )
            )
        m_vals: dict[str, object] = {"last_heartbeat_at": at, "updated_at": at}
        if item.transport_mode is not None:
            m_vals["transport_mode"] = item.transport_mode
        if item.availability is not None:
            m_vals["availability_declared_at"] = at
        s.execute(
            update(responder_telemetry_metadata)
            .filter_by(disaster_id=sc, user_id=actor.user)
            .values(**m_vals)
        )
        trace(s, sc, "responder.heartbeat", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        meta_ref = s.execute(
            select(responder_telemetry_metadata).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed, meta_ref)

    return _run_profile_command(
        engine,
        scope,
        identity,
        "responder.heartbeat",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def start_location_sharing(
    engine: Engine,
    scope: str,
    identity: Identity,
    item: LocationSharingStartRequest,
    correlation: UUID,
) -> ResponderProfileView:
    def apply(s, sc, actor):
        at_dt = now()
        at = stamp(at_dt)
        if item.observed_at and item.observed_at > at_dt + MAX_FUTURE_SKEW:
            raise Problem(422, "future_timestamp")
        row = _ensure_profile_row(s, sc, actor.user, at)
        started_at = stamp(item.observed_at) if item.observed_at else at
        updated = s.execute(
            update(responder_profiles)
            .filter_by(disaster_id=sc, user_id=actor.user, version=row.version)
            .values(
                sharing_status="active",
                sharing_seq=row.sharing_seq + 1,
                sharing_started_at=started_at,
                sharing_stopped_at=None,
                version=row.version + 1,
                updated_at=at,
            )
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        _ensure_telemetry_meta_row(s, sc, actor.user, at)
        m_vals: dict[str, object] = {"last_heartbeat_at": at, "updated_at": at}
        if item.transport_mode is not None:
            m_vals["transport_mode"] = item.transport_mode
        s.execute(
            update(responder_telemetry_metadata)
            .filter_by(disaster_id=sc, user_id=actor.user)
            .values(**m_vals)
        )
        trace(s, sc, "responder.sharing_started", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        meta_ref = s.execute(
            select(responder_telemetry_metadata).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed, meta_ref)

    return _run_profile_command(
        engine,
        scope,
        identity,
        "responder.sharing_started",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def stop_location_sharing(
    engine: Engine,
    scope: str,
    identity: Identity,
    item: LocationSharingStopRequest,
    correlation: UUID,
) -> ResponderProfileView:
    def apply(s, sc, actor):
        at_dt = now()
        at = stamp(at_dt)
        if item.observed_at and item.observed_at > at_dt + MAX_FUTURE_SKEW:
            raise Problem(422, "future_timestamp")
        row = _ensure_profile_row(s, sc, actor.user, at)
        stop_dt = min(item.observed_at, at_dt) if item.observed_at else at_dt
        stop_stamp = max(at, stamp(stop_dt))
        vals: dict[str, object] = {
            "sharing_status": "stopped",
            "sharing_seq": row.sharing_seq + 1,
            "sharing_stopped_at": stop_stamp,
            "version": row.version + 1,
            "updated_at": at,
        }
        if item.clear_latest:
            vals.update(
                latest_event_id=None,
                latest_assignment_id=None,
                latest_latitude=None,
                latest_longitude=None,
                latest_accuracy_m=None,
                latest_observed_at=None,
                latest_received_at=None,
            )
        updated = s.execute(
            update(responder_profiles)
            .filter_by(disaster_id=sc, user_id=actor.user, version=row.version)
            .values(**vals)
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")
        _ensure_telemetry_meta_row(s, sc, actor.user, at)
        s.execute(
            update(responder_telemetry_metadata)
            .filter_by(disaster_id=sc, user_id=actor.user)
            .values(last_heartbeat_at=at, updated_at=at)
        )
        trace(s, sc, "responder.sharing_stopped", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        meta_ref = s.execute(
            select(responder_telemetry_metadata).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed, meta_ref)

    return _run_profile_command(
        engine,
        scope,
        identity,
        "responder.sharing_stopped",
        item.request_id,
        item.model_dump(mode="json"),
        correlation,
        apply,
    )


def classify_position_status(profile, *, cutoff: datetime) -> tuple[PositionStatus, int | None]:
    """Compute honest position freshness category from monotonic timestamps."""
    if not profile or profile.latest_latitude is None or profile.latest_longitude is None:
        if profile and profile.sharing_status == "stopped":
            return "sharing_stopped", None
        return "unavailable", None
    obs_dt = _parse_iso(profile.latest_observed_at)
    rec_dt = _parse_iso(profile.latest_received_at)
    age_seconds: int | None = None
    if obs_dt and rec_dt:
        age_seconds = max(0, int((cutoff - min(obs_dt, rec_dt)).total_seconds()))
    if profile.sharing_status == "stopped":
        return "sharing_stopped", age_seconds
    if age_seconds is None:
        return "last_known", None
    if age_seconds <= FRESH_SECONDS:
        return "fresh", age_seconds
    if age_seconds <= STALE_SECONDS:
        return "stale", age_seconds
    return "last_known", age_seconds


def ingest_telemetry(
    engine: Engine,
    scope: str,
    identity: Identity,
    item: TelemetrySubmitRequest,
    correlation: UUID,
) -> TelemetryIngestResult:
    """Ingest consented responder GPS sample with strict ownership, bounds, and monotonic order."""
    ev_id = str(item.event_id)
    aid = str(item.assignment_id) if item.assignment_id else None
    obs_iso = stamp(item.observed_at)

    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        cur_dt = now()
        at = stamp(cur_dt)

        if item.observed_at > cur_dt + MAX_FUTURE_SKEW:
            raise Problem(422, "future_timestamp")

        if aid is not None:
            task = s.execute(
                select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
            ).first()
            if not task or (actor.role == "volunteer" and task.user_id != actor.user):
                raise Problem(404, "not_found")

        fp = _digest_payload(
            {
                "disaster_id": scope,
                "user_id": actor.user,
                "event_id": ev_id,
                "assignment_id": aid,
                "latitude": item.latitude,
                "longitude": item.longitude,
                "accuracy_m": item.accuracy_m,
                "observed_at": obs_iso,
                "sharing_active": item.sharing_active,
                **(
                    {"location_source": item.location_source}
                    if item.location_source != "unknown"
                    else {}
                ),
                **({"transport_mode": item.transport_mode} if item.transport_mode else {}),
                **({"sharing_seq": item.sharing_seq} if item.sharing_seq is not None else {}),
                **({"client_seq": item.client_seq} if item.client_seq is not None else {}),
            }
        )

        prior = s.execute(
            select(responder_telemetry_idempotency).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        if prior:
            if prior.user_id != actor.user or prior.payload_fingerprint != fp:
                raise Problem(409, "conflict")
            stored = TelemetryIngestResult.model_validate_json(prior.result_json)
            return stored.model_copy(update={"status": "duplicate"})

        profile = s.execute(
            select(responder_profiles).filter_by(disaster_id=scope, user_id=actor.user)
        ).first()
        if not profile or profile.sharing_status == "unavailable":
            raise Problem(409, "sharing_inactive")

        meta = _ensure_telemetry_meta_row(s, scope, actor.user, at)
        obs_dt = item.observed_at.astimezone(UTC)
        stopped_dt = _parse_iso(profile.sharing_stopped_at)
        latest_obs_dt = _parse_iso(profile.latest_observed_at)

        accepted = True
        reason: str | None = None
        result_status: Literal[
            "accepted", "duplicate", "ignored_stale", "rejected_sharing_stopped"
        ] = "accepted"

        new_session_override = profile.sharing_seq > (meta.latest_sharing_seq or 0)
        if profile.sharing_status == "stopped" or (stopped_dt is not None and obs_dt <= stopped_dt):
            accepted = False
            reason = "sharing_stopped"
            result_status = "rejected_sharing_stopped"
        elif not item.sharing_active:
            accepted = False
            reason = "client_sharing_inactive"
            result_status = "rejected_sharing_stopped"
        elif (
            (item.sharing_seq is not None and item.sharing_seq != profile.sharing_seq)
            or (item.client_seq is not None and item.sharing_seq is None)
            or (meta.latest_client_seq is not None and item.client_seq is None)
        ):
            accepted = False
            reason = "stale_sharing_session"
            result_status = "ignored_stale"
        elif not new_session_override:
            if (
                item.client_seq is not None
                and meta.latest_client_seq is not None
                and profile.sharing_seq == meta.latest_sharing_seq
            ):
                if item.client_seq <= meta.latest_client_seq:
                    accepted = False
                    reason = "stale_sequence"
                    result_status = "ignored_stale"
            elif latest_obs_dt is not None and obs_dt <= latest_obs_dt:
                accepted = False
                reason = "stale_out_of_order"
                result_status = "ignored_stale"

        s.execute(
            responder_telemetry_events.insert().values(
                disaster_id=scope,
                event_id=ev_id,
                user_id=actor.user,
                assignment_id=aid,
                latitude=item.latitude,
                longitude=item.longitude,
                accuracy_m=item.accuracy_m,
                sharing_active=int(item.sharing_active),
                accepted_as_latest=int(accepted),
                rejection_reason=reason,
                observed_at=obs_iso,
                received_at=at,
            )
        )

        # Retain only the newest sliding window of precise coordinate events per responder.
        stale_ids = s.scalars(
            select(responder_telemetry_events.c.event_id)
            .filter_by(disaster_id=scope, user_id=actor.user)
            .order_by(
                responder_telemetry_events.c.received_at.desc(),
                responder_telemetry_events.c.event_id.desc(),
            )
            .offset(MAX_TELEMETRY_WINDOW)
        ).all()
        if stale_ids:
            s.execute(
                delete(responder_telemetry_events).where(
                    responder_telemetry_events.c.disaster_id == scope,
                    responder_telemetry_events.c.event_id.in_(stale_ids),
                )
            )

        if accepted:
            updated = s.execute(
                update(responder_profiles)
                .filter_by(disaster_id=scope, user_id=actor.user, version=profile.version)
                .values(
                    latest_event_id=ev_id,
                    latest_assignment_id=aid,
                    latest_latitude=item.latitude,
                    latest_longitude=item.longitude,
                    latest_accuracy_m=item.accuracy_m,
                    latest_observed_at=obs_iso,
                    latest_received_at=at,
                    version=profile.version + 1,
                    updated_at=at,
                )
            )
            if updated.rowcount != 1:
                raise Problem(409, "conflict")
            profile = s.execute(
                select(responder_profiles).filter_by(disaster_id=scope, user_id=actor.user)
            ).first()
            meta_update: dict[str, object] = {
                "latest_location_source": item.location_source,
                "last_heartbeat_at": at,
                "latest_sharing_seq": profile.sharing_seq,
                "updated_at": at,
            }
            if item.client_seq is not None:
                meta_update["latest_client_seq"] = item.client_seq
            if item.transport_mode is not None:
                meta_update["transport_mode"] = item.transport_mode
            s.execute(
                update(responder_telemetry_metadata)
                .filter_by(disaster_id=scope, user_id=actor.user)
                .values(**meta_update)
            )
            meta = s.execute(
                select(responder_telemetry_metadata).filter_by(
                    disaster_id=scope, user_id=actor.user
                )
            ).first()

        pos_status, _ = classify_position_status(profile, cutoff=cur_dt)
        result = TelemetryIngestResult(
            schema_version=1,
            disaster_id=UUID(scope),
            user_id=UUID(actor.user),
            event_id=UUID(ev_id),
            assignment_id=UUID(aid) if aid else None,
            status=result_status,
            accepted_as_latest=accepted,
            rejection_reason=reason,
            sharing_status=profile.sharing_status,
            position_status=pos_status,
            location_source=meta.latest_location_source if accepted else item.location_source,
            observed_at=item.observed_at,
            received_at=cur_dt,
        )
        s.execute(
            responder_telemetry_idempotency.insert().values(
                disaster_id=scope,
                event_id=ev_id,
                user_id=actor.user,
                payload_fingerprint=fp,
                result_json=result.model_dump_json(),
                recorded_at=at,
            )
        )
        trace(s, scope, "responder.telemetry", actor.user, correlation, actor.user)
    record("responder.telemetry", correlation, disaster_id=scope, entity_id=actor.user)
    return result


def responder_positions_tx(
    s,
    scope: str,
    *,
    cutoff: datetime,
    volunteer_id: UUID | None = None,
    include_stopped: bool = True,
) -> list[ResponderPositionView]:
    """Read latest volunteer positions and freshness status inside an open DB snapshot."""
    q = (
        select(memberships.c.user_id, credentials.c.username)
        .join(
            grants,
            (grants.c.disaster_id == memberships.c.disaster_id)
            & (grants.c.user_id == memberships.c.user_id),
        )
        .join(users, users.c.user_id == memberships.c.user_id)
        .outerjoin(credentials, credentials.c.user_id == memberships.c.user_id)
        .where(
            memberships.c.disaster_id == scope,
            memberships.c.status == "active",
            users.c.status == "active",
            grants.c.role == "volunteer",
        )
    )
    if volunteer_id is not None:
        q = q.where(memberships.c.user_id == str(volunteer_id))
    q = q.order_by(memberships.c.user_id)
    volunteers = s.execute(q).all()

    profiles = {
        p.user_id: p
        for p in s.execute(select(responder_profiles).filter_by(disaster_id=scope)).all()
    }
    meta_by_user = {
        m.user_id: m
        for m in s.execute(select(responder_telemetry_metadata).filter_by(disaster_id=scope)).all()
    }
    active_assignments = dict(
        s.execute(
            select(
                responder_active_missions.c.user_id, responder_active_missions.c.assignment_id
            ).filter_by(disaster_id=scope)
        ).all()
    )

    positions: list[ResponderPositionView] = []
    for vol in volunteers:
        prof = profiles.get(vol.user_id)
        meta = meta_by_user.get(vol.user_id)
        pos_status, age = classify_position_status(prof, cutoff=cutoff)
        sharing_status: SharingStatus = prof.sharing_status if prof else "unavailable"
        if not include_stopped and sharing_status == "stopped":
            continue
        show_coords = (
            prof is not None
            and prof.latest_latitude is not None
            and prof.latest_longitude is not None
        )
        if (
            show_coords
            and sharing_status == "active"
            and (not meta or meta.latest_sharing_seq != prof.sharing_seq)
        ):
            pos_status = "last_known"
        aid = UUID(active_assignments[vol.user_id]) if vol.user_id in active_assignments else None
        positions.append(
            ResponderPositionView(
                user_id=UUID(vol.user_id),
                username=vol.username or vol.user_id[:8],
                availability=prof.availability
                if prof
                and ((meta and meta.availability_declared_at) or prof.availability != "available")
                else "unknown",
                sharing_status=sharing_status,
                position_status=pos_status,
                assignment_id=aid,
                latitude=prof.latest_latitude if show_coords else None,
                longitude=prof.latest_longitude if show_coords else None,
                accuracy_m=prof.latest_accuracy_m if show_coords else None,
                location_source=meta.latest_location_source if meta and show_coords else "unknown",
                transport_mode=meta.transport_mode if meta else "unknown",
                observed_at=_parse_iso(prof.latest_observed_at) if show_coords else None,
                received_at=_parse_iso(prof.latest_received_at) if show_coords else None,
                last_heartbeat_at=_parse_iso(meta.last_heartbeat_at) if meta else None,
                age_seconds=age,
            )
        )
    return positions


def get_responder_positions(
    engine: Engine,
    scope: str,
    identity: Identity,
    *,
    volunteer_id: UUID | None = None,
    include_stopped: bool = True,
) -> ResponderPositionsResponse:
    """Return latest known volunteer coordinates and freshness status for coordinators only."""
    with reading(engine) as s:
        authorize(s, scope, identity, "coordinator")
        cutoff = now()
        positions = responder_positions_tx(
            s,
            scope,
            cutoff=cutoff,
            volunteer_id=volunteer_id,
            include_stopped=include_stopped,
        )
        return ResponderPositionsResponse(
            schema_version=1,
            disaster_id=UUID(scope),
            retrieved_at=cutoff,
            positions=positions,
        )
