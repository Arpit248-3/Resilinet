"""FastAPI endpoints for read-only live intelligence inspection and simulation runs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from backend import live_ops
from backend.live_ops import (
    LiveAnalyzeRequest,
    LiveAnalyzeResponse,
    LiveSimulationRequest,
    LiveSimulationResponse,
)
from backend.router import errors
from backend.security import Required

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
