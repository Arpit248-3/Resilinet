from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from backend import accounts, evidence, operations, projections, security
from backend.errors import Problem
from backend.requests import (
    Changed,
    Command,
    Decision,
    EvidenceStatus,
    Grant,
    Login,
    Lookup,
    NewAccount,
    Observation,
    Operations,
    PasswordChange,
    Reassign,
    ReceiveStock,
    Recovery,
    Summary,
    TokenResult,
)
from backend.schemas import ErrorResponse
from backend.security import Required
from backend.views import AssignmentView, Record

errors = {
    code: {"model": ErrorResponse}
    for code in (400, 401, 403, 404, 409, 413, 422, 429, 500, 503, 504)
}
router = APIRouter(prefix="/api", responses=errors)
base = "/disasters/{disaster_id}"


@router.post("/auth/login")
def login(item: Login, request: Request) -> TokenResult:
    state = request.app.state
    state.limiter.check("login", item.username, state.settings.login_limit)
    state.limiter.check("passwords", "global", 120)
    return security.login(
        state.engine, state.settings, item.username, item.password.get_secret_value()
    )


@router.post("/auth/logout", status_code=204)
def logout(identity: Required, request: Request):
    security.logout(request.app.state.engine, identity)
    return Response(status_code=204)


@router.put("/auth/password", status_code=204)
def password(identity: Required, item: PasswordChange, request: Request):
    """Change your own password and revoke all your current sessions."""
    state = request.app.state
    state.limiter.check("password_change", identity.user, state.settings.login_limit)
    security.change_password(state.engine, identity, item)
    return Response(status_code=204)


@router.get("/me/operations")
def my_operations(identity: Required, request: Request) -> list[Operations]:
    return projections.operations(request.app.state.engine, identity)


@router.post(base + "/users", status_code=201)
def provision(disaster_id: UUID, identity: Required, item: NewAccount, request: Request) -> Changed:
    return accounts.provision(
        request.app.state.engine, str(disaster_id), identity, item, request.state.correlation_id
    )


@router.put(base + "/members/{user_id}")
def membership(
    disaster_id: UUID, user_id: UUID, identity: Required, item: Grant, request: Request
) -> Changed:
    return operations.execute(
        request.app.state.engine,
        str(disaster_id),
        identity,
        str(user_id),
        item,
        "access.changed",
        request.state.correlation_id,
    )


@router.get(base + "/dashboard")
def public_dashboard(disaster_id: UUID, request: Request) -> Summary:
    if request.query_params:
        raise Problem(422, "invalid_request")
    return projections.dashboard(request.app.state.engine, str(disaster_id))


@router.get(
    base + "/records/{kind}",
    response_model_exclude_unset=True,
    description="Scoped projections. Volunteers see only their assigned tasks and related records. No raw reports or signed payloads.",
)
def records(
    disaster_id: UUID,
    kind: projections.Kind,
    identity: Required,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
) -> list[Record]:
    if set(request.query_params) - {"limit", "offset"}:
        raise Problem(422, "invalid_request")
    return projections.records(
        request.app.state.engine, str(disaster_id), identity, kind, offset=offset, limit=limit
    )


@router.get(base + "/records/{kind}/{object_id}", response_model_exclude_unset=True)
def record(
    disaster_id: UUID, kind: projections.Kind, object_id: UUID, identity: Required, request: Request
) -> Record:
    return projections.records(
        request.app.state.engine, str(disaster_id), identity, kind, ids=[str(object_id)]
    )[0]


@router.post(base + "/assignments/lookup", response_model_exclude_unset=True)
def lookup(
    disaster_id: UUID, item: Lookup, identity: Required, request: Request
) -> list[AssignmentView]:
    return projections.records(
        request.app.state.engine,
        str(disaster_id),
        identity,
        "assignments",
        ids=[str(x) for x in item.assignment_ids],
    )


@router.post(base + "/inventory/{stock_id}/receive")
def receive(
    disaster_id: UUID, stock_id: UUID, item: ReceiveStock, identity: Required, request: Request
) -> Changed:
    return operations.execute(
        request.app.state.engine,
        str(disaster_id),
        identity,
        str(stock_id),
        item,
        "inventory.received",
        request.state.correlation_id,
    )


@router.post(base + "/plans/{plan_id}/approve")
def approve(
    disaster_id: UUID, plan_id: UUID, item: Command, identity: Required, request: Request
) -> Changed:
    """Approve a current proposal. No reservation, dispatch or inventory effects."""
    return operations.execute(
        request.app.state.engine,
        str(disaster_id),
        identity,
        str(plan_id),
        item,
        "plan.approved",
        request.state.correlation_id,
    )


@router.put(base + "/assignments/{assignment_id}/owner")
def reassign(
    disaster_id: UUID, assignment_id: UUID, item: Reassign, identity: Required, request: Request
) -> Changed:
    return operations.execute(
        request.app.state.engine,
        str(disaster_id),
        identity,
        str(assignment_id),
        item,
        "assignment.reassigned",
        request.state.correlation_id,
    )


@router.post(base + "/delivery-observations", status_code=202)
def observe(
    disaster_id: UUID, item: Observation, identity: Required, request: Request
) -> EvidenceStatus:
    """Record offline evidence without automatically confirming physical delivery."""
    return evidence.submit(
        request.app.state.engine, str(disaster_id), identity, item, request.state.correlation_id
    )


@router.post(base + "/delivery-observations/recover", status_code=202)
def recover(
    disaster_id: UUID, item: Recovery, identity: Required, request: Request
) -> EvidenceStatus:
    """Coordinator-assisted recovery always requires separate review."""
    return evidence.submit(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item.observation,
        request.state.correlation_id,
        recovery=item.reason,
    )


@router.put(base + "/delivery-observations/{event_id}/review")
def review(
    disaster_id: UUID, event_id: UUID, item: Decision, identity: Required, request: Request
) -> EvidenceStatus:
    """Verify or reject evidence. A separate workflow must reconcile stock and proof of delivery."""
    return evidence.decide(
        request.app.state.engine,
        str(disaster_id),
        identity,
        str(event_id),
        item,
        request.state.correlation_id,
    )
