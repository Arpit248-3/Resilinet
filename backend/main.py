from datetime import timedelta
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from backend import (
    assessments,
    dashboard,
    delivery_routes,
    hazards_routes,
    incidents,
    inventory_routes,
    live_routes,
    reconciliation,
    responder_routes,
    service,
    synchronization,
)
from backend.config import Settings
from backend.engine_adapter import BoundedEngineRunner
from backend.errors import Problem, error
from backend.http import Limits
from backend.integrations import Probes, arpit_probes, component
from backend.persistence.db import database, now, ready, stamp
from backend.persistence.v1 import disasters, jobs
from backend.persistence.v8 import signing_key_metadata
from backend.persistence.v10 import worker_heartbeats
from backend.router import errors, router
from backend.schemas import (
    SOS,
    Ack,
    DependencyHealth,
    GroupChange,
    GroupResult,
    Health,
    PrivateStatus,
    ReportDetailView,
)
from backend.security import OptionalIdentity, Required, digest
from backend.throttle import Limiter
from backend.trust_ops import resolve_active_signing_key


class PrototypeHealth(BaseModel, extra="forbid"):
    status: Literal["ok"]


Capability = Annotated[
    str | None,
    Header(
        alias="X-Report-Capability",
        min_length=64,
        max_length=64,
        pattern="^[a-f0-9]{64}$",
        description="Private 32 random bytes in lowercase hex for one guest report. Never put in URLs.",
    ),
]


def validate_capability(request, identity, secret):
    if len(request.headers.getlist("X-Report-Capability")) > 1 or (
        secret and (identity or len(set(secret)) < 8)
    ):
        raise Problem(422, "invalid_request")


def create_app(settings: Settings | None = None, probes: Probes | None = None) -> FastAPI:
    settings = settings or Settings()
    probes = probes or Probes()
    engine = database(settings)
    api = FastAPI(
        title="ResiliNet",
        version="1.2.0",
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None,
    )
    api.include_router(router)
    api.include_router(dashboard.router)
    api.include_router(reconciliation.router)
    api.include_router(synchronization.router)
    api.include_router(incidents.router)
    api.include_router(assessments.router)
    api.include_router(inventory_routes.router)
    api.include_router(hazards_routes.router)
    api.include_router(delivery_routes.router)
    api.include_router(responder_routes.router)
    api.include_router(live_routes.router)
    api.state.engine_runner = BoundedEngineRunner(settings.engine_concurrency)
    api.state.sync_slots = BoundedSemaphore(settings.sync_concurrency)
    api.state.settings = settings
    api.state.limiter = Limiter()
    api.state.engine = engine
    api.add_middleware(Limits, settings=settings, limiter=api.state.limiter)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_headers=["Authorization", "Content-Type", "X-Report-Capability", "X-Client-Id"],
        allow_methods=["GET", "POST", "PUT"],
        expose_headers=["X-Correlation-ID", "Retry-After"],
    )

    @api.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc):
        return error(422, "invalid_request", request.state.correlation_id)

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, exc):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "invalid_request")
        return error(exc.status_code, code, request.state.correlation_id)

    @api.get("/api/v1/health", operation_id="getHealth")
    def prototype_health() -> PrototypeHealth:
        return PrototypeHealth(status="ok")

    @api.get("/api/health/live")
    async def live() -> dict[str, Literal["alive"]]:
        return {"status": "alive"}

    def signing_status(session, *, require_all_scopes=False):
        if component(probes.signing) != "ready":
            return "degraded"
        if not probes.check_registered_keys:
            return "ready"
        # Bound key reads. Never declare all scopes healthy after sampling only a subset.
        try:
            active = select(disasters.c.disaster_id).filter_by(status="active")
            if not require_all_scopes:
                # The original health contract measures the configured signing subsystem.
                active = active.where(
                    disasters.c.disaster_id.in_(select(signing_key_metadata.c.disaster_id))
                )
            scopes = session.scalars(active.limit(9)).all()
            if not scopes or len(scopes) > 8:
                return "degraded"
            for scope in scopes:
                resolve_active_signing_key(session, settings, scope)
        except Exception:
            return "degraded"
        return "ready"

    @api.get("/api/health", responses={503: {"model": Health}})
    @api.get("/api/health/ready", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        signing = "degraded"
        try:
            with Session(engine) as session:
                db = ready(session)
                if db == "ready":
                    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                    session.rollback()
                    signing = signing_status(session)
        except SQLAlchemyError:
            db = "unavailable"
        optional = {key: component(getattr(probes, key)) for key in ("intelligence", "routing")}
        optional["signing"] = signing
        available = db == "ready"
        if not available:
            response.status_code = 503
        return Health(
            status=(
                "unavailable"
                if not available
                else "degraded"
                if "degraded" in optional.values()
                else "ready"
            ),
            ready=available,
            database=db,
            **optional,
        )

    @api.get("/api/health/dependencies", responses={503: {"model": DependencyHealth}})
    def dependencies_health(response: Response) -> DependencyHealth:
        signing = "degraded"
        active = set()
        db_state = "unavailable"
        writable = False
        migration_match = False
        queue_state: Literal["idle", "active", "backlogged", "unavailable"] = "unavailable"
        try:
            with Session(engine) as session:
                db_state = ready(session)
                migration_match = db_state == "ready"
                if migration_match:
                    signing = signing_status(session, require_all_scopes=True)
                    instant = now()
                    active = set(
                        session.scalars(
                            select(worker_heartbeats.c.kind).where(
                                worker_heartbeats.c.seen_at.between(
                                    stamp(instant - timedelta(seconds=45)), stamp(instant)
                                )
                            )
                        )
                    )
                    pending_cnt = (
                        session.scalar(
                            select(func.count()).select_from(
                                select(jobs.c.job_id)
                                .where(
                                    jobs.c.status.in_(
                                        ["pending", "processing", "retryable_failure"]
                                    )
                                )
                                .limit(101)
                                .subquery()
                            )
                        )
                        or 0
                    )
                    queue_state = (
                        "backlogged"
                        if pending_cnt > 100
                        else ("active" if pending_cnt > 0 else "idle")
                    )
            with engine.connect() as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                conn.exec_driver_sql("ROLLBACK")
                writable = True
        except SQLAlchemyError:
            writable = False

        optional = {
            key: component(getattr(probes, key))
            for key in ("intelligence", "decision_engine", "routing", "simulation")
        }
        optional["signing"] = signing
        optional["worker"] = "ready" if "analysis" in active else "degraded"
        optional["receipt_worker"] = "ready" if "receipt" in active else "degraded"
        core_ready = db_state == "ready" and writable and migration_match
        if not core_ready:
            response.status_code = 503
        return DependencyHealth(
            status=(
                "unavailable"
                if not core_ready
                else "degraded"
                if "degraded" in optional.values()
                else "ready"
            ),
            ready=core_ready,
            database=db_state,
            database_writable=writable,
            migration_head_match=migration_match,
            worker_queue=queue_state,
            **optional,
        )

    @api.post(
        "/api/sos",
        status_code=202,
        response_model_exclude_none=True,
        openapi_extra={"security": [{}]},
        responses={**errors, 200: {"model": Ack}},
    )
    @api.post(
        "/api/disasters/{disaster_id}/sos",
        status_code=202,
        response_model_exclude_none=True,
        openapi_extra={"security": [{}]},
        responses={**errors, 200: {"model": Ack, "description": "Identical replay"}},
    )
    def sos(
        disaster_id: UUID,
        item: SOS,
        identity: OptionalIdentity,
        request: Request,
        response: Response,
        secret: Capability = None,
        client_id: Annotated[UUID | None, Header(alias="X-Client-Id")] = None,
    ) -> Ack:
        """Submit with no account, or as the authenticated reporter. Invalid credentials never downgrade to guest."""
        validate_capability(request, identity, secret)
        limit = api.state.limiter
        if not identity:
            signal = (
                str(client_id) if client_id else digest(secret) if secret else str(item.event_id)
            )
            limit.check("guest", str(disaster_id) + signal, settings.guest_limit)
        limit.check("sos", str(disaster_id), settings.operation_limit)
        ack = service.ingest(
            engine, settings, str(disaster_id), identity, item, request.state.correlation_id, secret
        )
        if ack.status == "duplicate":
            response.status_code = 200
        return ack

    @api.get(
        "/api/disasters/{disaster_id}/reports/{event_id}",
        response_model_exclude_none=True,
        responses=errors,
    )
    @api.get(
        "/api/reports/{event_id}",
        response_model_exclude_none=True,
        responses=errors,
    )
    def report_detail(disaster_id: UUID, event_id: UUID, identity: Required) -> ReportDetailView:
        return service.get_report_detail(engine, str(disaster_id), str(event_id), identity)

    @api.get(
        "/api/disasters/{disaster_id}/reports/{event_id}/status",
        response_model_exclude_none=True,
        responses=errors,
        openapi_extra={"security": [{"ReportCapability": []}]},
    )
    def status(
        disaster_id: UUID,
        event_id: UUID,
        identity: OptionalIdentity,
        request: Request,
        secret: Capability = None,
        details: bool = False,
    ) -> PrivateStatus:
        validate_capability(request, identity, secret)
        return service.private_status(
            engine, str(disaster_id), str(event_id), identity, secret, details=details
        )

    @api.put("/api/disasters/{disaster_id}/reports/{event_id}/incident", responses=errors)
    def group(
        disaster_id: UUID, event_id: UUID, item: GroupChange, identity: Required, request: Request
    ) -> GroupResult:
        return service.regroup(
            engine,
            settings,
            str(disaster_id),
            str(event_id),
            identity,
            item,
            request.state.correlation_id,
        )

    generate = api.openapi

    def schema():
        doc = generate()
        doc["components"]["securitySchemes"]["ReportCapability"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Report-Capability",
        }
        return doc

    api.openapi = schema
    return api


app = create_app(probes=arpit_probes())
