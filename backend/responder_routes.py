"""FastAPI endpoints for responder missions, availability, and foreground telemetry."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from backend import responders
from backend.responders import (
    LocationSharingStartRequest,
    LocationSharingStopRequest,
    MissionAckRequest,
    MissionDeclineRequest,
    MissionListResponse,
    MissionStatus,
    MissionStatusRequest,
    MissionView,
    ResponderAvailabilityRequest,
    ResponderHeartbeatRequest,
    ResponderPositionsResponse,
    ResponderProfileView,
    TelemetryIngestResult,
    TelemetrySubmitRequest,
)
from backend.router import errors
from backend.security import Required

BASE = "/disasters/{disaster_id}"
router = APIRouter(prefix="/api", responses=errors)


@router.get("/missions")
@router.get(BASE + "/missions")
def list_missions(
    disaster_id: UUID,
    identity: Required,
    request: Request,
    volunteer_id: UUID | None = None,
    mission_status: MissionStatus | None = None,
) -> MissionListResponse:
    return responders.list_missions(
        request.app.state.engine,
        str(disaster_id),
        identity,
        volunteer_id=volunteer_id,
        mission_status=mission_status,
    )


@router.get("/missions/{assignment_id}")
@router.get(BASE + "/missions/{assignment_id}")
def get_mission(
    disaster_id: UUID,
    assignment_id: UUID,
    identity: Required,
    request: Request,
) -> MissionView:
    return responders.get_mission(
        request.app.state.engine, str(disaster_id), assignment_id, identity
    )


@router.post("/assignments/{assignment_id}/acknowledge")
@router.post(BASE + "/assignments/{assignment_id}/acknowledge")
def acknowledge_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: MissionAckRequest,
    identity: Required,
    request: Request,
) -> MissionView:
    return responders.acknowledge_mission(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/assignments/{assignment_id}/decline")
@router.post(BASE + "/assignments/{assignment_id}/decline")
def decline_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: MissionDeclineRequest,
    identity: Required,
    request: Request,
) -> MissionView:
    return responders.decline_mission(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/assignments/{assignment_id}/mission-status")
@router.post(BASE + "/assignments/{assignment_id}/mission-status")
def update_mission_status(
    disaster_id: UUID,
    assignment_id: UUID,
    item: MissionStatusRequest,
    identity: Required,
    request: Request,
) -> MissionView:
    return responders.update_mission_status(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.get("/responders/me/profile")
@router.get(BASE + "/responders/me/profile")
def get_my_profile(
    disaster_id: UUID,
    identity: Required,
    request: Request,
) -> ResponderProfileView:
    return responders.get_my_profile(request.app.state.engine, str(disaster_id), identity)


@router.put("/responders/me/availability")
@router.put(BASE + "/responders/me/availability")
def set_my_availability(
    disaster_id: UUID,
    item: ResponderAvailabilityRequest,
    identity: Required,
    request: Request,
) -> ResponderProfileView:
    return responders.set_my_availability(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/responders/me/heartbeat")
@router.post(BASE + "/responders/me/heartbeat")
def record_heartbeat(
    disaster_id: UUID,
    item: ResponderHeartbeatRequest,
    identity: Required,
    request: Request,
) -> ResponderProfileView:
    return responders.record_heartbeat(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/responders/me/location-sharing/start")
@router.post(BASE + "/responders/me/location-sharing/start")
def start_sharing(
    disaster_id: UUID,
    item: LocationSharingStartRequest,
    identity: Required,
    request: Request,
) -> ResponderProfileView:
    return responders.start_location_sharing(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/responders/me/location-sharing/stop")
@router.post(BASE + "/responders/me/location-sharing/stop")
def stop_sharing(
    disaster_id: UUID,
    item: LocationSharingStopRequest,
    identity: Required,
    request: Request,
) -> ResponderProfileView:
    return responders.stop_location_sharing(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.post("/responders/telemetry")
@router.post(BASE + "/responders/telemetry")
def submit_telemetry(
    disaster_id: UUID,
    item: TelemetrySubmitRequest,
    identity: Required,
    request: Request,
) -> TelemetryIngestResult:
    return responders.ingest_telemetry(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.get("/responders/positions")
@router.get(BASE + "/responders/positions")
def get_positions(
    disaster_id: UUID,
    identity: Required,
    request: Request,
    volunteer_id: UUID | None = None,
    include_stopped: bool = True,
) -> ResponderPositionsResponse:
    return responders.get_responder_positions(
        request.app.state.engine,
        str(disaster_id),
        identity,
        volunteer_id=volunteer_id,
        include_stopped=include_stopped,
    )
