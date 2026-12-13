from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from backend import service
from backend.config import Settings
from backend.errors import Problem, error
from backend.http import Limits
from backend.integrations import Probes, component
from backend.persistence.db import database, ready
from backend.schemas import SOS, Ack, ErrorResponse, GroupChange, GroupResult, Health

bearer = HTTPBearer(auto_error=False)


def credential(value: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> str:
    if not value or len(value.credentials) > 256:
        raise Problem(401, "unauthorized")
    return value.credentials


Token = Annotated[str, Depends(credential)]
errors = {
    status: {"model": ErrorResponse} for status in (401, 403, 404, 409, 413, 422, 500, 503, 504)
}


def create_app(settings: Settings | None = None, probes: Probes | None = None) -> FastAPI:
    settings = settings or Settings()
    probes = probes or Probes()
    engine = database(settings)
    api = FastAPI(title="ResiliNet", version="1.0.0")
    api.state.engine = engine
    api.add_middleware(Limits, settings=settings)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_headers=["Authorization", "Content-Type"],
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

    @api.get("/api/health/live")
    async def live() -> dict[str, Literal["alive"]]:
        return {"status": "alive"}

    @api.get("/api/health", responses={503: {"model": Health}})
    @api.get("/api/health/ready", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        try:
            with Session(engine) as session:
                db = ready(session)
        except SQLAlchemyError:
            db = "unavailable"
        optional = {
            key: component(getattr(probes, key)) for key in ("intelligence", "routing", "signing")
        }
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

    @api.post(
        "/api/disasters/{disaster_id}/sos",
        status_code=202,
        responses={**errors, 200: {"model": Ack, "description": "Identical replay"}},
    )
    def sos(
        disaster_id: UUID, item: SOS, token: Token, request: Request, response: Response
    ) -> Ack:
        ack = service.ingest(
            engine, settings, str(disaster_id), token, item, request.state.correlation_id
        )
        if ack.status == "duplicate":
            response.status_code = 200
        return ack

    @api.put("/api/disasters/{disaster_id}/reports/{event_id}/incident", responses=errors)
    def group(
        disaster_id: UUID, event_id: UUID, item: GroupChange, token: Token, request: Request
    ) -> GroupResult:
        return service.regroup(
            engine,
            settings,
            str(disaster_id),
            str(event_id),
            token,
            item,
            request.state.correlation_id,
        )

    return api


app = create_app()
