"""Responder mission lifecycle, availability, and consented foreground telemetry."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, field_validator
from sqlalchemy import Engine, delete, select, update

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
from backend.persistence.v6 import assignment_states
from backend.persistence.v7 import assignment_route_states, road_nodes
from backend.persistence.v9 import (
    assignment_mission_events,
    assignment_mission_states,
    report_locations,
    responder_profiles,
    responder_telemetry_events,
    responder_telemetry_idempotency,
)
from backend.schemas import V1, ClientTime, Model
from backend.security import Identity, authorize, reading
from backend.service import trace

Availability = Literal["available", "on_mission", "off_duty"]
SharingStatus = Literal["active", "stopped", "unavailable"]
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
    destination_node_id: UUID | None = None
    destination_location: GeoPointView | None = None
    route_status: str | None = None
    route_version: int | None = None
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
    status: Literal["en_route", "arrived"]
    expected_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    expected_mission_version: StrictInt | None = Field(None, ge=1, le=2147483647)
    observed_at: ClientTime | None = None
    override_reason: str | None = Field(None, min_length=3, max_length=512)
    note: str | None = Field(None, min_length=1, max_length=512)


class ResponderAvailabilityRequest(V1):
    request_id: UUID
    availability: Availability
    expected_version: StrictInt | None = Field(None, ge=1, le=2147483647)


class LocationSharingStartRequest(V1):
    request_id: UUID
    observed_at: ClientTime | None = None


class LocationSharingStopRequest(V1):
    request_id: UUID
    observed_at: ClientTime | None = None
    clear_latest: StrictBool = False


class ResponderProfileView(V1):
    disaster_id: UUID
    user_id: UUID
    availability: Availability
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
    observed_at: datetime
    received_at: datetime


class ResponderPositionView(Model):
    user_id: UUID
    username: str
    availability: Availability
    sharing_status: SharingStatus
    position_status: PositionStatus
    assignment_id: UUID | None = None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    observed_at: datetime | None = None
    received_at: datetime | None = None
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
        destination_node_id=dest_node_id,
        destination_location=dest_geo,
        route_status=rs.status if rs else None,
        route_version=rs.route_version if rs else None,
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


def update_mission_status(
    engine: Engine,
    scope: str,
    assignment_id: UUID,
    identity: Identity,
    item: MissionStatusRequest,
    correlation: UUID,
) -> MissionView:
    """Advance responder mission lifecycle (acknowledged -> en_route -> arrived)."""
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
            "held",
            "reconciliation_required",
        ):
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

        obs = stamp(item.observed_at) if item.observed_at else at
        new_ver = ms.version + 1
        vals: dict[str, object] = {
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
        s.execute(
            assignment_mission_events.insert().values(
                disaster_id=sc,
                request_id=req_id,
                assignment_id=aid,
                actor_id=actor.user,
                from_status=ms.mission_status,
                to_status=item.status,
                mission_version=new_ver,
                observed_at=obs,
                recorded_at=at,
                note=item.note,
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


def _profile_view(scope: str, row) -> ResponderProfileView:
    return ResponderProfileView(
        schema_version=1,
        disaster_id=UUID(scope),
        user_id=UUID(row.user_id),
        availability=row.availability,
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
        version=row.version,
        updated_at=datetime.fromisoformat(row.updated_at),
    )


def get_my_profile(engine: Engine, scope: str, identity: Identity) -> ResponderProfileView:
    """Return responder availability and sharing status for authenticated responder."""
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        at = stamp(now())
        row = _ensure_profile_row(s, scope, actor.user, at)
        return _profile_view(scope, row)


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
        trace(s, sc, "responder.availability", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed)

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
        trace(s, sc, "responder.sharing_started", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed)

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
        trace(s, sc, "responder.sharing_stopped", actor.user, correlation, actor.user)
        refreshed = s.execute(
            select(responder_profiles).filter_by(disaster_id=sc, user_id=actor.user)
        ).first()
        return _profile_view(sc, refreshed)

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

        obs_dt = item.observed_at.astimezone(UTC)
        stopped_dt = _parse_iso(profile.sharing_stopped_at)
        latest_obs_dt = _parse_iso(profile.latest_observed_at)

        accepted = True
        reason: str | None = None
        result_status: Literal[
            "accepted", "duplicate", "ignored_stale", "rejected_sharing_stopped"
        ] = "accepted"

        if profile.sharing_status == "stopped" or (stopped_dt is not None and obs_dt <= stopped_dt):
            accepted = False
            reason = "sharing_stopped"
            result_status = "rejected_sharing_stopped"
        elif not item.sharing_active:
            accepted = False
            reason = "client_sharing_inactive"
            result_status = "rejected_sharing_stopped"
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
    active_assignments: dict[str, str] = {}
    for a in s.execute(
        select(assignments.c.user_id, assignments.c.assignment_id)
        .filter_by(disaster_id=scope)
        .where(assignments.c.status.in_(("planned", "dispatched")))
        .order_by(assignments.c.updated_at.desc())
    ).all():
        active_assignments.setdefault(a.user_id, a.assignment_id)

    positions: list[ResponderPositionView] = []
    for vol in volunteers:
        prof = profiles.get(vol.user_id)
        pos_status, age = classify_position_status(prof, cutoff=cutoff)
        sharing_status: SharingStatus = prof.sharing_status if prof else "unavailable"
        if not include_stopped and sharing_status == "stopped":
            continue
        show_coords = (
            prof is not None
            and prof.latest_latitude is not None
            and prof.latest_longitude is not None
        )
        aid = (
            UUID(prof.latest_assignment_id)
            if prof and prof.latest_assignment_id
            else UUID(active_assignments[vol.user_id])
            if vol.user_id in active_assignments
            else None
        )
        positions.append(
            ResponderPositionView(
                user_id=UUID(vol.user_id),
                username=vol.username or vol.user_id[:8],
                availability=prof.availability if prof else "available",
                sharing_status=sharing_status,
                position_status=pos_status,
                assignment_id=aid,
                latitude=prof.latest_latitude if show_coords else None,
                longitude=prof.latest_longitude if show_coords else None,
                accuracy_m=prof.latest_accuracy_m if show_coords else None,
                observed_at=_parse_iso(prof.latest_observed_at) if show_coords else None,
                received_at=_parse_iso(prof.latest_received_at) if show_coords else None,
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
