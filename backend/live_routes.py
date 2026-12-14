"""FastAPI endpoints for read-only live intelligence inspection and simulation runs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from backend import live_ops, simulation_runs
from backend.live_ops import (
    LiveAnalyzeRequest,
    LiveAnalyzeResponse,
    LiveSimulationRequest,
    LiveSimulationResponse,
)
from backend.router import errors
from backend.security import Required
from backend.simulation_runs import (
    SimulationControlRequest,
    SimulationRunStartRequest,
    SimulationRunView,
    SimulationStepRequest,
)

BASE = "/disasters/{disaster_id}"
router = APIRouter(prefix="/api", responses=errors)


@router.post("/intelligence/analyze")
@router.post(BASE + "/intelligence/analyze")
def analyze_sos_live(
    disaster_id: UUID,
    item: LiveAnalyzeRequest,
    identity: Required,
    request: Request,
) -> LiveAnalyzeResponse:
    state = request.app.state
    return live_ops.analyze_live_sos(
        state.engine,
        state.settings,
        state.engine_runner,
        state.limiter,
        str(disaster_id),
        identity,
        item,
    )


@router.post("/simulation/run")
@router.post(BASE + "/simulation/run")
def run_simulation_live(
    disaster_id: UUID,
    item: LiveSimulationRequest,
    identity: Required,
    request: Request,
) -> LiveSimulationResponse:
    state = request.app.state
    return live_ops.run_live_simulation_api(
        state.engine,
        state.settings,
        state.engine_runner,
        state.limiter,
        str(disaster_id),
        identity,
        item,
    )


@router.post("/simulation/runs")
@router.post(BASE + "/simulation/runs")
def start_simulation_run(
    disaster_id: UUID,
    item: SimulationRunStartRequest,
    identity: Required,
    request: Request,
) -> SimulationRunView:
    state = request.app.state
    return simulation_runs.start_simulation_run(
        state.engine,
        state.settings,
        state.engine_runner,
        state.limiter,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.get("/simulation/runs/{simulation_run_id}")
@router.get(BASE + "/simulation/runs/{simulation_run_id}")
def get_simulation_run(
    disaster_id: UUID,
    simulation_run_id: UUID,
    identity: Required,
    request: Request,
) -> SimulationRunView:
    return simulation_runs.get_simulation_run(
        request.app.state.engine, str(disaster_id), simulation_run_id, identity
    )


@router.post("/simulation/runs/{simulation_run_id}/pause")
@router.post(BASE + "/simulation/runs/{simulation_run_id}/pause")
def pause_simulation_run(
    disaster_id: UUID,
    simulation_run_id: UUID,
    item: SimulationControlRequest,
    identity: Required,
    request: Request,
) -> SimulationRunView:
    return simulation_runs.control_simulation_run(
        request.app.state.engine,
        str(disaster_id),
        simulation_run_id,
        identity,
        item,
        "pause",
        request.state.correlation_id,
    )


@router.post("/simulation/runs/{simulation_run_id}/resume")
@router.post(BASE + "/simulation/runs/{simulation_run_id}/resume")
def resume_simulation_run(
    disaster_id: UUID,
    simulation_run_id: UUID,
    item: SimulationControlRequest,
    identity: Required,
    request: Request,
) -> SimulationRunView:
    return simulation_runs.control_simulation_run(
        request.app.state.engine,
        str(disaster_id),
        simulation_run_id,
        identity,
        item,
        "resume",
        request.state.correlation_id,
    )


@router.post("/simulation/runs/{simulation_run_id}/reset")
@router.post(BASE + "/simulation/runs/{simulation_run_id}/reset")
def reset_simulation_run(
    disaster_id: UUID,
    simulation_run_id: UUID,
    item: SimulationControlRequest,
    identity: Required,
    request: Request,
) -> SimulationRunView:
    return simulation_runs.control_simulation_run(
        request.app.state.engine,
        str(disaster_id),
        simulation_run_id,
        identity,
        item,
        "reset",
        request.state.correlation_id,
    )


@router.post("/simulation/runs/{simulation_run_id}/step")
@router.post(BASE + "/simulation/runs/{simulation_run_id}/step")
@router.post("/simulation/runs/{simulation_run_id}/advance")
@router.post(BASE + "/simulation/runs/{simulation_run_id}/advance")
def step_simulation_run(
    disaster_id: UUID,
    simulation_run_id: UUID,
    item: SimulationStepRequest,
    identity: Required,
    request: Request,
) -> SimulationRunView:
    state = request.app.state
    return simulation_runs.step_simulation_run(
        state.engine,
        state.settings,
        state.engine_runner,
        state.limiter,
        str(disaster_id),
        simulation_run_id,
        identity,
        item,
        request.state.correlation_id,
    )
