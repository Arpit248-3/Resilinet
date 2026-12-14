"""Transactionally authoritative inventory, lot, execution, and assignment custody service."""

import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator
from sqlalchemy import literal, select, update

from backend.advisory import Recommendation
from backend.canonical import canonical_json
from backend.config import Settings
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import incidents
from backend.persistence.v2 import (
    assignments,
    inventory,
    items,
    movements,
    plans,
    resources,
    warehouses,
)
from backend.persistence.v3 import commands
from backend.persistence.v4 import transitions
from backend.persistence.v5 import allocation_plan_states, zone_assessments
from backend.persistence.v6 import (
    allocation_executions,
    allocation_plan_contexts,
    assignment_item_custody,
    assignment_lot_holds,
    assignment_states,
    resource_policies,
    stock_ledger,
    stock_lots,
)
from backend.persistence.v7 import (
    assignment_route_states,
    authoritative_hazards,
    road_edges,
    road_graphs,
    road_nodes,
    route_records,
)
from backend.persistence.v9 import assignment_mission_states
from backend.persistence.v10 import mission_lifecycle_extensions, responder_active_missions
from backend.requests import Command, Version
from backend.schemas import V1, ClientTime, Model
from backend.security import authorize, member, reading
from backend.service import trace
from backend.units import BaseUnit, Unit, to_base_units, validate_exact_input

ExactQuantity = StrictInt | StrictStr
LotSuitability = Literal["suitable", "quarantined", "damaged", "expired"]
ResourceCategory = Literal["general", "water", "food", "shelter", "medical"]
AssignmentLifecycle = Literal[
    "reserved",
    "picked_up",
    "in_transit",
    "partially_delivered",
    "fully_delivered",
    "cancelled",
    "held",
    "failed",
    "returned",
    "reconciliation_required",
]


class ResourcePolicyRequest(Command):
    expected_version: StrictInt = Field(ge=0, le=2147483647)
    category: ResourceCategory
    restricted_medical: StrictBool = False
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def validate_medical(self):
        if self.restricted_medical and self.category != "medical":
            raise ValueError("restricted_medical requires category='medical'")
        return self


class CreateStockRequest(V1):
    request_id: UUID
    expected_version: StrictInt = Field(ge=0, le=2147483647)
    warehouse_id: UUID
    resource_id: UUID
    quantity: ExactQuantity
    unit: Unit | None = None
    lot_code: str = Field(default="DEFAULT", min_length=1, max_length=64)
    expires_at: ClientTime | None = None
    suitability: LotSuitability = "suitable"
    reason: str = Field(default="initial_stock", min_length=3, max_length=500)

    @field_validator("quantity")
    @classmethod
    def check_qty(cls, value):
        return validate_exact_input(value, allow_negative=False)


class AdjustStockRequest(Command):
    kind: Literal["restock", "count_adjustment", "damage", "expire", "loss"]
    delta: ExactQuantity | None = None
    unit: Unit | None = None
    lot_id: UUID | None = None
    suitability: LotSuitability | None = None
    expires_at: ClientTime | None = None
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("delta")
    @classmethod
    def check_delta(cls, value):
        if value is None:
            return None
        return validate_exact_input(value, allow_negative=True)

    @model_validator(mode="after")
    def validate_action(self):
        if self.delta is None and self.suitability is None:
            raise ValueError("Specify delta or suitability adjustment")
        if self.kind in ("damage", "expire", "loss") and self.delta is not None:
            from backend.units import parse_exact_decimal

            if parse_exact_decimal(self.delta) >= 0:
                raise ValueError("Negative adjustment delta required for damage, expire, or loss")
        if self.kind == "restock":
            if self.delta is None:
                raise ValueError("restock requires positive delta")
            from backend.units import parse_exact_decimal

            if parse_exact_decimal(self.delta) <= 0:
                raise ValueError("restock delta must be positive")
        return self


class TransferStockRequest(Command):
    destination_warehouse_id: UUID
    quantity: ExactQuantity
    unit: Unit | None = None
    lot_id: UUID | None = None
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("quantity")
    @classmethod
    def check_qty(cls, value):
        return validate_exact_input(value, allow_negative=False)


class DirectAllocationItem(Model):
    warehouse_id: UUID
    resource_id: UUID
    quantity: ExactQuantity
    unit: Unit | None = None
    expected_stock_version: Version | None = None

    @field_validator("quantity")
    @classmethod
    def check_qty(cls, value):
        return validate_exact_input(value, allow_negative=False)


class ReserveAllocationRequest(V1):
    request_id: UUID
    incident_id: UUID
    expected_incident_version: Version | None = None
    volunteer_id: UUID | None = None
    policy: Literal["all_or_nothing", "partial"] = "all_or_nothing"
    contingency_overcommit: StrictBool = False
    contingency_reason: str | None = Field(default=None, min_length=5, max_length=500)
    medical_approval_reason: str | None = Field(default=None, min_length=5, max_length=500)
    items: tuple[DirectAllocationItem, ...] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_contingency(self):
        if self.contingency_overcommit and not self.contingency_reason:
            raise ValueError("contingency_reason is required when contingency_overcommit is true")
        return self


class ExecutePlanRequest(Command):
    policy: Literal["all_or_nothing", "partial"] = "all_or_nothing"
    volunteer_id: UUID | None = None
    contingency_overcommit: StrictBool = False
    contingency_reason: str | None = Field(default=None, min_length=5, max_length=500)
    medical_approval_reason: str | None = Field(default=None, min_length=5, max_length=500)

    @model_validator(mode="after")
    def validate_contingency(self):
        if self.contingency_overcommit and not self.contingency_reason:
            raise ValueError("contingency_reason is required when contingency_overcommit is true")
        return self


class ExecutionItemOutcome(Model):
    incident_id: UUID
    warehouse_id: UUID
    resource_id: UUID
    stock_id: UUID | None = None
    unit: BaseUnit
    requested_quantity: int
    accepted_quantity: int
    rejected_quantity: int
    reason: str | None = None
    assignment_id: UUID | None = None


class ExecutionResult(V1):
    plan_id: UUID | None = None
    execution_id: UUID
    status: Literal["committed", "partial_committed"]
    policy: Literal["all_or_nothing", "partial"]
    version: int
    assignment_ids: list[UUID]
    accepted_items: list[ExecutionItemOutcome]
    rejected_items: list[ExecutionItemOutcome]
    unfulfilled_items: list[ExecutionItemOutcome]


class CustodyActionItem(Model):
    stock_id: UUID | None = None
    resource_id: UUID | None = None
    quantity: ExactQuantity
    unit: Unit | None = None
    suitability: LotSuitability = "suitable"

    @field_validator("quantity")
    @classmethod
    def check_qty(cls, value):
        return validate_exact_input(value, allow_negative=False)

    @model_validator(mode="after")
    def require_target(self):
        if not self.stock_id and not self.resource_id:
            raise ValueError("stock_id or resource_id required")
        return self


class CustodyActionRequest(Command):
    items: tuple[CustodyActionItem, ...] | None = Field(default=None, min_length=1, max_length=50)
    reason: str | None = Field(default=None, min_length=3, max_length=500)


class DispatchRequest(Command):
    override_reason: str | None = Field(default=None, min_length=5, max_length=500)
    require_verified_route: StrictBool = False


class CancelAssignmentRequest(Command):
    reason: str = Field(min_length=3, max_length=500)


class ReconcileAssignmentItem(Model):
    stock_id: UUID | None = None
    resource_id: UUID | None = None
    lost_quantity: ExactQuantity = 0
    unit: Unit | None = None

    @field_validator("lost_quantity")
    @classmethod
    def check_qty(cls, value):
        from backend.units import parse_exact_decimal

        dec = parse_exact_decimal(value)
        if dec < 0:
            raise ValueError("lost_quantity cannot be negative")
        return value

    @model_validator(mode="after")
    def require_target(self):
        if not self.stock_id and not self.resource_id:
            raise ValueError("stock_id or resource_id required")
        return self


class ReconcileAssignmentRequest(Command):
    reason: str = Field(min_length=3, max_length=500)
    items: tuple[ReconcileAssignmentItem, ...] = Field(default=(), max_length=50)


class AssignmentItemCustodyView(Model):
    item_id: UUID
    stock_id: UUID
    resource_id: UUID
    unit: BaseUnit
    authorized_qty: int
    reserved_qty: int
    picked_up_qty: int
    in_transit_qty: int
    delivered_qty: int
    returned_qty: int
    reconciled_loss_qty: int
    lots: list[dict[str, object]]


class AssignmentDetailView(V1):
    assignment_id: UUID
    plan_id: UUID
    incident_id: UUID
    user_id: UUID
    status: Literal["planned", "dispatched", "completed", "cancelled"]
    lifecycle_status: AssignmentLifecycle
    version: int
    reconciliation_reason: str | None = None
    items: list[AssignmentItemCustodyView]


class StockAdjustResult(V1):
    stock_id: UUID
    on_hand: int
    reserved: int
    available: int
    allocatable: int
    version: int
    affected_assignment_ids: list[UUID] = Field(default_factory=list)


class StockTransferResult(V1):
    source_stock_id: UUID
    destination_stock_id: UUID
    transferred_quantity: int
    source_version: int
    destination_version: int


class StockDetailView(V1):
    stock_id: UUID
    warehouse_id: UUID
    resource_id: UUID
    unit: BaseUnit
    on_hand: int
    reserved: int
    available: int
    allocatable: int
    version: int
    category: ResourceCategory
    restricted_medical: bool
    lots: list[dict[str, object]]
    movements: list[dict[str, object]]


def _canonical_fingerprint(payload: dict) -> str:
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def _require_inv_write(actor) -> None:
    if actor.role != "coordinator" or not actor.inventory_write:
        raise Problem(403, "forbidden")


def _run_idempotent(
    engine,
    scope: str,
    identity,
    roles: tuple[str, ...],
    entity_id: str,
    action: str,
    request_id: UUID,
    payload: dict,
    result_cls,
    apply_fn,
    *,
    inventory_write: bool = False,
):
    req_id = str(request_id)
    fp = _canonical_fingerprint(payload)
    with write(engine) as s:
        actor = authorize(s, scope, identity, *roles)
        if inventory_write:
            _require_inv_write(actor)
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                entity_id,
                action,
                fp,
            ):
                raise Problem(409, "conflict")
            return result_cls.model_validate_json(prior.result_json)
        outcome = apply_fn(s, scope, actor, req_id)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=entity_id,
                action=action,
                fingerprint=fp,
                result_json=outcome.model_dump_json(),
            )
        )
        return outcome


def _append_ledger(
    s,
    scope: str,
    *,
    request_id: str | None,
    stock_id: str,
    lot_id: str | None,
    kind: str,
    v2_kind: Literal["receive", "reserve", "release", "issue"] | None,
    qty: int,
    delta_on_hand: int,
    delta_reserved: int,
    delta_in_transit: int,
    delta_delivered: int,
    on_hand_after: int,
    reserved_after: int,
    stock_version: int,
    actor_id: str | None,
    actor_origin: Literal["coordinator", "volunteer", "system"],
    reason: str,
    reference_kind: Literal["plan", "assignment", "adjustment", "transfer", "reconciliation"],
    reference_id: str,
    at: str,
    movement_id: str | None = None,
) -> None:
    if v2_kind is not None:
        s.execute(
            movements.insert().values(
                disaster_id=scope,
                movement_id=movement_id or str(uuid4()),
                stock_id=stock_id,
                kind=v2_kind,
                quantity=qty,
                stock_version=stock_version,
                recorded_at=at,
            )
        )
    s.execute(
        stock_ledger.insert().values(
            disaster_id=scope,
            entry_id=str(uuid4()),
            request_id=request_id,
            stock_id=stock_id,
            lot_id=lot_id,
            kind=kind,
            quantity=qty,
            delta_on_hand=delta_on_hand,
            delta_reserved=delta_reserved,
            delta_in_transit=delta_in_transit,
            delta_delivered=delta_delivered,
            on_hand_after=on_hand_after,
            reserved_after=reserved_after,
            stock_version=stock_version,
            actor_id=actor_id,
            actor_origin=actor_origin,
            reason=reason,
            reference_kind=reference_kind,
            reference_id=reference_id,
            recorded_at=at,
        )
    )


def _is_lot_eligible(lot, cutoff_iso: str) -> bool:
    if lot.suitability != "suitable":
        return False
    if lot.expires_at:
        return datetime.fromisoformat(lot.expires_at).astimezone(UTC) > datetime.fromisoformat(
            cutoff_iso
        ).astimezone(UTC)
    return True


def _allocatable_for_stock(s, scope: str, stock_row, at: str) -> tuple[int, list]:
    """Return (allocatable_qty, eligible_lots_sorted_fefo)."""
    lots = s.execute(
        select(stock_lots)
        .filter_by(disaster_id=scope, stock_id=stock_row.stock_id)
        .order_by(stock_lots.c.lot_id)
    ).all()
    if not lots:
        return stock_row.on_hand - stock_row.reserved, []
    eligible = [lot for lot in lots if _is_lot_eligible(lot, at) and lot.on_hand > lot.reserved]
    eligible.sort(key=lambda lot: (lot.expires_at is None, lot.expires_at or "", lot.lot_id))
    return sum(lot.on_hand - lot.reserved for lot in eligible), eligible


def _materialize_default_lot_if_needed(s, scope: str, stock_row, at: str) -> None:
    """When lots are introduced onto existing un-lotted stock, preserve existing stock balance in DEFAULT."""
    has_lots = s.scalar(
        select(stock_lots.c.lot_id)
        .filter_by(disaster_id=scope, stock_id=stock_row.stock_id)
        .limit(1)
    )
    if not has_lots and stock_row.on_hand > 0:
        s.execute(
            stock_lots.insert().values(
                disaster_id=scope,
                lot_id=str(uuid4()),
                stock_id=stock_row.stock_id,
                lot_code="DEFAULT",
                expires_at=None,
                suitability="suitable",
                on_hand=stock_row.on_hand,
                reserved=stock_row.reserved,
                version=1,
                updated_at=at,
            )
        )


def _check_medical_safeguard(s, scope: str, resource_ids: set[str], reason: str | None) -> None:
    if not resource_ids:
        return
    restricted = s.scalars(
        select(resource_policies.c.resource_id).where(
            resource_policies.c.disaster_id == scope,
            resource_policies.c.resource_id.in_(resource_ids),
            resource_policies.c.restricted_medical == 1,
        )
    ).all()
    if restricted and (not reason or len(reason.strip()) < 5):
        raise Problem(409, "medical_approval_required")


def _remaining_incident_demand(
    s, scope: str, incident_id: str, resource_id: str, unit: str
) -> tuple[int, int]:
    """Return (confirmed_need_qty, committed_qty) for one open incident and resource."""
    phase = s.execute(
        select(transitions)
        .filter_by(disaster_id=scope, incident_id=incident_id)
        .order_by(transitions.c.version.desc())
        .limit(1)
    ).first()
    confirmed = 0
    if phase:
        for need in json.loads(phase.needs_json):
            if need["resource_id"] == resource_id and need["unit"] == unit:
                confirmed = need["quantity"]
                break

    committed = 0
    cust_rows = s.execute(
        select(
            assignment_item_custody.c.reserved_qty,
            assignment_item_custody.c.in_transit_qty,
            assignment_item_custody.c.delivered_qty,
        )
        .join(
            assignments,
            (assignments.c.disaster_id == scope)
            & (assignments.c.assignment_id == assignment_item_custody.c.assignment_id),
        )
        .join(
            inventory,
            (inventory.c.disaster_id == scope)
            & (inventory.c.stock_id == assignment_item_custody.c.stock_id),
        )
        .join(
            resources,
            (resources.c.disaster_id == scope)
            & (resources.c.resource_id == inventory.c.resource_id),
        )
        .where(
            assignment_item_custody.c.disaster_id == scope,
            assignments.c.incident_id == incident_id,
            inventory.c.resource_id == resource_id,
            resources.c.unit == unit,
        )
    ).all()
    for r in cust_rows:
        committed += r.reserved_qty + r.in_transit_qty + r.delivered_qty

    # Legacy assignments created directly without custody tracking rows.
    legacy_rows = s.execute(
        select(items.c.quantity)
        .join(
            assignments,
            (assignments.c.disaster_id == scope)
            & (assignments.c.assignment_id == items.c.assignment_id),
        )
        .join(
            inventory,
            (inventory.c.disaster_id == scope) & (inventory.c.stock_id == items.c.stock_id),
        )
        .outerjoin(
            assignment_item_custody,
            (assignment_item_custody.c.disaster_id == scope)
            & (assignment_item_custody.c.item_id == items.c.item_id),
        )
        .where(
            items.c.disaster_id == scope,
            assignments.c.incident_id == incident_id,
            inventory.c.resource_id == resource_id,
            assignments.c.status.in_(["planned", "dispatched", "completed"]),
            assignment_item_custody.c.item_id.is_(None),
        )
    ).all()
    for r in legacy_rows:
        committed += r.quantity

    return confirmed, committed


def set_resource_policy(
    engine, scope: str, resource_id: UUID, identity, item: ResourcePolicyRequest, correlation: UUID
) -> dict:
    rid = str(resource_id)

    def apply(s, sc, actor, _req_id):
        if not s.scalar(select(resources.c.resource_id).filter_by(disaster_id=sc, resource_id=rid)):
            raise Problem(404, "not_found")
        existing = s.execute(
            select(resource_policies).filter_by(disaster_id=sc, resource_id=rid)
        ).first()
        at = stamp(now())
        if existing:
            if existing.version != item.expected_version:
                raise Problem(409, "stale_version")
            new_ver = existing.version + 1
            s.execute(
                update(resource_policies)
                .filter_by(disaster_id=sc, resource_id=rid, version=existing.version)
                .values(
                    category=item.category,
                    restricted_medical=int(item.restricted_medical),
                    version=new_ver,
                    updated_at=at,
                )
            )
        else:
            if item.expected_version != 0:
                raise Problem(409, "stale_version")
            new_ver = 1
            s.execute(
                resource_policies.insert().values(
                    disaster_id=sc,
                    resource_id=rid,
                    category=item.category,
                    restricted_medical=int(item.restricted_medical),
                    version=1,
                    updated_at=at,
                )
            )
        trace(s, sc, "resource.policy", rid, correlation, actor.user)
        from backend.requests import Changed

        return Changed(schema_version=1, entity_id=resource_id, version=new_ver)

    from backend.requests import Changed

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        rid,
        "resource.policy",
        item.request_id,
        item.model_dump(mode="json"),
        Changed,
        apply,
        inventory_write=True,
    )


def create_or_receive_lot(
    engine, scope: str, identity, item: CreateStockRequest, correlation: UUID
) -> StockAdjustResult:
    wh_id, res_id = str(item.warehouse_id), str(item.resource_id)

    def apply(s, sc, actor, req_id):
        if not s.scalar(
            select(warehouses.c.warehouse_id).filter_by(disaster_id=sc, warehouse_id=wh_id)
        ):
            raise Problem(404, "not_found")
        res = s.execute(select(resources).filter_by(disaster_id=sc, resource_id=res_id)).first()
        if not res:
            raise Problem(404, "not_found")
        qty = to_base_units(item.quantity, item.unit, res.unit, allow_negative=False)
        at = stamp(now())
        existing_stock = s.execute(
            select(inventory).filter_by(disaster_id=sc, warehouse_id=wh_id, resource_id=res_id)
        ).first()
        if not existing_stock:
            if item.expected_version != 0:
                raise Problem(409, "stale_version")
            sid = str(uuid4())
            s.execute(
                inventory.insert().values(
                    disaster_id=sc,
                    stock_id=sid,
                    warehouse_id=wh_id,
                    resource_id=res_id,
                    on_hand=qty,
                    reserved=0,
                    version=1,
                    updated_at=at,
                )
            )
            new_ver = 1
            on_hand_after = qty
            reserved_after = 0
        else:
            if existing_stock.version != item.expected_version:
                raise Problem(409, "stale_version")
            sid = existing_stock.stock_id
            _materialize_default_lot_if_needed(s, sc, existing_stock, at)
            upd = s.execute(
                update(inventory)
                .filter_by(disaster_id=sc, stock_id=sid, version=existing_stock.version)
                .values(
                    on_hand=inventory.c.on_hand + qty,
                    version=inventory.c.version + 1,
                    updated_at=at,
                )
                .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
            ).first()
            if not upd:
                raise Problem(409, "stale_version")
            new_ver, on_hand_after, reserved_after = upd.version, upd.on_hand, upd.reserved

        exp_iso = stamp(item.expires_at) if item.expires_at else None
        existing_lot = s.execute(
            select(stock_lots).filter_by(disaster_id=sc, stock_id=sid, lot_code=item.lot_code)
        ).first()
        if existing_lot:
            lot_id = existing_lot.lot_id
            if existing_lot.expires_at != exp_iso or existing_lot.suitability != item.suitability:
                raise Problem(409, "conflict")
            s.execute(
                update(stock_lots)
                .filter_by(disaster_id=sc, lot_id=lot_id)
                .values(
                    on_hand=stock_lots.c.on_hand + qty,
                    version=stock_lots.c.version + 1,
                    updated_at=at,
                )
            )
        else:
            lot_id = str(uuid4())
            s.execute(
                stock_lots.insert().values(
                    disaster_id=sc,
                    lot_id=lot_id,
                    stock_id=sid,
                    lot_code=item.lot_code,
                    expires_at=exp_iso,
                    suitability=item.suitability,
                    on_hand=qty,
                    reserved=0,
                    version=1,
                    updated_at=at,
                )
            )
        _append_ledger(
            s,
            sc,
            request_id=req_id,
            stock_id=sid,
            lot_id=lot_id,
            kind="receive",
            v2_kind="receive",
            qty=qty,
            delta_on_hand=qty,
            delta_reserved=0,
            delta_in_transit=0,
            delta_delivered=0,
            on_hand_after=on_hand_after,
            reserved_after=reserved_after,
            stock_version=new_ver,
            actor_id=actor.user,
            actor_origin="coordinator",
            reason=item.reason,
            reference_kind="adjustment",
            reference_id=sid,
            at=at,
        )
        trace(s, sc, "inventory.received", sid, correlation, actor.user)
        refreshed = s.execute(select(inventory).filter_by(disaster_id=sc, stock_id=sid)).first()
        allocatable, _ = _allocatable_for_stock(s, sc, refreshed, at)
        return StockAdjustResult(
            schema_version=1,
            stock_id=UUID(sid),
            on_hand=refreshed.on_hand,
            reserved=refreshed.reserved,
            available=refreshed.on_hand - refreshed.reserved,
            allocatable=allocatable,
            version=refreshed.version,
        )

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        f"{wh_id}:{res_id}",
        "inventory.create_or_lot",
        item.request_id,
        item.model_dump(mode="json"),
        StockAdjustResult,
        apply,
        inventory_write=True,
    )


def apply_receive_tx(s, scope: str, actor, stock_id: str, item) -> int:
    """Shared transactional handler for POST /inventory/{stock_id}/receive keeping Stage 3 API compatibility."""
    row = s.execute(
        select(inventory, resources.c.unit)
        .join(
            resources,
            (resources.c.disaster_id == scope)
            & (resources.c.resource_id == inventory.c.resource_id),
        )
        .where(inventory.c.disaster_id == scope, inventory.c.stock_id == stock_id)
    ).first()
    if not row:
        raise Problem(404, "not_found")
    if row.version != item.expected_version:
        raise Problem(409, "stale_version")
    qty = to_base_units(
        item.quantity,
        getattr(item, "unit", None),
        row.unit,
        allow_negative=False,
    )
    at = stamp(now())
    lot_code = getattr(item, "lot_code", None)
    expires_at = getattr(item, "expires_at", None)
    suitability = getattr(item, "suitability", "suitable")
    has_existing_lots = s.scalar(
        select(stock_lots.c.lot_id).filter_by(disaster_id=scope, stock_id=stock_id).limit(1)
    )
    lot_id = None
    if lot_code or expires_at is not None or suitability != "suitable" or has_existing_lots:
        _materialize_default_lot_if_needed(s, scope, row, at)
        code = lot_code or "DEFAULT"
        exp_iso = stamp(expires_at) if expires_at else None
        existing_lot = s.execute(
            select(stock_lots).filter_by(disaster_id=scope, stock_id=stock_id, lot_code=code)
        ).first()
        if existing_lot:
            if existing_lot.expires_at != exp_iso or existing_lot.suitability != suitability:
                raise Problem(409, "conflict")
            lot_id = existing_lot.lot_id
            s.execute(
                update(stock_lots)
                .filter_by(disaster_id=scope, lot_id=lot_id)
                .values(
                    on_hand=stock_lots.c.on_hand + qty,
                    version=stock_lots.c.version + 1,
                    updated_at=at,
                )
            )
        else:
            lot_id = str(uuid4())
            s.execute(
                stock_lots.insert().values(
                    disaster_id=scope,
                    lot_id=lot_id,
                    stock_id=stock_id,
                    lot_code=code,
                    expires_at=exp_iso,
                    suitability=suitability,
                    on_hand=qty,
                    reserved=0,
                    version=1,
                    updated_at=at,
                )
            )
    upd = s.execute(
        update(inventory)
        .where(
            inventory.c.disaster_id == scope,
            inventory.c.stock_id == stock_id,
            inventory.c.version == row.version,
        )
        .values(
            on_hand=inventory.c.on_hand + qty,
            version=inventory.c.version + 1,
            updated_at=at,
        )
        .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
    ).first()
    if not upd:
        raise Problem(409, "stale_version")
    _append_ledger(
        s,
        scope,
        request_id=str(item.request_id),
        stock_id=stock_id,
        lot_id=lot_id,
        kind="receive",
        v2_kind="receive",
        qty=qty,
        delta_on_hand=qty,
        delta_reserved=0,
        delta_in_transit=0,
        delta_delivered=0,
        on_hand_after=upd.on_hand,
        reserved_after=upd.reserved,
        stock_version=upd.version,
        actor_id=actor.user,
        actor_origin="coordinator",
        reason=getattr(item, "reason", None) or "inventory_received",
        reference_kind="adjustment",
        reference_id=stock_id,
        at=at,
        movement_id=str(item.request_id),
    )
    return upd.version


def _release_shortfall_reservations(
    s,
    scope: str,
    stock_row,
    need_release: int,
    *,
    lot_id: str | None,
    reason: str,
    actor_id: str,
    req_id: str,
    at: str,
) -> tuple[int, list[UUID]]:
    """Reduce unpicked reservations when physical stock loss or lot invalidation shrinks stock."""
    if need_release <= 0:
        return 0, []
    remaining = need_release
    affected: list[UUID] = []

    if lot_id:
        holds = s.execute(
            select(assignment_lot_holds, assignment_item_custody.c.assignment_id)
            .join(
                assignment_item_custody,
                (assignment_item_custody.c.disaster_id == scope)
                & (assignment_item_custody.c.item_id == assignment_lot_holds.c.item_id),
            )
            .where(
                assignment_lot_holds.c.disaster_id == scope,
                assignment_lot_holds.c.lot_id == lot_id,
                assignment_lot_holds.c.reserved_qty > 0,
            )
            .order_by(assignment_lot_holds.c.updated_at.desc(), assignment_lot_holds.c.hold_id)
        ).all()
        for h in holds:
            if remaining <= 0:
                break
            take = min(remaining, h.reserved_qty)
            s.execute(
                update(assignment_lot_holds)
                .filter_by(disaster_id=scope, hold_id=h.hold_id)
                .values(
                    reserved_qty=assignment_lot_holds.c.reserved_qty - take,
                    version=assignment_lot_holds.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(assignment_item_custody)
                .filter_by(disaster_id=scope, item_id=h.item_id)
                .values(
                    reserved_qty=assignment_item_custody.c.reserved_qty - take,
                    version=assignment_item_custody.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(stock_lots)
                .filter_by(disaster_id=scope, lot_id=lot_id)
                .values(
                    reserved=stock_lots.c.reserved - take,
                    version=stock_lots.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(assignment_states)
                .filter_by(disaster_id=scope, assignment_id=h.assignment_id)
                .values(
                    lifecycle_status="reconciliation_required",
                    reconciliation_reason=reason,
                    version=assignment_states.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(assignments)
                .filter_by(disaster_id=scope, assignment_id=h.assignment_id)
                .values(status="dispatched", version=assignments.c.version + 1, updated_at=at)
            )
            affected.append(UUID(h.assignment_id))
            remaining -= take
    else:
        cust_rows = s.execute(
            select(assignment_item_custody)
            .where(
                assignment_item_custody.c.disaster_id == scope,
                assignment_item_custody.c.stock_id == stock_row.stock_id,
                assignment_item_custody.c.reserved_qty > 0,
            )
            .order_by(
                assignment_item_custody.c.updated_at.desc(), assignment_item_custody.c.item_id
            )
        ).all()
        for c in cust_rows:
            if remaining <= 0:
                break
            take = min(remaining, c.reserved_qty)
            # Release matching lot holds if any.
            sub_take = take
            lot_holds = s.execute(
                select(assignment_lot_holds)
                .filter_by(disaster_id=scope, item_id=c.item_id)
                .where(assignment_lot_holds.c.reserved_qty > 0)
                .order_by(assignment_lot_holds.c.hold_id)
            ).all()
            for lh in lot_holds:
                if sub_take <= 0:
                    break
                lt = min(sub_take, lh.reserved_qty)
                s.execute(
                    update(assignment_lot_holds)
                    .filter_by(disaster_id=scope, hold_id=lh.hold_id)
                    .values(
                        reserved_qty=assignment_lot_holds.c.reserved_qty - lt,
                        version=assignment_lot_holds.c.version + 1,
                        updated_at=at,
                    )
                )
                s.execute(
                    update(stock_lots)
                    .filter_by(disaster_id=scope, lot_id=lh.lot_id)
                    .values(
                        reserved=stock_lots.c.reserved - lt,
                        version=stock_lots.c.version + 1,
                        updated_at=at,
                    )
                )
                sub_take -= lt
            s.execute(
                update(assignment_item_custody)
                .filter_by(disaster_id=scope, item_id=c.item_id)
                .values(
                    reserved_qty=assignment_item_custody.c.reserved_qty - take,
                    version=assignment_item_custody.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(assignment_states)
                .filter_by(disaster_id=scope, assignment_id=c.assignment_id)
                .values(
                    lifecycle_status="reconciliation_required",
                    reconciliation_reason=reason,
                    version=assignment_states.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(assignments)
                .filter_by(disaster_id=scope, assignment_id=c.assignment_id)
                .values(status="dispatched", version=assignments.c.version + 1, updated_at=at)
            )
            affected.append(UUID(c.assignment_id))
            remaining -= take

    released = need_release - remaining
    if remaining > 0 and stock_row.reserved >= need_release:
        # Legacy Stage-3 assignments without custody rows still hold inventory.reserved.
        released = need_release
    if released > 0:
        upd = s.execute(
            update(inventory)
            .where(
                inventory.c.disaster_id == scope,
                inventory.c.stock_id == stock_row.stock_id,
                inventory.c.reserved >= released,
            )
            .values(
                reserved=inventory.c.reserved - released,
                version=inventory.c.version + 1,
                updated_at=at,
            )
            .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
        ).first()
        if not upd:
            raise Problem(409, "conflict")
        _append_ledger(
            s,
            scope,
            request_id=req_id,
            stock_id=stock_row.stock_id,
            lot_id=lot_id,
            kind="reconcile_release",
            v2_kind="release",
            qty=released,
            delta_on_hand=0,
            delta_reserved=-released,
            delta_in_transit=0,
            delta_delivered=0,
            on_hand_after=upd.on_hand,
            reserved_after=upd.reserved,
            stock_version=upd.version,
            actor_id=actor_id,
            actor_origin="coordinator",
            reason=reason,
            reference_kind="reconciliation",
            reference_id=stock_row.stock_id,
            at=at,
        )
    return released, list(dict.fromkeys(affected))


def adjust_stock(
    engine,
    scope: str,
    stock_id: UUID,
    identity,
    item: AdjustStockRequest,
    correlation: UUID,
) -> StockAdjustResult:
    sid = str(stock_id)

    def apply(s, sc, actor, req_id):
        row = s.execute(
            select(inventory, resources.c.unit)
            .join(
                resources,
                (resources.c.disaster_id == sc)
                & (resources.c.resource_id == inventory.c.resource_id),
            )
            .where(inventory.c.disaster_id == sc, inventory.c.stock_id == sid)
        ).first()
        if not row:
            raise Problem(404, "not_found")
        if row.version != item.expected_version:
            raise Problem(409, "stale_version")
        at = stamp(now())
        delta = (
            to_base_units(item.delta, item.unit, row.unit, allow_negative=True)
            if item.delta is not None
            else 0
        )
        lot_id = str(item.lot_id) if item.lot_id else None
        if lot_id:
            lot = s.execute(
                select(stock_lots).filter_by(disaster_id=sc, stock_id=sid, lot_id=lot_id)
            ).first()
            if not lot:
                raise Problem(404, "not_found")
            new_lot_on_hand = lot.on_hand + delta
            if new_lot_on_hand < 0:
                raise Problem(409, "insufficient_stock")
        else:
            lot = None
            has_lots = s.scalar(
                select(stock_lots.c.lot_id).filter_by(disaster_id=sc, stock_id=sid).limit(1)
            )
            if has_lots and (delta != 0 or item.suitability is not None):
                lot = s.execute(
                    select(stock_lots)
                    .filter_by(disaster_id=sc, stock_id=sid)
                    .order_by(stock_lots.c.lot_id)
                    .limit(1)
                ).first()
                lot_id = lot.lot_id
                if lot.on_hand + delta < 0:
                    raise Problem(409, "insufficient_stock")

        new_on_hand = row.on_hand + delta
        if new_on_hand < 0:
            raise Problem(409, "insufficient_stock")

        affected_assignments: list[UUID] = []
        stock_shortfall = max(0, row.reserved - new_on_hand) if delta < 0 else 0
        lot_shortfall = max(0, lot.reserved - (lot.on_hand + delta)) if (lot and delta < 0) else 0
        shortfall = max(stock_shortfall, lot_shortfall)
        if shortfall > 0:
            released, aff = _release_shortfall_reservations(
                s,
                sc,
                row,
                shortfall,
                lot_id=lot_id,
                reason=f"stock_{item.kind}: {item.reason}",
                actor_id=actor.user,
                req_id=req_id,
                at=at,
            )
            if released < shortfall:
                raise Problem(409, "conflict")
            affected_assignments.extend(aff)
            row = s.execute(select(inventory).filter_by(disaster_id=sc, stock_id=sid)).first()
            if lot_id:
                lot = s.execute(select(stock_lots).filter_by(disaster_id=sc, lot_id=lot_id)).first()

        # If lot becomes unsuitable/expired without full physical removal, release its unpicked reservations too.
        if item.suitability and item.suitability != "suitable":
            if not lot:
                _materialize_default_lot_if_needed(s, sc, row, at)
                lot = s.execute(
                    select(stock_lots)
                    .filter_by(disaster_id=sc, stock_id=sid)
                    .order_by(stock_lots.c.lot_id)
                    .limit(1)
                ).first()
                lot_id = lot.lot_id if lot else None
            if lot and lot.reserved > 0:
                released, aff = _release_shortfall_reservations(
                    s,
                    sc,
                    row,
                    lot.reserved,
                    lot_id=lot.lot_id,
                    reason=f"lot_{item.suitability}: {item.reason}",
                    actor_id=actor.user,
                    req_id=req_id,
                    at=at,
                )
                affected_assignments.extend(aff)
                row = s.execute(select(inventory).filter_by(disaster_id=sc, stock_id=sid)).first()
                lot = s.execute(
                    select(stock_lots).filter_by(disaster_id=sc, lot_id=lot.lot_id)
                ).first()

        if lot:
            lot_vals: dict[str, object] = {
                "on_hand": lot.on_hand + delta,
                "version": lot.version + 1,
                "updated_at": at,
            }
            if item.suitability is not None:
                lot_vals["suitability"] = item.suitability
            if item.expires_at is not None:
                lot_vals["expires_at"] = stamp(item.expires_at)
            if lot.on_hand + delta < lot.reserved:
                raise Problem(409, "conflict")
            s.execute(
                update(stock_lots).filter_by(disaster_id=sc, lot_id=lot.lot_id).values(**lot_vals)
            )

        upd = s.execute(
            update(inventory)
            .where(
                inventory.c.disaster_id == sc,
                inventory.c.stock_id == sid,
                inventory.c.on_hand + delta >= inventory.c.reserved,
                inventory.c.on_hand + delta >= 0,
            )
            .values(
                on_hand=inventory.c.on_hand + delta,
                version=inventory.c.version + 1,
                updated_at=at,
            )
            .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
        ).first()
        if not upd:
            raise Problem(409, "conflict")

        if delta != 0:
            _append_ledger(
                s,
                sc,
                request_id=req_id,
                stock_id=sid,
                lot_id=lot_id,
                kind=item.kind,
                v2_kind="receive" if delta > 0 else "issue",
                qty=abs(delta),
                delta_on_hand=delta,
                delta_reserved=0,
                delta_in_transit=0,
                delta_delivered=0,
                on_hand_after=upd.on_hand,
                reserved_after=upd.reserved,
                stock_version=upd.version,
                actor_id=actor.user,
                actor_origin="coordinator",
                reason=item.reason,
                reference_kind="adjustment",
                reference_id=sid,
                at=at,
            )
        else:
            # Suitability metadata change (e.g., marking lot expired without physical disposal yet).
            _append_ledger(
                s,
                sc,
                request_id=req_id,
                stock_id=sid,
                lot_id=lot_id,
                kind=item.kind,
                v2_kind=None,
                qty=max(1, lot.on_hand if lot else row.on_hand),
                delta_on_hand=0,
                delta_reserved=0,
                delta_in_transit=0,
                delta_delivered=0,
                on_hand_after=upd.on_hand,
                reserved_after=upd.reserved,
                stock_version=upd.version,
                actor_id=actor.user,
                actor_origin="coordinator",
                reason=item.reason,
                reference_kind="adjustment",
                reference_id=sid,
                at=at,
            )
        trace(s, sc, "inventory.adjusted", sid, correlation, actor.user)
        refreshed = s.execute(select(inventory).filter_by(disaster_id=sc, stock_id=sid)).first()
        allocatable, _ = _allocatable_for_stock(s, sc, refreshed, at)
        return StockAdjustResult(
            schema_version=1,
            stock_id=stock_id,
            on_hand=refreshed.on_hand,
            reserved=refreshed.reserved,
            available=refreshed.on_hand - refreshed.reserved,
            allocatable=allocatable,
            version=refreshed.version,
            affected_assignment_ids=list(dict.fromkeys(affected_assignments)),
        )

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        sid,
        "inventory.adjusted",
        item.request_id,
        item.model_dump(mode="json"),
        StockAdjustResult,
        apply,
        inventory_write=True,
    )


def transfer_stock(
    engine,
    scope: str,
    stock_id: UUID,
    identity,
    item: TransferStockRequest,
    correlation: UUID,
) -> StockTransferResult:
    src_sid = str(stock_id)
    dest_wh = str(item.destination_warehouse_id)

    def apply(s, sc, actor, req_id):
        if not s.scalar(
            select(warehouses.c.warehouse_id).filter_by(disaster_id=sc, warehouse_id=dest_wh)
        ):
            raise Problem(404, "not_found")
        src = s.execute(
            select(inventory, resources.c.unit)
            .join(
                resources,
                (resources.c.disaster_id == sc)
                & (resources.c.resource_id == inventory.c.resource_id),
            )
            .where(inventory.c.disaster_id == sc, inventory.c.stock_id == src_sid)
        ).first()
        if not src:
            raise Problem(404, "not_found")
        if src.warehouse_id == dest_wh:
            raise Problem(409, "conflict")
        if src.version != item.expected_version:
            raise Problem(409, "stale_version")
        qty = to_base_units(item.quantity, item.unit, src.unit, allow_negative=False)
        at = stamp(now())
        allocatable, eligible_lots = _allocatable_for_stock(s, sc, src, at)
        if allocatable < qty:
            raise Problem(409, "insufficient_stock")

        lot_id = str(item.lot_id) if item.lot_id else None
        if eligible_lots or lot_id:
            if lot_id:
                chosen = next((lot for lot in eligible_lots if lot.lot_id == lot_id), None)
                if not chosen or chosen.on_hand - chosen.reserved < qty:
                    raise Problem(409, "insufficient_stock")
            else:
                chosen = next(
                    (lot for lot in eligible_lots if lot.on_hand - lot.reserved >= qty), None
                )
                if not chosen:
                    raise Problem(409, "insufficient_stock")
            s.execute(
                update(stock_lots)
                .where(
                    stock_lots.c.disaster_id == sc,
                    stock_lots.c.lot_id == chosen.lot_id,
                    stock_lots.c.on_hand - stock_lots.c.reserved >= qty,
                )
                .values(
                    on_hand=stock_lots.c.on_hand - qty,
                    version=stock_lots.c.version + 1,
                    updated_at=at,
                )
            )
            chosen_lot_id = chosen.lot_id
        else:
            chosen_lot_id = None

        src_upd = s.execute(
            update(inventory)
            .where(
                inventory.c.disaster_id == sc,
                inventory.c.stock_id == src_sid,
                inventory.c.version == src.version,
                inventory.c.on_hand - inventory.c.reserved >= qty,
            )
            .values(
                on_hand=inventory.c.on_hand - qty, version=inventory.c.version + 1, updated_at=at
            )
            .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
        ).first()
        if not src_upd:
            raise Problem(409, "insufficient_stock")

        _append_ledger(
            s,
            sc,
            request_id=req_id,
            stock_id=src_sid,
            lot_id=chosen_lot_id,
            kind="transfer_out",
            v2_kind="issue",
            qty=qty,
            delta_on_hand=-qty,
            delta_reserved=0,
            delta_in_transit=0,
            delta_delivered=0,
            on_hand_after=src_upd.on_hand,
            reserved_after=src_upd.reserved,
            stock_version=src_upd.version,
            actor_id=actor.user,
            actor_origin="coordinator",
            reason=item.reason,
            reference_kind="transfer",
            reference_id=dest_wh,
            at=at,
        )

        dest = s.execute(
            select(inventory).filter_by(
                disaster_id=sc, warehouse_id=dest_wh, resource_id=src.resource_id
            )
        ).first()
        if dest:
            dest_sid = dest.stock_id
            dest_upd = s.execute(
                update(inventory)
                .filter_by(disaster_id=sc, stock_id=dest_sid)
                .values(
                    on_hand=inventory.c.on_hand + qty,
                    version=inventory.c.version + 1,
                    updated_at=at,
                )
                .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
            ).first()
            dest_on_hand, dest_reserved, dest_ver = (
                dest_upd.on_hand,
                dest_upd.reserved,
                dest_upd.version,
            )
        else:
            dest_sid = str(uuid4())
            s.execute(
                inventory.insert().values(
                    disaster_id=sc,
                    stock_id=dest_sid,
                    warehouse_id=dest_wh,
                    resource_id=src.resource_id,
                    on_hand=qty,
                    reserved=0,
                    version=1,
                    updated_at=at,
                )
            )
            dest_on_hand, dest_reserved, dest_ver = qty, 0, 1

        _append_ledger(
            s,
            sc,
            request_id=req_id,
            stock_id=dest_sid,
            lot_id=None,
            kind="transfer_in",
            v2_kind="receive",
            qty=qty,
            delta_on_hand=qty,
            delta_reserved=0,
            delta_in_transit=0,
            delta_delivered=0,
            on_hand_after=dest_on_hand,
            reserved_after=dest_reserved,
            stock_version=dest_ver,
            actor_id=actor.user,
            actor_origin="coordinator",
            reason=item.reason,
            reference_kind="transfer",
            reference_id=src_sid,
            at=at,
        )
        trace(s, sc, "inventory.transferred", src_sid, correlation, actor.user)
        return StockTransferResult(
            schema_version=1,
            source_stock_id=stock_id,
            destination_stock_id=UUID(dest_sid),
            transferred_quantity=qty,
            source_version=src_upd.version,
            destination_version=dest_ver,
        )

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        src_sid,
        "inventory.transferred",
        item.request_id,
        item.model_dump(mode="json"),
        StockTransferResult,
        apply,
        inventory_write=True,
    )


def _execute_lines(
    s,
    scope: str,
    actor,
    *,
    plan_id: str | None,
    req_id: str,
    policy: Literal["all_or_nothing", "partial"],
    volunteer_id: UUID | None,
    contingency_overcommit: bool,
    contingency_reason: str | None,
    medical_approval_reason: str | None,
    lines: list[dict],
    snapshot_fingerprint: str,
    relevant_versions: dict,
    at: str,
    correlation: UUID,
) -> ExecutionResult:
    assignee = actor.user
    if volunteer_id is not None:
        assignee = str(volunteer_id)
        member(s, scope, assignee).require("volunteer")

    resource_ids = {str(ln["resource_id"]) for ln in lines}
    _check_medical_safeguard(s, scope, resource_ids, medical_approval_reason)

    running_stock_ver: dict[str, int] = {}
    running_demand_extra: Counter[tuple[str, str, str]] = Counter()
    accepted_rows: list[tuple[dict, int, str, list[tuple[str, int]]]] = []
    accepted_outcomes: list[ExecutionItemOutcome] = []
    rejected_outcomes: list[ExecutionItemOutcome] = []

    for ln in lines:
        inc_id = str(ln["incident_id"])
        wh_id = str(ln["warehouse_id"])
        res_id = str(ln["resource_id"])
        stock_row = s.execute(
            select(inventory, resources.c.unit)
            .join(
                resources,
                (resources.c.disaster_id == scope)
                & (resources.c.resource_id == inventory.c.resource_id),
            )
            .where(
                inventory.c.disaster_id == scope,
                inventory.c.warehouse_id == wh_id,
                inventory.c.resource_id == res_id,
            )
        ).first()
        if not stock_row:
            if policy == "all_or_nothing":
                raise Problem(404, "not_found")
            rejected_outcomes.append(
                ExecutionItemOutcome(
                    incident_id=UUID(inc_id),
                    warehouse_id=UUID(wh_id),
                    resource_id=UUID(res_id),
                    unit=ln.get("unit") or "piece",
                    requested_quantity=int(ln["base_qty"]),
                    accepted_quantity=0,
                    rejected_quantity=int(ln["base_qty"]),
                    reason="missing_stock",
                )
            )
            continue

        req_qty = ln.get("base_qty") or to_base_units(
            ln["quantity"], ln.get("unit"), stock_row.unit, allow_negative=False
        )
        if ln.get("expected_unit") and ln["expected_unit"] != stock_row.unit:
            raise Problem(422, "incompatible_unit")
        exp_stock_ver = running_stock_ver.get(stock_row.stock_id, ln.get("expected_stock_version"))
        if exp_stock_ver is not None and stock_row.version != exp_stock_ver:
            raise Problem(409, "stale_version")

        inc_row = s.execute(
            select(incidents).filter_by(disaster_id=scope, incident_id=inc_id, status="open")
        ).first()
        if not inc_row:
            raise Problem(404, "not_found")
        if (
            ln.get("expected_incident_version") is not None
            and inc_row.version != ln["expected_incident_version"]
        ):
            raise Problem(409, "stale_version")

        confirmed, committed = _remaining_incident_demand(s, scope, inc_id, res_id, stock_row.unit)
        dkey = (inc_id, res_id, stock_row.unit)
        remaining_demand = max(0, confirmed - committed - running_demand_extra[dkey])
        allocatable, eligible_lots = _allocatable_for_stock(
            s, sc := scope, stock_row=stock_row, at=at
        )

        take_qty = req_qty
        reject_reason = None
        if not contingency_overcommit:
            if remaining_demand < req_qty:
                if policy == "all_or_nothing":
                    raise Problem(409, "demand_already_committed")
                take_qty = min(take_qty, remaining_demand)
                reject_reason = "demand_already_committed"

        if allocatable < take_qty:
            if policy == "all_or_nothing":
                if stock_row.on_hand - stock_row.reserved >= take_qty:
                    raise Problem(409, "expired_or_unsuitable_stock")
                raise Problem(409, "insufficient_stock")
            take_qty = min(take_qty, allocatable)
            reject_reason = (
                "expired_or_unsuitable_stock"
                if stock_row.on_hand - stock_row.reserved > allocatable
                else "insufficient_stock"
            )

        if take_qty <= 0:
            if policy == "all_or_nothing":
                raise Problem(409, reject_reason or "insufficient_stock")
            rejected_outcomes.append(
                ExecutionItemOutcome(
                    incident_id=UUID(inc_id),
                    warehouse_id=UUID(wh_id),
                    resource_id=UUID(res_id),
                    stock_id=UUID(stock_row.stock_id),
                    unit=stock_row.unit,
                    requested_quantity=req_qty,
                    accepted_quantity=0,
                    rejected_quantity=req_qty,
                    reason=reject_reason or "insufficient_stock",
                )
            )
            continue

        lot_takes: list[tuple[str, int]] = []
        if eligible_lots:
            rem_lot = take_qty
            for lot in eligible_lots:
                if rem_lot <= 0:
                    break
                lt = min(rem_lot, lot.on_hand - lot.reserved)
                lot_upd = s.execute(
                    update(stock_lots)
                    .where(
                        stock_lots.c.disaster_id == sc,
                        stock_lots.c.lot_id == lot.lot_id,
                        stock_lots.c.version == lot.version,
                        stock_lots.c.on_hand - stock_lots.c.reserved >= lt,
                        stock_lots.c.suitability == "suitable",
                    )
                    .values(
                        reserved=stock_lots.c.reserved + lt,
                        version=stock_lots.c.version + 1,
                        updated_at=at,
                    )
                )
                if lot_upd.rowcount != 1:
                    raise Problem(409, "insufficient_stock")
                lot_takes.append((lot.lot_id, lt))
                rem_lot -= lt

        conds = [
            inventory.c.disaster_id == sc,
            inventory.c.stock_id == stock_row.stock_id,
            inventory.c.on_hand - inventory.c.reserved >= take_qty,
            literal(take_qty) > 0,
        ]
        if exp_stock_ver is not None:
            conds.append(inventory.c.version == exp_stock_ver)
        upd = s.execute(
            update(inventory)
            .where(*conds)
            .values(
                reserved=inventory.c.reserved + take_qty,
                version=inventory.c.version + 1,
                updated_at=at,
            )
            .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
        ).first()
        if not upd:
            raise Problem(
                409, "stale_version" if exp_stock_ver is not None else "insufficient_stock"
            )

        running_stock_ver[stock_row.stock_id] = upd.version
        running_demand_extra[dkey] += take_qty
        accepted_rows.append(
            (
                {
                    "incident_id": inc_id,
                    "warehouse_id": wh_id,
                    "resource_id": res_id,
                    "stock_id": stock_row.stock_id,
                    "unit": stock_row.unit,
                    "requested": req_qty,
                    "accepted": take_qty,
                    "rejected": req_qty - take_qty,
                    "reason": reject_reason if take_qty < req_qty else None,
                    "stock_version": upd.version,
                    "on_hand_after": upd.on_hand,
                    "reserved_after": upd.reserved,
                },
                take_qty,
                stock_row.stock_id,
                lot_takes,
            )
        )

    if not accepted_rows:
        raise Problem(409, rejected_outcomes[0].reason if rejected_outcomes else "conflict")

    # Group accepted items into one assignment per incident.
    by_inc: dict[str, list[tuple[dict, int, str, list[tuple[str, int]]]]] = defaultdict(list)
    for row in accepted_rows:
        by_inc[row[0]["incident_id"]].append(row)

    exec_plan_id = plan_id
    if exec_plan_id is None:
        # Materialize an executed direct plan envelope so v2.assignments.plan_id FK holds cleanly.
        exec_plan_id = str(uuid4())
        direct_prop = {
            "schema_version": 1,
            "disaster_id": scope,
            "plan_id": exec_plan_id,
            "version": 1,
            "state": "proposed",
            "expires_at": at,
            "items": [
                {
                    "incident_id": r[0]["incident_id"],
                    "incident_version": 1,
                    "warehouse_id": r[0]["warehouse_id"],
                    "resource_id": r[0]["resource_id"],
                    "stock_version": r[0]["stock_version"],
                    "quantity": r[1],
                    "unit": r[0]["unit"],
                }
                for r in accepted_rows
            ],
        }
        s.execute(
            plans.insert().values(
                disaster_id=scope,
                plan_id=exec_plan_id,
                proposal_json=json.dumps(direct_prop),
                status="executed",
                expires_at=at,
                version=2,
                updated_at=at,
            )
        )

    assignment_ids: list[UUID] = []
    # Track per-stock items inside one assignment (inventory guarantees distinct stock_id per warehouse/resource,
    # merge duplicate (inc, stock_id) lines defensively if a proposal contains two rows for same stock).
    for inc_id, inc_lines in by_inc.items():
        aid = str(uuid4())
        assignment_ids.append(UUID(aid))
        s.execute(
            assignments.insert().values(
                disaster_id=scope,
                assignment_id=aid,
                plan_id=exec_plan_id,
                incident_id=inc_id,
                user_id=assignee,
                status="planned",
                version=1,
                updated_at=at,
            )
        )
        s.execute(
            assignment_states.insert().values(
                disaster_id=scope,
                assignment_id=aid,
                lifecycle_status="reserved",
                version=1,
                reconciliation_reason=None,
                updated_at=at,
            )
        )
        s.execute(
            assignment_mission_states.insert().values(
                disaster_id=scope,
                assignment_id=aid,
                owner_user_id=assignee,
                mission_status="assigned",
                version=1,
                updated_at=at,
            )
        )
        merged_by_stock: dict[str, dict] = {}
        for meta, take_qty, sid, lot_takes in inc_lines:
            _append_ledger(
                s,
                scope,
                request_id=req_id,
                stock_id=sid,
                lot_id=lot_takes[0][0] if len(lot_takes) == 1 else None,
                kind="reserve",
                v2_kind="reserve",
                qty=take_qty,
                delta_on_hand=0,
                delta_reserved=take_qty,
                delta_in_transit=0,
                delta_delivered=0,
                on_hand_after=meta["on_hand_after"],
                reserved_after=meta["reserved_after"],
                stock_version=meta["stock_version"],
                actor_id=actor.user,
                actor_origin="coordinator",
                reason="allocation_reserved"
                if not contingency_overcommit
                else f"contingency: {contingency_reason}",
                reference_kind="assignment",
                reference_id=aid,
                at=at,
            )
            if sid not in merged_by_stock:
                merged_by_stock[sid] = {
                    "qty": take_qty,
                    "lot_takes": list(lot_takes),
                }
            else:
                merged_by_stock[sid]["qty"] += take_qty
                merged_by_stock[sid]["lot_takes"].extend(lot_takes)

            outcome = ExecutionItemOutcome(
                incident_id=UUID(meta["incident_id"]),
                warehouse_id=UUID(meta["warehouse_id"]),
                resource_id=UUID(meta["resource_id"]),
                stock_id=UUID(sid),
                unit=meta["unit"],
                requested_quantity=meta["requested"],
                accepted_quantity=take_qty,
                rejected_quantity=meta["rejected"],
                reason=meta["reason"],
                assignment_id=UUID(aid),
            )
            accepted_outcomes.append(outcome)
            if meta["rejected"] > 0:
                rejected_outcomes.append(outcome)

        for sid, entry in merged_by_stock.items():
            item_id = str(uuid4())
            qty_total = entry["qty"]
            s.execute(
                items.insert().values(
                    disaster_id=scope,
                    item_id=item_id,
                    assignment_id=aid,
                    stock_id=sid,
                    quantity=qty_total,
                    version=1,
                )
            )
            s.execute(
                assignment_item_custody.insert().values(
                    disaster_id=scope,
                    item_id=item_id,
                    assignment_id=aid,
                    stock_id=sid,
                    authorized_qty=qty_total,
                    reserved_qty=qty_total,
                    picked_up_qty=0,
                    in_transit_qty=0,
                    delivered_qty=0,
                    returned_qty=0,
                    reconciled_loss_qty=0,
                    version=1,
                    updated_at=at,
                )
            )
            lot_agg: Counter[str] = Counter()
            for lid, lq in entry["lot_takes"]:
                lot_agg[lid] += lq
            for lid, lq in lot_agg.items():
                s.execute(
                    assignment_lot_holds.insert().values(
                        disaster_id=scope,
                        hold_id=str(uuid4()),
                        item_id=item_id,
                        assignment_id=aid,
                        lot_id=lid,
                        reserved_qty=lq,
                        picked_up_qty=0,
                        in_transit_qty=0,
                        delivered_qty=0,
                        returned_qty=0,
                        reconciled_loss_qty=0,
                        version=1,
                        updated_at=at,
                    )
                )

    exec_status = "partial_committed" if rejected_outcomes else "committed"
    exec_id = str(uuid4())
    s.execute(
        allocation_executions.insert().values(
            disaster_id=scope,
            execution_id=exec_id,
            plan_id=exec_plan_id,
            request_id=req_id,
            actor_id=actor.user,
            policy=policy,
            status=exec_status,
            snapshot_fingerprint=snapshot_fingerprint,
            relevant_versions_json=json.dumps(relevant_versions),
            accepted_json=json.dumps([a.model_dump(mode="json") for a in accepted_outcomes]),
            rejected_json=json.dumps([r.model_dump(mode="json") for r in rejected_outcomes]),
            unfulfilled_json=json.dumps([u.model_dump(mode="json") for u in rejected_outcomes]),
            contingency_overcommit=int(contingency_overcommit),
            override_reason=contingency_reason,
            medical_approval_reason=medical_approval_reason,
            executed_at=at,
        )
    )
    if contingency_overcommit:
        trace(s, scope, "allocation.contingency_override", exec_id, correlation, actor.user)
    trace(s, scope, "allocation.executed", exec_id, correlation, actor.user)
    return ExecutionResult(
        schema_version=1,
        plan_id=UUID(exec_plan_id),
        execution_id=UUID(exec_id),
        status=exec_status,
        policy=policy,
        version=2,
        assignment_ids=assignment_ids,
        accepted_items=accepted_outcomes,
        rejected_items=rejected_outcomes,
        unfulfilled_items=rejected_outcomes,
    )


def execute_plan(
    engine,
    scope: str,
    plan_id: UUID,
    identity,
    item: ExecutePlanRequest,
    correlation: UUID,
) -> ExecutionResult:
    """Execute a proposed or approved plan atomically under version, demand, lot, and medical guards."""
    pid = str(plan_id)

    def apply(s, sc, actor, req_id):
        plan = s.execute(select(plans).filter_by(disaster_id=sc, plan_id=pid)).first()
        if not plan:
            raise Problem(404, "not_found")
        if plan.status not in ("proposed", "approved"):
            raise Problem(409, "conflict")
        if plan.version != item.expected_version:
            raise Problem(409, "stale_version")
        state_row = s.execute(
            select(allocation_plan_states).filter_by(disaster_id=sc, plan_id=pid)
        ).first()
        if state_row and state_row.stale:
            raise Problem(409, "stale_version")
        try:
            recommendation = Recommendation.model_validate_json(plan.proposal_json)
            expiry = datetime.fromisoformat(plan.expires_at).astimezone(UTC)
        except Exception as exc:
            raise Problem(409, "conflict") from exc
        current = now()
        if (
            expiry <= current
            or str(recommendation.disaster_id) != sc
            or str(recommendation.plan_id) != pid
        ):
            raise Problem(409, "stale_version")

        # Check zone snapshot freshness for zones referenced in this plan context.
        ctx = s.execute(
            select(allocation_plan_contexts).filter_by(disaster_id=sc, plan_id=pid)
        ).first()
        zone_vers = {}
        if ctx:
            zone_vers = json.loads(ctx.zone_versions_json)
            for zid, zinfo in zone_vers.items():
                latest_z = s.execute(
                    select(zone_assessments)
                    .filter_by(disaster_id=sc, zone_id=zid, stale=0)
                    .order_by(zone_assessments.c.computed_at.desc())
                    .limit(1)
                ).first()
                if not latest_z or latest_z.assessment_id != zinfo.get("assessment_id"):
                    raise Problem(409, "stale_version")

        lines = [
            {
                "incident_id": str(ln.incident_id),
                "expected_incident_version": ln.incident_version,
                "warehouse_id": str(ln.warehouse_id),
                "resource_id": str(ln.resource_id),
                "expected_stock_version": ln.stock_version,
                "base_qty": ln.quantity,
                "unit": ln.unit,
                "expected_unit": ln.unit,
            }
            for ln in recommendation.items
        ]
        at = stamp(current)
        res = _execute_lines(
            s,
            sc,
            actor,
            plan_id=pid,
            req_id=req_id,
            policy=item.policy,
            volunteer_id=item.volunteer_id,
            contingency_overcommit=item.contingency_overcommit,
            contingency_reason=item.contingency_reason,
            medical_approval_reason=item.medical_approval_reason,
            lines=lines,
            snapshot_fingerprint=(
                state_row.snapshot_fingerprint
                if state_row
                else _canonical_fingerprint({"plan": pid})
            ),
            relevant_versions={"zones": zone_vers, "plan_version": plan.version},
            at=at,
            correlation=correlation,
        )
        new_plan_ver = plan.version + 1
        s.execute(
            update(plans)
            .filter_by(disaster_id=sc, plan_id=pid, version=plan.version)
            .values(status="executed", version=new_plan_ver, updated_at=at)
        )
        return res.model_copy(update={"version": new_plan_ver})

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        pid,
        "plan.executed",
        item.request_id,
        item.model_dump(mode="json"),
        ExecutionResult,
        apply,
        inventory_write=True,
    )


def reserve_direct(
    engine,
    scope: str,
    identity,
    item: ReserveAllocationRequest,
    correlation: UUID,
) -> ExecutionResult:
    inc_id = str(item.incident_id)

    def apply(s, sc, actor, req_id):
        at = stamp(now())
        lines = [
            {
                "incident_id": inc_id,
                "expected_incident_version": item.expected_incident_version,
                "warehouse_id": str(ln.warehouse_id),
                "resource_id": str(ln.resource_id),
                "expected_stock_version": ln.expected_stock_version,
                "quantity": ln.quantity,
                "unit": ln.unit,
            }
            for ln in item.items
        ]
        return _execute_lines(
            s,
            sc,
            actor,
            plan_id=None,
            req_id=req_id,
            policy=item.policy,
            volunteer_id=item.volunteer_id,
            contingency_overcommit=item.contingency_overcommit,
            contingency_reason=item.contingency_reason,
            medical_approval_reason=item.medical_approval_reason,
            lines=lines,
            snapshot_fingerprint=_canonical_fingerprint(item.model_dump(mode="json")),
            relevant_versions={"incident_id": inc_id},
            at=at,
            correlation=correlation,
        )

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        inc_id,
        "allocation.reserved",
        item.request_id,
        item.model_dump(mode="json"),
        ExecutionResult,
        apply,
        inventory_write=True,
    )


def _assignment_detail_tx(s, scope: str, assignment_id: str) -> AssignmentDetailView:
    task = s.execute(
        select(assignments).filter_by(disaster_id=scope, assignment_id=assignment_id)
    ).first()
    if not task:
        raise Problem(404, "not_found")
    st_row = s.execute(
        select(assignment_states).filter_by(disaster_id=scope, assignment_id=assignment_id)
    ).first()
    if st_row:
        lifecycle = st_row.lifecycle_status
        reconcile_reason = st_row.reconciliation_reason
    else:
        lifecycle = {
            "planned": "reserved",
            "dispatched": "in_transit",
            "completed": "fully_delivered",
            "cancelled": "cancelled",
        }[task.status]
        reconcile_reason = None

    cust_rows = s.execute(
        select(
            assignment_item_custody,
            inventory.c.resource_id,
            resources.c.unit,
        )
        .join(
            inventory,
            (inventory.c.disaster_id == scope)
            & (inventory.c.stock_id == assignment_item_custody.c.stock_id),
        )
        .join(
            resources,
            (resources.c.disaster_id == scope)
            & (resources.c.resource_id == inventory.c.resource_id),
        )
        .where(
            assignment_item_custody.c.disaster_id == scope,
            assignment_item_custody.c.assignment_id == assignment_id,
        )
        .order_by(assignment_item_custody.c.item_id)
    ).all()

    items_view = []
    for c in cust_rows:
        holds = s.execute(
            select(assignment_lot_holds, stock_lots.c.lot_code)
            .join(
                stock_lots,
                (stock_lots.c.disaster_id == scope)
                & (stock_lots.c.lot_id == assignment_lot_holds.c.lot_id),
            )
            .where(
                assignment_lot_holds.c.disaster_id == scope,
                assignment_lot_holds.c.item_id == c.item_id,
            )
            .order_by(assignment_lot_holds.c.hold_id)
        ).all()
        items_view.append(
            AssignmentItemCustodyView(
                item_id=UUID(c.item_id),
                stock_id=UUID(c.stock_id),
                resource_id=UUID(c.resource_id),
                unit=c.unit,
                authorized_qty=c.authorized_qty,
                reserved_qty=c.reserved_qty,
                picked_up_qty=c.picked_up_qty,
                in_transit_qty=c.in_transit_qty,
                delivered_qty=c.delivered_qty,
                returned_qty=c.returned_qty,
                reconciled_loss_qty=c.reconciled_loss_qty,
                lots=[
                    {
                        "lot_id": h.lot_id,
                        "lot_code": h.lot_code,
                        "reserved_qty": h.reserved_qty,
                        "picked_up_qty": h.picked_up_qty,
                        "in_transit_qty": h.in_transit_qty,
                        "delivered_qty": h.delivered_qty,
                        "returned_qty": h.returned_qty,
                        "reconciled_loss_qty": h.reconciled_loss_qty,
                    }
                    for h in holds
                ],
            )
        )
    return AssignmentDetailView(
        schema_version=1,
        assignment_id=UUID(task.assignment_id),
        plan_id=UUID(task.plan_id),
        incident_id=UUID(task.incident_id),
        user_id=UUID(task.user_id),
        status=task.status,
        lifecycle_status=lifecycle,
        version=task.version,
        reconciliation_reason=reconcile_reason,
        items=items_view,
    )


def get_assignment_detail(
    engine, scope: str, assignment_id: UUID, identity
) -> AssignmentDetailView:
    aid = str(assignment_id)
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        view = _assignment_detail_tx(s, scope, aid)
        if actor.role == "volunteer" and str(view.user_id) != actor.user:
            raise Problem(404, "not_found")
        return view


def get_stock_detail(engine, scope: str, stock_id: UUID, identity) -> StockDetailView:
    sid = str(stock_id)
    with reading(engine) as s:
        authorize(s, scope, identity, "coordinator")
        row = s.execute(
            select(inventory, resources.c.unit)
            .join(
                resources,
                (resources.c.disaster_id == scope)
                & (resources.c.resource_id == inventory.c.resource_id),
            )
            .where(inventory.c.disaster_id == scope, inventory.c.stock_id == sid)
        ).first()
        if not row:
            raise Problem(404, "not_found")
        pol = s.execute(
            select(resource_policies).filter_by(disaster_id=scope, resource_id=row.resource_id)
        ).first()
        at = stamp(now())
        allocatable, _ = _allocatable_for_stock(s, scope, row, at)
        lots = s.execute(
            select(stock_lots)
            .filter_by(disaster_id=scope, stock_id=sid)
            .order_by(stock_lots.c.lot_id)
        ).all()
        ledger = s.execute(
            select(stock_ledger)
            .filter_by(disaster_id=scope, stock_id=sid)
            .order_by(stock_ledger.c.recorded_at, stock_ledger.c.entry_id)
        ).all()
        return StockDetailView(
            schema_version=1,
            stock_id=UUID(row.stock_id),
            warehouse_id=UUID(row.warehouse_id),
            resource_id=UUID(row.resource_id),
            unit=row.unit,
            on_hand=row.on_hand,
            reserved=row.reserved,
            available=row.on_hand - row.reserved,
            allocatable=allocatable,
            version=row.version,
            category=pol.category if pol else "general",
            restricted_medical=bool(pol.restricted_medical) if pol else False,
            lots=[
                {
                    "lot_id": lot.lot_id,
                    "lot_code": lot.lot_code,
                    "expires_at": lot.expires_at,
                    "suitability": lot.suitability,
                    "on_hand": lot.on_hand,
                    "reserved": lot.reserved,
                    "available": lot.on_hand - lot.reserved,
                    "version": lot.version,
                }
                for lot in lots
            ],
            movements=[
                {
                    "entry_id": m.entry_id,
                    "kind": m.kind,
                    "quantity": m.quantity,
                    "delta_on_hand": m.delta_on_hand,
                    "delta_reserved": m.delta_reserved,
                    "delta_in_transit": m.delta_in_transit,
                    "delta_delivered": m.delta_delivered,
                    "on_hand_after": m.on_hand_after,
                    "reserved_after": m.reserved_after,
                    "stock_version": m.stock_version,
                    "actor_origin": m.actor_origin,
                    "reason": m.reason,
                    "reference_kind": m.reference_kind,
                    "reference_id": m.reference_id,
                    "recorded_at": m.recorded_at,
                }
                for m in ledger
            ],
        )


def _load_task_and_custody(s, scope: str, aid: str, actor, expected_version: int):
    task = s.execute(select(assignments).filter_by(disaster_id=scope, assignment_id=aid)).first()
    if not task:
        raise Problem(404, "not_found")
    if actor.role == "volunteer":
        if task.user_id != actor.user:
            raise Problem(404, "not_found")
    else:
        _require_inv_write(actor)
    if task.version != expected_version:
        raise Problem(409, "stale_version")
    st_row = s.execute(
        select(assignment_states).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    if not st_row:
        raise Problem(409, "invalid_transition")
    cust_rows = s.execute(
        select(assignment_item_custody, inventory.c.resource_id, resources.c.unit)
        .join(
            inventory,
            (inventory.c.disaster_id == scope)
            & (inventory.c.stock_id == assignment_item_custody.c.stock_id),
        )
        .join(
            resources,
            (resources.c.disaster_id == scope)
            & (resources.c.resource_id == inventory.c.resource_id),
        )
        .where(
            assignment_item_custody.c.disaster_id == scope,
            assignment_item_custody.c.assignment_id == aid,
        )
        .order_by(assignment_item_custody.c.item_id)
    ).all()
    if not cust_rows:
        raise Problem(409, "conflict")
    return task, st_row, cust_rows


def _match_action_items(
    cust_rows, req_items, *, default_field: str
) -> list[tuple[object, int, LotSuitability]]:
    if req_items is None:
        selected = [
            (c, getattr(c, default_field), "suitable")
            for c in cust_rows
            if getattr(c, default_field) > 0
        ]
        if not selected:
            raise Problem(409, "conflict")
        return selected

    resolved = []
    seen_items: set[str] = set()
    for line in req_items:
        matches = [
            c
            for c in cust_rows
            if (not line.stock_id or c.stock_id == str(line.stock_id))
            and (not line.resource_id or c.resource_id == str(line.resource_id))
        ]
        if len(matches) != 1 or matches[0].item_id in seen_items:
            raise Problem(404 if not matches else 409, "not_found" if not matches else "conflict")
        c = matches[0]
        seen_items.add(c.item_id)
        qty = to_base_units(line.quantity, line.unit, c.unit, allow_negative=False)
        resolved.append((c, qty, line.suitability))
    return resolved


def _update_assignment_lifecycle(
    s,
    scope: str,
    aid: str,
    task_version: int,
    v2_status: str,
    lifecycle: str,
    at: str,
    reason: str | None = None,
) -> None:
    s.execute(
        update(assignments)
        .filter_by(disaster_id=scope, assignment_id=aid, version=task_version)
        .values(status=v2_status, version=task_version + 1, updated_at=at)
    )
    vals: dict[str, object] = {
        "lifecycle_status": lifecycle,
        "version": assignment_states.c.version + 1,
        "updated_at": at,
    }
    if reason is not None:
        vals["reconciliation_reason"] = reason
    s.execute(
        update(assignment_states).filter_by(disaster_id=scope, assignment_id=aid).values(**vals)
    )
    mission_target = {
        "fully_delivered": "completed",
        "cancelled": "cancelled",
        "failed": "cancelled",
        "returned": "cancelled",
        "reconciliation_required": "reconciliation_required",
    }.get(lifecycle)
    if mission_target is not None:
        ms_vals: dict[str, object] = {
            "mission_status": mission_target,
            "version": assignment_mission_states.c.version + 1,
            "updated_at": at,
        }
        if mission_target == "completed":
            ms_vals["completed_at"] = at
        if reason is not None:
            ms_vals["last_note"] = reason[:512]
        s.execute(
            update(assignment_mission_states)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .values(**ms_vals)
        )
        s.execute(
            responder_active_missions.delete().where(
                responder_active_missions.c.disaster_id == scope,
                responder_active_missions.c.assignment_id == aid,
            )
        )
    if lifecycle in (
        "picked_up",
        "partially_delivered",
        "fully_delivered",
        "cancelled",
        "failed",
        "returned",
        "reconciliation_required",
    ):
        ext_target = "completed" if lifecycle == "fully_delivered" else lifecycle
        ext_row = s.execute(
            select(mission_lifecycle_extensions).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if ext_row:
            s.execute(
                update(mission_lifecycle_extensions)
                .filter_by(disaster_id=scope, assignment_id=aid)
                .values(
                    extended_status=ext_target,
                    reason=reason[:512] if reason is not None else ext_row.reason,
                    version=ext_row.version + 1,
                    updated_at=at,
                )
            )
        else:
            s.execute(
                mission_lifecycle_extensions.insert().values(
                    disaster_id=scope,
                    assignment_id=aid,
                    extended_status=ext_target,
                    reason=reason[:512] if reason is not None else None,
                    version=1,
                    updated_at=at,
                )
            )


def pickup_assignment(
    engine, scope: str, assignment_id: UUID, identity, item: CustodyActionRequest, correlation: UUID
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status not in ("reserved", "picked_up"):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        from backend.responders import accept_on_pickup

        accept_on_pickup(s, sc, task, st_row, actor, req_id, at, correlation)
        targets = _match_action_items(cust_rows, item.items, default_field="reserved_qty")
        origin: Literal["coordinator", "volunteer"] = (
            "volunteer" if actor.role == "volunteer" else "coordinator"
        )
        for c, qty, _ in targets:
            if qty > c.reserved_qty:
                raise Problem(409, "insufficient_reserved_quantity")
            holds = s.execute(
                select(
                    assignment_lot_holds,
                    stock_lots.c.suitability,
                    stock_lots.c.expires_at,
                    stock_lots.c.version.label("lver"),
                )
                .join(
                    stock_lots,
                    (stock_lots.c.disaster_id == sc)
                    & (stock_lots.c.lot_id == assignment_lot_holds.c.lot_id),
                )
                .where(
                    assignment_lot_holds.c.disaster_id == sc,
                    assignment_lot_holds.c.item_id == c.item_id,
                    assignment_lot_holds.c.reserved_qty > 0,
                )
                .order_by(assignment_lot_holds.c.hold_id)
            ).all()
            picked_lot_id = holds[0].lot_id if len(holds) == 1 else None
            if holds:
                rem = qty
                for h in holds:
                    if rem <= 0:
                        break
                    if not _is_lot_eligible(h, at):
                        raise Problem(409, "expired_or_unsuitable_stock")
                    tk = min(rem, h.reserved_qty)
                    lot_upd = s.execute(
                        update(stock_lots)
                        .where(
                            stock_lots.c.disaster_id == sc,
                            stock_lots.c.lot_id == h.lot_id,
                            stock_lots.c.on_hand >= tk,
                            stock_lots.c.reserved >= tk,
                            stock_lots.c.suitability == "suitable",
                        )
                        .values(
                            on_hand=stock_lots.c.on_hand - tk,
                            reserved=stock_lots.c.reserved - tk,
                            version=stock_lots.c.version + 1,
                            updated_at=at,
                        )
                    )
                    if lot_upd.rowcount != 1:
                        raise Problem(409, "expired_or_unsuitable_stock")
                    s.execute(
                        update(assignment_lot_holds)
                        .filter_by(disaster_id=sc, hold_id=h.hold_id)
                        .values(
                            reserved_qty=assignment_lot_holds.c.reserved_qty - tk,
                            picked_up_qty=assignment_lot_holds.c.picked_up_qty + tk,
                            in_transit_qty=assignment_lot_holds.c.in_transit_qty + tk,
                            version=assignment_lot_holds.c.version + 1,
                            updated_at=at,
                        )
                    )
                    rem -= tk
            upd = s.execute(
                update(inventory)
                .where(
                    inventory.c.disaster_id == sc,
                    inventory.c.stock_id == c.stock_id,
                    inventory.c.on_hand >= qty,
                    inventory.c.reserved >= qty,
                )
                .values(
                    on_hand=inventory.c.on_hand - qty,
                    reserved=inventory.c.reserved - qty,
                    version=inventory.c.version + 1,
                    updated_at=at,
                )
                .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
            ).first()
            if not upd:
                raise Problem(409, "insufficient_stock")
            s.execute(
                update(assignment_item_custody)
                .filter_by(disaster_id=sc, item_id=c.item_id)
                .values(
                    reserved_qty=assignment_item_custody.c.reserved_qty - qty,
                    picked_up_qty=assignment_item_custody.c.picked_up_qty + qty,
                    in_transit_qty=assignment_item_custody.c.in_transit_qty + qty,
                    version=assignment_item_custody.c.version + 1,
                    updated_at=at,
                )
            )
            _append_ledger(
                s,
                sc,
                request_id=req_id,
                stock_id=c.stock_id,
                lot_id=picked_lot_id,
                kind="pickup",
                v2_kind="issue",
                qty=qty,
                delta_on_hand=-qty,
                delta_reserved=-qty,
                delta_in_transit=qty,
                delta_delivered=0,
                on_hand_after=upd.on_hand,
                reserved_after=upd.reserved,
                stock_version=upd.version,
                actor_id=actor.user,
                actor_origin=origin,
                reason=item.reason or "assignment_pickup",
                reference_kind="assignment",
                reference_id=aid,
                at=at,
            )

        _update_assignment_lifecycle(s, sc, aid, task.version, "dispatched", "picked_up", at)
        trace(s, sc, "assignment.picked_up", aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("volunteer", "coordinator"),
        aid,
        "assignment.picked_up",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
    )


def _verify_dispatch_route_gate(
    s, sc: str, aid: str, actor, item: DispatchRequest, correlation: UUID
) -> None:
    """Enforce verified applicable route before dispatch whenever routing or hazards exist."""
    graph = s.execute(select(road_graphs).filter_by(disaster_id=sc, graph_id=sc)).first()
    rs = s.execute(
        select(assignment_route_states).filter_by(disaster_id=sc, assignment_id=aid)
    ).first()
    if graph is None and rs is None and not item.require_verified_route:
        return
    if rs is None or rs.current_route_id is None or rs.status != "feasible":
        raise Problem(409, "route_stale" if rs and rs.status == "stale" else "route_not_feasible")
    if (
        graph is None
        or rs.graph_version != graph.graph_version
        or rs.hazard_version != graph.hazard_version
    ):
        raise Problem(409, "route_stale")
    rec = s.execute(
        select(route_records).filter_by(disaster_id=sc, route_id=rs.current_route_id)
    ).first()
    if (
        not rec
        or rec.status != "feasible"
        or rec.from_node_id != rs.from_node_id
        or rec.to_node_id != rs.to_node_id
    ):
        raise Problem(409, "route_stale")

    used_roads = set(json.loads(rec.road_ids_json))
    node_zone = {
        n.node_id: n.zone_id
        for n in s.execute(
            select(road_nodes.c.node_id, road_nodes.c.zone_id).filter_by(disaster_id=sc)
        ).all()
    }
    edge_zones = set()
    for e in s.execute(select(road_edges).filter_by(disaster_id=sc)).all():
        if e.road_id in used_roads:
            for nid in (e.source_node_id, e.destination_node_id):
                if node_zone.get(nid):
                    edge_zones.add(node_zone[nid])
    for h in s.execute(select(authoritative_hazards).filter_by(disaster_id=sc)).all():
        touches = (bool(h.road_id) and h.road_id in used_roads) or (
            h.road_id is None and bool(h.zone_id) and h.zone_id in edge_zones
        )
        if not touches:
            continue
        bmodes = set(json.loads(h.blocked_modes_json))
        mode_hit = ("all" in bmodes) or (rs.transport_mode in bmodes) or (not bmodes)
        if h.operational_state == "confirmed_blocked" or (
            h.operational_state in ("confirmed_restricted", "temporarily_restricted") and mode_hit
        ):
            raise Problem(409, "route_blocked_by_hazard")

    if rs.requires_manual_review:
        if actor.role != "coordinator" or not item.override_reason:
            raise Problem(409, "route_manual_review_required")
        trace(s, sc, "assignment.dispatch_override", aid, correlation, actor.user)


def dispatch_assignment(
    engine, scope: str, assignment_id: UUID, identity, item: DispatchRequest, correlation: UUID
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, _req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status != "picked_up" or not any(
            c.in_transit_qty > 0 for c in cust_rows
        ):
            raise Problem(409, "invalid_transition")
        from backend.responders import guard_mission_work

        guard_mission_work(s, sc, aid)
        _verify_dispatch_route_gate(s, sc, aid, actor, item, correlation)
        at = stamp(now())
        _update_assignment_lifecycle(s, sc, aid, task.version, "dispatched", "in_transit", at)
        trace(s, sc, "assignment.in_transit", aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("volunteer", "coordinator"),
        aid,
        "assignment.in_transit",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
    )


def deliver_assignment(
    engine,
    scope: str,
    assignment_id: UUID,
    identity,
    item: CustodyActionRequest,
    correlation: UUID,
    *,
    settings: Settings | None = None,
) -> AssignmentDetailView:
    from backend.delivery_ops import _apply_custody_delivery_and_enqueue_tx, _delivery_fingerprint

    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status not in ("picked_up", "in_transit", "partially_delivered"):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        targets = _match_action_items(cust_rows, item.items, default_field="in_transit_qty")
        res_names = {
            r.resource_id: r.name
            for r in s.execute(
                select(resources.c.resource_id, resources.c.name).filter_by(disaster_id=sc)
            ).all()
        }
        stk_wh = {
            inv.stock_id: inv.warehouse_id
            for inv in s.execute(
                select(inventory.c.stock_id, inventory.c.warehouse_id).filter_by(disaster_id=sc)
            ).all()
        }
        resolved = [
            (c, qty, res_names.get(c.resource_id, "Resource"), stk_wh[c.stock_id])
            for c, qty, _ in targets
        ]
        fp = _delivery_fingerprint(
            sc,
            aid,
            item.expected_version,
            datetime.fromisoformat(at),
            [(c, q) for c, q, _, _ in resolved],
            "none",
            None,
        )
        _apply_custody_delivery_and_enqueue_tx(
            s,
            settings,
            sc,
            task,
            st_row,
            cust_rows,
            resolved,
            event_id=req_id,
            actor=actor,
            reported_at=at,
            received_at=at,
            at=at,
            fp=fp,
            evidence_kind="none",
            evidence_ref=None,
            evidence_status="submitted",
            requires_reconciliation=False,
            original_json=item.model_dump_json(),
            req_id_for_ledger=req_id,
            reason=item.reason or "assignment_delivered",
            correlation=correlation,
            expected_version_for_obs=item.expected_version,
        )
        new_st = s.execute(
            select(assignment_states.c.lifecycle_status).filter_by(
                disaster_id=sc, assignment_id=aid
            )
        ).scalar_one()
        trace(s, sc, "assignment." + new_st, aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("volunteer", "coordinator"),
        aid,
        "assignment.delivered",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
    )


def return_assignment(
    engine, scope: str, assignment_id: UUID, identity, item: CustodyActionRequest, correlation: UUID
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status not in (
            "picked_up",
            "in_transit",
            "partially_delivered",
            "held",
            "reconciliation_required",
        ):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        targets = _match_action_items(cust_rows, item.items, default_field="in_transit_qty")
        origin: Literal["coordinator", "volunteer"] = (
            "volunteer" if actor.role == "volunteer" else "coordinator"
        )
        for c, qty, ret_suitability in targets:
            if qty > c.in_transit_qty:
                raise Problem(409, "excess_return")
            holds = s.execute(
                select(assignment_lot_holds)
                .filter_by(disaster_id=sc, item_id=c.item_id)
                .where(assignment_lot_holds.c.in_transit_qty > 0)
                .order_by(assignment_lot_holds.c.hold_id)
            ).all()
            ret_lot_id = None
            if holds:
                rem = qty
                for h in holds:
                    if rem <= 0:
                        break
                    tk = min(rem, h.in_transit_qty)
                    s.execute(
                        update(assignment_lot_holds)
                        .filter_by(disaster_id=sc, hold_id=h.hold_id)
                        .values(
                            in_transit_qty=assignment_lot_holds.c.in_transit_qty - tk,
                            returned_qty=assignment_lot_holds.c.returned_qty + tk,
                            version=assignment_lot_holds.c.version + 1,
                            updated_at=at,
                        )
                    )
                    if ret_suitability == "suitable":
                        s.execute(
                            update(stock_lots)
                            .filter_by(disaster_id=sc, lot_id=h.lot_id)
                            .values(
                                on_hand=stock_lots.c.on_hand + tk,
                                version=stock_lots.c.version + 1,
                                updated_at=at,
                            )
                        )
                        ret_lot_id = ret_lot_id or h.lot_id
                    else:
                        code = f"RETURNED-{ret_suitability.upper()}"
                        bad_lot = s.execute(
                            select(stock_lots).filter_by(
                                disaster_id=sc, stock_id=c.stock_id, lot_code=code
                            )
                        ).first()
                        if bad_lot:
                            s.execute(
                                update(stock_lots)
                                .filter_by(disaster_id=sc, lot_id=bad_lot.lot_id)
                                .values(
                                    on_hand=stock_lots.c.on_hand + tk,
                                    version=stock_lots.c.version + 1,
                                    updated_at=at,
                                )
                            )
                            ret_lot_id = ret_lot_id or bad_lot.lot_id
                        else:
                            nlid = str(uuid4())
                            s.execute(
                                stock_lots.insert().values(
                                    disaster_id=sc,
                                    lot_id=nlid,
                                    stock_id=c.stock_id,
                                    lot_code=code,
                                    expires_at=None,
                                    suitability=ret_suitability,
                                    on_hand=tk,
                                    reserved=0,
                                    version=1,
                                    updated_at=at,
                                )
                            )
                            ret_lot_id = ret_lot_id or nlid
                    rem -= tk
            upd = s.execute(
                update(inventory)
                .filter_by(disaster_id=sc, stock_id=c.stock_id)
                .values(
                    on_hand=inventory.c.on_hand + qty,
                    version=inventory.c.version + 1,
                    updated_at=at,
                )
                .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
            ).first()
            s.execute(
                update(assignment_item_custody)
                .filter_by(disaster_id=sc, item_id=c.item_id)
                .values(
                    in_transit_qty=assignment_item_custody.c.in_transit_qty - qty,
                    returned_qty=assignment_item_custody.c.returned_qty + qty,
                    version=assignment_item_custody.c.version + 1,
                    updated_at=at,
                )
            )
            _append_ledger(
                s,
                sc,
                request_id=req_id,
                stock_id=c.stock_id,
                lot_id=ret_lot_id,
                kind="return",
                v2_kind="receive",
                qty=qty,
                delta_on_hand=qty,
                delta_reserved=0,
                delta_in_transit=-qty,
                delta_delivered=0,
                on_hand_after=upd.on_hand,
                reserved_after=upd.reserved,
                stock_version=upd.version,
                actor_id=actor.user,
                actor_origin=origin,
                reason=item.reason or "assignment_returned",
                reference_kind="assignment",
                reference_id=aid,
                at=at,
            )

        updated_cust = s.execute(
            select(assignment_item_custody).filter_by(disaster_id=sc, assignment_id=aid)
        ).all()
        if all(c.reserved_qty == 0 and c.in_transit_qty == 0 for c in updated_cust):
            any_deliv = any(c.delivered_qty > 0 for c in updated_cust)
            new_life = "returned"
            v2_st = "completed" if any_deliv else "cancelled"
        else:
            new_life = st_row.lifecycle_status
            v2_st = "dispatched"
        _update_assignment_lifecycle(s, sc, aid, task.version, v2_st, new_life, at)
        trace(s, sc, "assignment.returned", aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("volunteer", "coordinator"),
        aid,
        "assignment.returned",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
    )


def _release_custody_reserves(
    s, sc: str, aid: str, cust_rows, actor_id: str, reason: str, req_id: str, at: str
) -> None:
    for c in cust_rows:
        if c.reserved_qty <= 0:
            continue
        q = c.reserved_qty
        holds = s.execute(
            select(assignment_lot_holds)
            .filter_by(disaster_id=sc, item_id=c.item_id)
            .where(assignment_lot_holds.c.reserved_qty > 0)
            .order_by(assignment_lot_holds.c.hold_id)
        ).all()
        for h in holds:
            s.execute(
                update(stock_lots)
                .filter_by(disaster_id=sc, lot_id=h.lot_id)
                .values(
                    reserved=stock_lots.c.reserved - h.reserved_qty,
                    version=stock_lots.c.version + 1,
                    updated_at=at,
                )
            )
            s.execute(
                update(assignment_lot_holds)
                .filter_by(disaster_id=sc, hold_id=h.hold_id)
                .values(reserved_qty=0, version=assignment_lot_holds.c.version + 1, updated_at=at)
            )
        upd = s.execute(
            update(inventory)
            .where(
                inventory.c.disaster_id == sc,
                inventory.c.stock_id == c.stock_id,
                inventory.c.reserved >= q,
            )
            .values(
                reserved=inventory.c.reserved - q,
                version=inventory.c.version + 1,
                updated_at=at,
            )
            .returning(inventory.c.on_hand, inventory.c.reserved, inventory.c.version)
        ).first()
        if not upd:
            raise Problem(409, "conflict")
        s.execute(
            update(assignment_item_custody)
            .filter_by(disaster_id=sc, item_id=c.item_id)
            .values(reserved_qty=0, version=assignment_item_custody.c.version + 1, updated_at=at)
        )
        _append_ledger(
            s,
            sc,
            request_id=req_id,
            stock_id=c.stock_id,
            lot_id=holds[0].lot_id if len(holds) == 1 else None,
            kind="release",
            v2_kind="release",
            qty=q,
            delta_on_hand=0,
            delta_reserved=-q,
            delta_in_transit=0,
            delta_delivered=0,
            on_hand_after=upd.on_hand,
            reserved_after=upd.reserved,
            stock_version=upd.version,
            actor_id=actor_id,
            actor_origin="coordinator",
            reason=reason,
            reference_kind="assignment",
            reference_id=aid,
            at=at,
        )


def cancel_assignment(
    engine,
    scope: str,
    assignment_id: UUID,
    identity,
    item: CancelAssignmentRequest,
    correlation: UUID,
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status in ("fully_delivered", "cancelled", "returned", "failed"):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        _release_custody_reserves(s, sc, aid, cust_rows, actor.user, item.reason, req_id, at)
        rem_transit = sum(c.in_transit_qty for c in cust_rows)
        any_picked = any(c.picked_up_qty > 0 for c in cust_rows)
        if rem_transit > 0:
            # Post-pickup cancellation never auto-returns stock: move to reconciliation_required.
            _update_assignment_lifecycle(
                s,
                sc,
                aid,
                task.version,
                "dispatched",
                "reconciliation_required",
                at,
                reason=f"cancelled_after_pickup: {item.reason}",
            )
            trace(s, sc, "assignment.reconciliation_required", aid, correlation, actor.user)
        elif not any_picked:
            _update_assignment_lifecycle(
                s, sc, aid, task.version, "cancelled", "cancelled", at, reason=item.reason
            )
            trace(s, sc, "assignment.cancelled", aid, correlation, actor.user)
        else:
            any_deliv = any(c.delivered_qty > 0 for c in cust_rows)
            life = "partially_delivered" if any_deliv else "returned"
            v2_st = "completed" if any_deliv else "cancelled"
            _update_assignment_lifecycle(
                s, sc, aid, task.version, v2_st, life, at, reason=item.reason
            )
            trace(s, sc, "assignment." + life, aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        aid,
        "assignment.cancelled",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
        inventory_write=True,
    )


def hold_assignment(
    engine,
    scope: str,
    assignment_id: UUID,
    identity,
    item: CancelAssignmentRequest,
    correlation: UUID,
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, _req_id):
        task, st_row, _ = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status not in (
            "reserved",
            "picked_up",
            "in_transit",
            "partially_delivered",
        ):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        v2_st = "planned" if st_row.lifecycle_status == "reserved" else "dispatched"
        _update_assignment_lifecycle(
            s, sc, aid, task.version, v2_st, "held", at, reason=item.reason
        )
        trace(s, sc, "assignment.held", aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        aid,
        "assignment.held",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
        inventory_write=True,
    )


def fail_assignment(
    engine,
    scope: str,
    assignment_id: UUID,
    identity,
    item: CancelAssignmentRequest,
    correlation: UUID,
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status in ("fully_delivered", "cancelled", "returned", "failed"):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        _release_custody_reserves(s, sc, aid, cust_rows, actor.user, item.reason, req_id, at)
        if sum(c.in_transit_qty for c in cust_rows) > 0:
            _update_assignment_lifecycle(
                s,
                sc,
                aid,
                task.version,
                "dispatched",
                "reconciliation_required",
                at,
                reason=f"failed_in_transit: {item.reason}",
            )
            trace(s, sc, "assignment.reconciliation_required", aid, correlation, actor.user)
        else:
            _update_assignment_lifecycle(
                s, sc, aid, task.version, "cancelled", "failed", at, reason=item.reason
            )
            trace(s, sc, "assignment.failed", aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        aid,
        "assignment.failed",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
        inventory_write=True,
    )


def reconcile_assignment(
    engine,
    scope: str,
    assignment_id: UUID,
    identity,
    item: ReconcileAssignmentRequest,
    correlation: UUID,
) -> AssignmentDetailView:
    aid = str(assignment_id)

    def apply(s, sc, actor, req_id):
        task, st_row, cust_rows = _load_task_and_custody(s, sc, aid, actor, item.expected_version)
        if st_row.lifecycle_status not in (
            "reconciliation_required",
            "held",
            "partially_delivered",
        ):
            raise Problem(409, "invalid_transition")
        at = stamp(now())
        for line in item.items:
            matches = [
                c
                for c in cust_rows
                if (not line.stock_id or c.stock_id == str(line.stock_id))
                and (not line.resource_id or c.resource_id == str(line.resource_id))
            ]
            if len(matches) != 1:
                raise Problem(
                    404 if not matches else 409, "not_found" if not matches else "conflict"
                )
            c = matches[0]
            loss = to_base_units(line.lost_quantity, line.unit, c.unit, allow_negative=False)
            if loss > c.in_transit_qty:
                raise Problem(409, "conflict")
            holds = s.execute(
                select(assignment_lot_holds)
                .filter_by(disaster_id=sc, item_id=c.item_id)
                .where(assignment_lot_holds.c.in_transit_qty > 0)
                .order_by(assignment_lot_holds.c.hold_id)
            ).all()
            rem = loss
            for h in holds:
                if rem <= 0:
                    break
                tk = min(rem, h.in_transit_qty)
                s.execute(
                    update(assignment_lot_holds)
                    .filter_by(disaster_id=sc, hold_id=h.hold_id)
                    .values(
                        in_transit_qty=assignment_lot_holds.c.in_transit_qty - tk,
                        reconciled_loss_qty=assignment_lot_holds.c.reconciled_loss_qty + tk,
                        version=assignment_lot_holds.c.version + 1,
                        updated_at=at,
                    )
                )
                rem -= tk
            s.execute(
                update(assignment_item_custody)
                .filter_by(disaster_id=sc, item_id=c.item_id)
                .values(
                    in_transit_qty=assignment_item_custody.c.in_transit_qty - loss,
                    reconciled_loss_qty=assignment_item_custody.c.reconciled_loss_qty + loss,
                    version=assignment_item_custody.c.version + 1,
                    updated_at=at,
                )
            )
            inv_row = s.execute(
                select(inventory).filter_by(disaster_id=sc, stock_id=c.stock_id)
            ).first()
            _append_ledger(
                s,
                sc,
                request_id=req_id,
                stock_id=c.stock_id,
                lot_id=holds[0].lot_id if len(holds) == 1 else None,
                kind="reconcile_loss",
                v2_kind=None,
                qty=loss,
                delta_on_hand=0,
                delta_reserved=0,
                delta_in_transit=-loss,
                delta_delivered=0,
                on_hand_after=inv_row.on_hand,
                reserved_after=inv_row.reserved,
                stock_version=inv_row.version,
                actor_id=actor.user,
                actor_origin="coordinator",
                reason=item.reason,
                reference_kind="reconciliation",
                reference_id=aid,
                at=at,
            )

        updated_cust = s.execute(
            select(assignment_item_custody).filter_by(disaster_id=sc, assignment_id=aid)
        ).all()
        rem_transit = sum(c.in_transit_qty for c in updated_cust)
        rem_res = sum(c.reserved_qty for c in updated_cust)
        if rem_transit == 0 and rem_res == 0:
            any_deliv = any(c.delivered_qty > 0 for c in updated_cust)
            any_ret = any(c.returned_qty > 0 for c in updated_cust)
            life = "partially_delivered" if any_deliv else ("returned" if any_ret else "failed")
            v2_st = "completed" if any_deliv else "cancelled"
        else:
            life = st_row.lifecycle_status
            v2_st = "dispatched" if any(c.picked_up_qty > 0 for c in updated_cust) else "planned"
        _update_assignment_lifecycle(s, sc, aid, task.version, v2_st, life, at, reason=item.reason)
        trace(s, sc, "assignment.reconciled", aid, correlation, actor.user)
        return _assignment_detail_tx(s, sc, aid)

    return _run_idempotent(
        engine,
        scope,
        identity,
        ("coordinator",),
        aid,
        "assignment.reconciled",
        item.request_id,
        item.model_dump(mode="json"),
        AssignmentDetailView,
        apply,
        inventory_write=True,
    )
