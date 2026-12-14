"""HTTP routes for transactional inventory lots, allocation execution, and custody lifecycle."""

from uuid import UUID

from fastapi import APIRouter, Request

from backend import inventory_ops
from backend.inventory_ops import (
    AdjustStockRequest,
    AssignmentDetailView,
    CancelAssignmentRequest,
    CreateStockRequest,
    CustodyActionRequest,
    DispatchRequest,
    ExecutePlanRequest,
    ExecutionResult,
    ReconcileAssignmentRequest,
    ReserveAllocationRequest,
    ResourcePolicyRequest,
    StockAdjustResult,
    StockDetailView,
    StockTransferResult,
    TransferStockRequest,
)
from backend.requests import Changed
from backend.router import errors
from backend.security import Required

router = APIRouter(responses=errors)
BASE = "/api/disasters/{disaster_id}"


@router.put(BASE + "/resources/{resource_id}/policy")
def set_resource_policy(
    disaster_id: UUID,
    resource_id: UUID,
    item: ResourcePolicyRequest,
    identity: Required,
    request: Request,
) -> Changed:
    return inventory_ops.set_resource_policy(
        request.app.state.engine,
        str(disaster_id),
        resource_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/inventory")
def create_stock_lot(
    disaster_id: UUID,
    item: CreateStockRequest,
    identity: Required,
    request: Request,
) -> StockAdjustResult:
    return inventory_ops.create_or_receive_lot(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.get(BASE + "/inventory/{stock_id}")
def get_stock_detail(
    disaster_id: UUID,
    stock_id: UUID,
    identity: Required,
    request: Request,
) -> StockDetailView:
    return inventory_ops.get_stock_detail(
        request.app.state.engine, str(disaster_id), stock_id, identity
    )


@router.post(BASE + "/inventory/{stock_id}/adjust")
def adjust_stock(
    disaster_id: UUID,
    stock_id: UUID,
    item: AdjustStockRequest,
    identity: Required,
    request: Request,
) -> StockAdjustResult:
    return inventory_ops.adjust_stock(
        request.app.state.engine,
        str(disaster_id),
        stock_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/inventory/{stock_id}/transfer")
def transfer_stock(
    disaster_id: UUID,
    stock_id: UUID,
    item: TransferStockRequest,
    identity: Required,
    request: Request,
) -> StockTransferResult:
    return inventory_ops.transfer_stock(
        request.app.state.engine,
        str(disaster_id),
        stock_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/plans/{plan_id}/execute")
def execute_plan(
    disaster_id: UUID,
    plan_id: UUID,
    item: ExecutePlanRequest,
    identity: Required,
    request: Request,
) -> ExecutionResult:
    return inventory_ops.execute_plan(
        request.app.state.engine,
        str(disaster_id),
        plan_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/allocations/reserve")
def reserve_direct(
    disaster_id: UUID,
    item: ReserveAllocationRequest,
    identity: Required,
    request: Request,
) -> ExecutionResult:
    return inventory_ops.reserve_direct(
        request.app.state.engine,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.get(BASE + "/assignments/{assignment_id}")
def get_assignment_detail(
    disaster_id: UUID,
    assignment_id: UUID,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.get_assignment_detail(
        request.app.state.engine, str(disaster_id), assignment_id, identity
    )


@router.post(BASE + "/assignments/{assignment_id}/pickup")
def pickup_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: CustodyActionRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.pickup_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/assignments/{assignment_id}/dispatch")
def dispatch_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: DispatchRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.dispatch_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/assignments/{assignment_id}/deliver")
def deliver_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: CustodyActionRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.deliver_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
        settings=request.app.state.settings,
    )


@router.post(BASE + "/assignments/{assignment_id}/return")
def return_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: CustodyActionRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.return_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/assignments/{assignment_id}/cancel")
def cancel_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: CancelAssignmentRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.cancel_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/assignments/{assignment_id}/hold")
def hold_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: CancelAssignmentRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.hold_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/assignments/{assignment_id}/fail")
def fail_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: CancelAssignmentRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.fail_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/assignments/{assignment_id}/reconcile")
def reconcile_assignment(
    disaster_id: UUID,
    assignment_id: UUID,
    item: ReconcileAssignmentRequest,
    identity: Required,
    request: Request,
) -> AssignmentDetailView:
    return inventory_ops.reconcile_assignment(
        request.app.state.engine,
        str(disaster_id),
        assignment_id,
        identity,
        item,
        request.state.correlation_id,
    )
