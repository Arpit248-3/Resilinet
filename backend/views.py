"""Explicit response schemas for the restricted records endpoints."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime

from backend.advisory import ProposedItem
from backend.requests import ObservationItem, Role
from backend.schemas import Model


class IncidentView(Model):
    incident_id: UUID
    status: Literal["open", "closed"]
    version: int
    updated_at: AwareDatetime


class HazardView(Model):
    hazard_id: UUID
    zone_id: UUID
    status: Literal["unknown", "blocked", "restricted", "clear"]
    version: int
    updated_at: AwareDatetime


class WarehouseView(Model):
    warehouse_id: UUID
    zone_id: UUID
    name: str
    version: int


class StockView(Model):
    stock_id: UUID
    warehouse_id: UUID
    resource_id: UUID
    on_hand: int
    reserved: int
    version: int
    updated_at: AwareDatetime


class PlanView(Model):
    plan_id: UUID
    status: Literal["proposed", "approved", "rejected", "executed", "cancelled"]
    version: int
    expires_at: AwareDatetime
    items: list[ProposedItem] | None = None


class AssignmentView(Model):
    assignment_id: UUID
    incident_id: UUID
    plan_id: UUID
    status: Literal["planned", "dispatched", "completed", "cancelled"]
    version: int
    user_id: UUID | None = None


class RouteView(Model):
    route_id: UUID
    assignment_id: UUID
    status: Literal["unknown", "blocked", "feasible", "stale"]
    version: int
    hazard_version: int
    graph_version: int


class DeliveryView(Model):
    delivery_id: UUID
    event_id: UUID
    validated_at: AwareDatetime


class ReceiptView(Model):
    receipt_id: UUID
    delivery_id: UUID
    key_id: UUID
    issued_at: AwareDatetime


class AuditView(Model):
    audit_id: UUID
    action: str
    entity_id: UUID
    user_id: UUID | None
    recorded_at: AwareDatetime
    correlation_id: UUID


class ReviewView(Model):
    event_id: UUID
    assignment_id: UUID
    received_at: AwareDatetime
    reason: Literal["owner", "assignment_changed", "assisted"]
    recovery_reason: str | None
    decision: Literal["verified_evidence", "rejected"] | None
    items: list[ObservationItem] | None = None
    expected_version: int | None = None
    captured_at: AwareDatetime | None = None


class MemberView(Model):
    user_id: UUID
    status: Literal["active", "inactive"]
    role: Role
    inventory_write: bool
    version: int


Record = (
    IncidentView
    | HazardView
    | WarehouseView
    | StockView
    | PlanView
    | AssignmentView
    | RouteView
    | DeliveryView
    | ReceiptView
    | AuditView
    | ReviewView
    | MemberView
)
