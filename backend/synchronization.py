"""Bounded partial success. Every result is produced outside its event's transaction."""

import re
import sqlite3
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import (
    AwareDatetime,
    Field,
    SecretStr,
    SkipValidation,
    StrictInt,
    ValidationError,
)
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from backend import evidence, responders, service
from backend.errors import Problem
from backend.persistence.db import locked
from backend.persistence.v1 import jobs
from backend.persistence.v4 import events
from backend.requests import Observation
from backend.router import errors
from backend.schemas import SOS, V1, Model
from backend.security import Required, authorize, bearer, digest, optional_identity, reading

router = APIRouter(responses=errors)
Status = Literal[
    "accepted",
    "duplicate",
    "conflict",
    "invalid",
    "retryable_error",
    "authentication_required",
    "pending_dependency",
]


class Transport(Model):
    retry_count: StrictInt = Field(default=0, ge=0, le=1000000)
    batch_position: StrictInt | None = Field(default=None, ge=0, le=49)


class ReportItem(SOS, Transport):
    event_type: Literal["sos", "correction"] | None = None
    capability_token: SecretStr | None = Field(
        default=None, repr=False, min_length=64, max_length=64
    )


class DeliveryItem(Observation, Transport):
    event_type: Literal["delivery"]


class TelemetryItem(responders.TelemetrySubmitRequest, Transport):
    event_type: Literal["telemetry"]


class Batch(V1):
    batch_id: UUID
    disaster_id: UUID
    # Expose all event schemas to OpenAPI but defer validation to each independent transaction.
    events: tuple[SkipValidation[ReportItem | DeliveryItem | TelemetryItem], ...] = Field(
        min_length=1, max_length=50
    )


class Result(Model):
    index: int
    event_id: UUID | None
    status: Status
    error_code: str | None = None
    received_at: AwareDatetime | None = None
    job_id: UUID | None = None
    server_ref: UUID | None = None
    retry_after_seconds: int | None = None
    clock_suspect: bool | None = None
    evidence_status: str | None = None


class SyncResponse(V1):
    batch_id: UUID
    disaster_id: UUID
    results: list[Result]


def issue(index, event, exc):
    if exc.status == 401:
        status = "authentication_required"
    elif exc.status == 409:
        status = "conflict"
    elif exc.status == 429 or exc.status >= 500:
        status = "retryable_error"
    else:
        status = "invalid"
    delay = (60 if exc.status == 429 else 2) if status == "retryable_error" else None
    return Result(
        index=index, event_id=event, status=status, error_code=exc.code, retry_after_seconds=delay
    )


def parse_id(raw):
    try:
        return (
            UUID(raw["event_id"])
            if isinstance(raw, dict) and isinstance(raw.get("event_id"), str)
            else None
        )
    except ValueError:
        return None


def submit_one(state, scope, raw, index, identity, correlation, client_id):
    if not isinstance(raw, dict):
        raise Problem(422, "invalid_request")
    if raw.get("event_type") == "delivery":
        if not identity:
            raise Problem(401, "unauthorized")
        data = DeliveryItem.model_validate(raw)
        item = Observation.model_validate(data.model_dump(include=set(Observation.model_fields)))
        result, duplicate, received = evidence.submit(
            state.engine, scope, identity, item, correlation, sync=True
        )
        return Result(
            index=index,
            event_id=item.event_id,
            server_ref=item.event_id,
            status="duplicate" if duplicate else "accepted",
            received_at=received,
            evidence_status=result.status,
        )
    if raw.get("event_type") == "telemetry":
        if not identity:
            raise Problem(401, "unauthorized")
        data = TelemetryItem.model_validate(raw)
        req = responders.TelemetrySubmitRequest.model_validate(
            data.model_dump(include=set(responders.TelemetrySubmitRequest.model_fields))
        )
        res = responders.ingest_telemetry(state.engine, scope, identity, req, correlation)
        return Result(
            index=index,
            event_id=req.event_id,
            server_ref=req.event_id,
            status="duplicate" if res.status == "duplicate" else "accepted",
            error_code=res.rejection_reason,
            received_at=res.received_at,
        )

    data = ReportItem.model_validate(raw)
    expected = "correction" if data.corrects_event_id else "sos"
    if data.event_type is not None and data.event_type != expected:
        raise Problem(422, "invalid_event_type")
    secret = data.capability_token.get_secret_value() if data.capability_token else None
    if identity and secret:
        raise Problem(422, "ambiguous_identity")
    if not identity:
        # Batch clients must persist this before first transmission to recover lost replies.
        if not secret or not re.fullmatch("[0-9a-f]{64}", secret) or len(set(secret)) < 8:
            raise Problem(422, "guest_capability_required")
        state.limiter.check(
            "guest",
            scope + (str(client_id) if client_id else digest(secret)),
            state.settings.guest_limit,
        )
    state.limiter.check("sos", scope, state.settings.operation_limit)
    item = SOS.model_validate(data.model_dump(include=set(SOS.model_fields)))
    ack = service.ingest(state.engine, state.settings, scope, identity, item, correlation, secret)
    pending = ack.status == "pending_dependency"
    return Result(
        index=index,
        event_id=item.event_id,
        server_ref=item.event_id,
        status=ack.status,
        received_at=ack.received_at,
        job_id=ack.job_id,
        clock_suspect=ack.clock_suspect,
        error_code="missing_parent" if pending else None,
        retry_after_seconds=10 if pending else None,
    )


@router.post("/api/sync", openapi_extra={"security": [{}]}, response_model_exclude_none=False)
def sync(
    batch: Batch,
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    client_id: Annotated[UUID | None, Header(alias="X-Client-Id")] = None,
) -> SyncResponse:
    """Ordered per-event results. Only accepted and authorized duplicate remove queue entries.
    Guests provide their persisted capability_token on each item. Delivery requires a live session."""
    state = request.app.state
    if not state.sync_slots.acquire(blocking=False):
        raise Problem(429, "rate_limited")
    try:
        results = []
        blocked = None
        try:
            identity = optional_identity(request, credentials)
        except Problem as exc:
            blocked = exc
            identity = None
        for index, raw in enumerate(batch.events):
            event = parse_id(raw)
            if blocked:
                results.append(issue(index, event, blocked))
                continue
            try:
                if identity and index:
                    state.limiter.check("account", identity.user, state.settings.account_limit)
                result = submit_one(
                    state,
                    str(batch.disaster_id),
                    raw,
                    index,
                    identity,
                    request.state.correlation_id,
                    client_id,
                )
            except ValidationError:
                result = issue(index, event, Problem(422, "invalid_request"))
            except Problem as exc:
                result = issue(index, event, exc)
            except (SQLAlchemyError, sqlite3.Error) as exc:
                busy = isinstance(exc, DBAPIError) and locked(exc)
                problem = Problem(503, "database_busy" if busy else "database_unavailable")
                result = issue(index, event, problem)
                if busy:
                    blocked = problem  # Do not wait repeatedly behind the same SQLite writer.
            results.append(result)
        return SyncResponse(
            schema_version=1,
            batch_id=batch.batch_id,
            disaster_id=batch.disaster_id,
            results=results,
        )
    finally:
        state.sync_slots.release()


@router.get("/api/disasters/{disaster_id}/sync/queue")
def queue(disaster_id: UUID, identity: Required, request: Request) -> dict[str, int]:
    """Scoped coordinator backlog counts only. No payloads, identities or locations."""
    scope = str(disaster_id)
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        counts = dict(
            s.execute(
                select(jobs.c.status, func.count())
                .where(jobs.c.disaster_id == scope)
                .group_by(jobs.c.status)
            ).all()
        )
        waiting = s.scalar(
            select(func.count())
            .select_from(events)
            .filter_by(disaster_id=scope, status="pending_dependency")
        )
        counts["pending_dependency"] = waiting
        counts["pending"] = max(0, counts.get("pending", 0) - waiting)
        return counts
