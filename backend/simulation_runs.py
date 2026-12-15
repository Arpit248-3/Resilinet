"""Isolated, stateful, deterministic disaster simulation runs decoupled from operational data."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid5

from pydantic import Field, StrictInt
from sqlalchemy import Engine, select, update

from backend.canonical import canonical_json
from backend.config import Settings
from backend.engine_adapter import (
    BoundedEngineRunner,
    EngineBusyError,
    EngineTimeoutError,
    EngineUnavailableError,
)
from backend.errors import Problem
from backend.live_ops import LiveSimulationRequest, run_live_simulation_api
from backend.logs import record
from backend.persistence.db import now, stamp, write
from backend.persistence.v3 import commands
from backend.persistence.v10 import simulation_runs
from backend.schemas import V1
from backend.security import Identity, authorize, reading
from backend.service import trace
from backend.throttle import Limiter

SIM_STAGES: tuple[str, ...] = (
    "sos_arrival",
    "intelligence_processing",
    "incident_created",
    "zone_silent_or_congested",
    "allocation_planned",
    "route_calculated",
    "hazard_blocks_primary_route",
    "reroute_or_fail_safely",
    "delivery_recorded",
    "receipt_signed",
    "dashboard_updated",
)


class SimulationRunStartRequest(V1):
    simulation_run_id: UUID
    request_id: UUID
    spec: LiveSimulationRequest = Field(
        default_factory=lambda: LiveSimulationRequest(schema_version=1)
    )


class SimulationControlRequest(V1):
    request_id: UUID


class SimulationStepRequest(V1):
    request_id: UUID
    steps: StrictInt = Field(default=1, ge=1, le=len(SIM_STAGES))
    expected_step_index: StrictInt | None = Field(default=None, ge=0, le=len(SIM_STAGES))


class SimulationRunView(V1):
    disaster_id: UUID
    simulation_run_id: UUID
    simulation_mode: Literal[True] = True
    persisted_to_operational_db: Literal[False] = False
    status: Literal["running", "paused", "completed", "reset"]
    seed: int
    step_index: int
    max_steps: int
    current_stage: str | None = None
    input_sha256: str
    step_history: list[dict[str, Any]] = Field(default_factory=list)
    simulated_state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


def _hash_payload(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def _to_view(row) -> SimulationRunView:
    hist = json.loads(row.step_history_json)
    state = json.loads(row.state_json)
    return SimulationRunView(
        schema_version=1,
        disaster_id=UUID(row.disaster_id),
        simulation_run_id=UUID(row.simulation_run_id),
        simulation_mode=True,
        persisted_to_operational_db=False,
        status=row.status,
        seed=row.seed,
        step_index=row.step_index,
        max_steps=row.max_steps,
        current_stage=hist[-1]["stage"] if hist else None,
        input_sha256=row.input_sha256,
        step_history=hist,
        simulated_state=state.get("view", {}),
        created_at=datetime.fromisoformat(row.created_at),
        updated_at=datetime.fromisoformat(row.updated_at),
    )


def start_simulation_run(
    engine: Engine,
    settings: Settings,
    runner: BoundedEngineRunner,
    limiter: Limiter,
    scope: str,
    identity: Identity,
    item: SimulationRunStartRequest,
    correlation: UUID,
) -> SimulationRunView:
    run_id = str(item.simulation_run_id)
    req_id = str(item.request_id)
    fp = _hash_payload(item.model_dump(mode="json"))

    with reading(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        if settings.environment != "development":
            raise Problem(403, "simulation_disabled")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                run_id,
                "simulation.start",
                fp,
            ):
                raise Problem(409, "conflict")
            return SimulationRunView.model_validate_json(prior.result_json)

    # Validate parameters against Arpit's engine strictly outside the write transaction.
    forecast = run_live_simulation_api(
        engine, settings, runner, limiter, scope, identity, item.spec
    )
    try:
        from backend.exercise_replay import replay

        stages = runner.run(
            replay, settings, item.spec.seed, timeout_seconds=settings.exercise_seconds
        )
    except EngineBusyError as exc:
        raise Problem(429, "rate_limited") from exc
    except EngineTimeoutError as exc:
        raise Problem(504, "request_timeout") from exc
    except (RuntimeError, ImportError, EngineUnavailableError) as exc:
        raise Problem(503, "simulation_unavailable") from exc
    # Keep the configurable engine forecast distinct from the fixed transaction exercise.
    stages["intelligence_processing"]["forecast_reviews"] = len(forecast.sos_reviews)
    stages["zone_silent_or_congested"]["forecast_zones"] = forecast.zone_reviews
    stages["allocation_planned"]["forecast_allocation"] = forecast.allocation_priority
    stages["reroute_or_fail_safely"]["forecast_routes"] = forecast.route_reviews
    state_blob = {"full": stages, "view": {"simulation_mode": True, "ready_for_step": 1}}

    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                run_id,
                "simulation.start",
                fp,
            ):
                raise Problem(409, "conflict")
            return SimulationRunView.model_validate_json(prior.result_json)
        if s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=run_id)
        ).first():
            raise Problem(409, "conflict")
        at = stamp(now())
        s.execute(
            simulation_runs.insert().values(
                disaster_id=scope,
                simulation_run_id=run_id,
                status="running",
                seed=item.spec.seed,
                step_index=0,
                max_steps=len(SIM_STAGES),
                input_sha256=forecast.input_sha256,
                spec_json=item.spec.model_dump_json(),
                state_json=json.dumps(state_blob, default=str),
                step_history_json="[]",
                created_by=actor.user,
                created_at=at,
                updated_at=at,
            )
        )
        row = s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=run_id)
        ).first()
        view = _to_view(row)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                action="simulation.start",
                entity_id=run_id,
                fingerprint=fp,
                result_json=view.model_dump_json(),
            )
        )
        trace(s, scope, "simulation.started", run_id, correlation, actor.user)
    record("simulation.started", correlation, disaster_id=scope, entity_id=run_id)
    return view


def get_simulation_run(
    engine: Engine, scope: str, run_id: UUID, identity: Identity
) -> SimulationRunView:
    rid = str(run_id)
    with reading(engine) as s:
        authorize(s, scope, identity, "coordinator")
        row = s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=rid)
        ).first()
        if not row:
            raise Problem(404, "not_found")
        return _to_view(row)


def control_simulation_run(
    engine: Engine,
    scope: str,
    run_id: UUID,
    identity: Identity,
    item: SimulationControlRequest,
    action: Literal["pause", "resume", "reset"],
    correlation: UUID,
) -> SimulationRunView:
    rid = str(run_id)
    req_id = str(item.request_id)
    fp = _hash_payload({"action": action, "simulation_run_id": rid, **item.model_dump(mode="json")})

    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                rid,
                f"simulation.{action}",
                fp,
            ):
                raise Problem(409, "conflict")
            return SimulationRunView.model_validate_json(prior.result_json)
        row = s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=rid)
        ).first()
        if not row:
            raise Problem(404, "not_found")
        at = stamp(now())
        if action == "pause":
            if row.status != "running":
                raise Problem(409, "invalid_transition")
            vals: dict[str, Any] = {"status": "paused", "updated_at": at}
        elif action == "resume":
            if row.status != "paused":
                raise Problem(409, "invalid_transition")
            vals = {"status": "running", "updated_at": at}
        else:
            state_blob = json.loads(row.state_json)
            state_blob["view"] = {"simulation_mode": True, "ready_for_step": 1}
            vals = {
                "status": "running",
                "step_index": 0,
                "step_history_json": "[]",
                "state_json": json.dumps(state_blob, default=str),
                "updated_at": at,
            }
        s.execute(
            update(simulation_runs)
            .filter_by(disaster_id=scope, simulation_run_id=rid)
            .values(**vals)
        )
        updated = s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=rid)
        ).first()
        view = _to_view(updated)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                action=f"simulation.{action}",
                entity_id=rid,
                fingerprint=fp,
                result_json=view.model_dump_json(),
            )
        )
        trace(s, scope, f"simulation.{action}", rid, correlation, actor.user)
    return view


def step_simulation_run(
    engine: Engine,
    settings: Settings,
    runner: BoundedEngineRunner,
    limiter: Limiter,
    scope: str,
    run_id: UUID,
    identity: Identity,
    item: SimulationStepRequest,
    correlation: UUID,
) -> SimulationRunView:
    rid = str(run_id)
    req_id = str(item.request_id)
    fp = _hash_payload({"simulation_run_id": rid, **item.model_dump(mode="json")})

    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        limiter.check("sim_live", actor.user, settings.account_limit)
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                rid,
                "simulation.step",
                fp,
            ):
                raise Problem(409, "conflict")
            return SimulationRunView.model_validate_json(prior.result_json)
        row = s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=rid)
        ).first()
        if not row:
            raise Problem(404, "not_found")
        if row.status == "paused":
            raise Problem(409, "simulation_paused")
        if row.status != "running" or row.step_index >= row.max_steps:
            raise Problem(409, "invalid_transition")
        if row.step_index != item.expected_step_index:
            raise Problem(409, "stale_version")

        state_blob = json.loads(row.state_json)
        sim_out = state_blob.get("full") or {}
        view_state = dict(state_blob.get("view") or {})
        history = list(json.loads(row.step_history_json))

        start_idx = row.step_index
        end_idx = min(row.max_steps, start_idx + item.steps)
        at = stamp(now())
        for idx in range(start_idx + 1, end_idx + 1):
            stage_name = SIM_STAGES[idx - 1]
            view_state.update(sim_out[stage_name])
            history.append(
                {
                    "step": idx,
                    "stage": stage_name,
                    "recorded_at": at,
                    "event_id": str(uuid5(run_id, stage_name)),
                }
            )
        view_state["ready_for_step"] = end_idx + 1 if end_idx < row.max_steps else None

        new_status = "completed" if end_idx >= row.max_steps else "running"
        state_blob["view"] = view_state
        s.execute(
            update(simulation_runs)
            .filter_by(disaster_id=scope, simulation_run_id=rid, step_index=start_idx)
            .values(
                step_index=end_idx,
                status=new_status,
                state_json=json.dumps(state_blob, default=str),
                step_history_json=json.dumps(history, default=str),
                updated_at=at,
            )
        )
        updated = s.execute(
            select(simulation_runs).filter_by(disaster_id=scope, simulation_run_id=rid)
        ).first()
        view = _to_view(updated)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                action="simulation.step",
                entity_id=rid,
                fingerprint=fp,
                result_json=view.model_dump_json(),
            )
        )
        trace(s, scope, "simulation.step", rid, correlation, actor.user)
    return view
