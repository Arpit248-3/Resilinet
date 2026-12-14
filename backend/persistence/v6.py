"""Frozen schema 0006. Inventory lots, ledger movements, allocation execution, and custody state."""

from sqlalchemy import CheckConstraint, Column, Index, Integer, UniqueConstraint

from .v1 import number, ref, scoped, state, text_col

resource_policies = scoped(
    "resource_policies",
    "resource_id",
    ref("resources", "resource_id"),
    state("general", "water", "food", "shelter", "medical", name="category"),
    Column(
        "restricted_medical",
        Integer,
        CheckConstraint("restricted_medical IN (0,1)"),
        nullable=False,
    ),
    CheckConstraint("restricted_medical=0 OR category='medical'"),
    number("version", 1, "1"),
    text_col("updated_at"),
)

stock_lots = scoped(
    "stock_lots",
    "lot_id",
    text_col("stock_id"),
    ref("inventory", "stock_id"),
    text_col("lot_code"),
    text_col("expires_at", optional=True),
    state("suitable", "quarantined", "damaged", "expired", name="suitability"),
    number("on_hand", 0),
    number("reserved", 0),
    CheckConstraint("reserved<=on_hand"),
    number("version", 1, "1"),
    text_col("updated_at"),
    UniqueConstraint("disaster_id", "stock_id", "lot_code"),
    Index("ix_stock_lots_lookup", "disaster_id", "stock_id", "suitability", "expires_at"),
)

allocation_plan_contexts = scoped(
    "allocation_plan_contexts",
    "plan_id",
    ref("allocation_plans", "plan_id"),
    text_col("warehouse_id", optional=True),
    ref("warehouses", "warehouse_id"),
    text_col("inventory_versions_json"),
    text_col("incident_versions_json"),
    text_col("zone_versions_json"),
    text_col("escalations_json"),
    text_col("snapshot_json"),
    text_col("created_at"),
)

allocation_executions = scoped(
    "allocation_executions",
    "execution_id",
    text_col("plan_id", optional=True),
    ref("allocation_plans", "plan_id"),
    text_col("request_id"),
    text_col("actor_id"),
    ref("memberships", "actor_id", "user_id"),
    state("all_or_nothing", "partial", name="policy"),
    state("committed", "partial_committed", name="status"),
    text_col("snapshot_fingerprint"),
    CheckConstraint("length(snapshot_fingerprint)=64"),
    text_col("relevant_versions_json"),
    text_col("accepted_json"),
    text_col("rejected_json"),
    text_col("unfulfilled_json"),
    Column(
        "contingency_overcommit",
        Integer,
        CheckConstraint("contingency_overcommit IN (0,1)"),
        nullable=False,
    ),
    text_col("override_reason", optional=True),
    text_col("medical_approval_reason", optional=True),
    text_col("executed_at"),
    UniqueConstraint("disaster_id", "request_id"),
    Index("ix_alloc_exec_plan", "disaster_id", "plan_id", "executed_at"),
)

assignment_states = scoped(
    "assignment_states",
    "assignment_id",
    ref("assignments", "assignment_id"),
    state(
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
        name="lifecycle_status",
    ),
    number("version", 1, "1"),
    text_col("reconciliation_reason", optional=True),
    text_col("updated_at"),
    Index("ix_assignment_states_status", "disaster_id", "lifecycle_status"),
)

assignment_item_custody = scoped(
    "assignment_item_custody",
    "item_id",
    ref("assignment_items", "item_id"),
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    text_col("stock_id"),
    ref("inventory", "stock_id"),
    number("authorized_qty", 1),
    number("reserved_qty", 0),
    number("picked_up_qty", 0),
    number("in_transit_qty", 0),
    number("delivered_qty", 0),
    number("returned_qty", 0),
    number("reconciled_loss_qty", 0),
    number("version", 1, "1"),
    text_col("updated_at"),
    CheckConstraint("reserved_qty + picked_up_qty <= authorized_qty"),
    CheckConstraint(
        "in_transit_qty = picked_up_qty - delivered_qty - returned_qty - reconciled_loss_qty"
    ),
    Index("ix_custody_assignment", "disaster_id", "assignment_id"),
    Index("ix_custody_stock", "disaster_id", "stock_id"),
)

assignment_lot_holds = scoped(
    "assignment_lot_holds",
    "hold_id",
    text_col("item_id"),
    ref("assignment_items", "item_id"),
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    text_col("lot_id"),
    ref("stock_lots", "lot_id"),
    number("reserved_qty", 0),
    number("picked_up_qty", 0),
    number("in_transit_qty", 0),
    number("delivered_qty", 0),
    number("returned_qty", 0),
    number("reconciled_loss_qty", 0),
    number("version", 1, "1"),
    text_col("updated_at"),
    CheckConstraint(
        "in_transit_qty = picked_up_qty - delivered_qty - returned_qty - reconciled_loss_qty"
    ),
    UniqueConstraint("disaster_id", "item_id", "lot_id"),
    Index("ix_lot_holds_lot", "disaster_id", "lot_id"),
)

stock_ledger = scoped(
    "stock_ledger",
    "entry_id",
    text_col("request_id", optional=True),
    text_col("stock_id"),
    ref("inventory", "stock_id"),
    text_col("lot_id", optional=True),
    ref("stock_lots", "lot_id"),
    state(
        "receive",
        "reserve",
        "release",
        "pickup",
        "deliver_custody",
        "return",
        "restock",
        "count_adjustment",
        "damage",
        "expire",
        "loss",
        "transfer_out",
        "transfer_in",
        "reconcile_release",
        "reconcile_loss",
        name="kind",
    ),
    number("quantity", 1),
    Column(
        "delta_on_hand", Integer, CheckConstraint("typeof(delta_on_hand)='integer'"), nullable=False
    ),
    Column(
        "delta_reserved",
        Integer,
        CheckConstraint("typeof(delta_reserved)='integer'"),
        nullable=False,
    ),
    Column(
        "delta_in_transit",
        Integer,
        CheckConstraint("typeof(delta_in_transit)='integer'"),
        nullable=False,
    ),
    Column(
        "delta_delivered",
        Integer,
        CheckConstraint("typeof(delta_delivered)='integer'"),
        nullable=False,
    ),
    number("on_hand_after", 0),
    number("reserved_after", 0),
    CheckConstraint("reserved_after <= on_hand_after"),
    number("stock_version", 1),
    text_col("actor_id", optional=True),
    ref("memberships", "actor_id", "user_id"),
    state("coordinator", "volunteer", "system", name="actor_origin"),
    text_col("reason"),
    state("plan", "assignment", "adjustment", "transfer", "reconciliation", name="reference_kind"),
    text_col("reference_id"),
    text_col("recorded_at"),
    Index("ix_stock_ledger_stock", "disaster_id", "stock_id", "recorded_at"),
    Index("ix_stock_ledger_ref", "disaster_id", "reference_kind", "reference_id"),
)

TABLES = (
    resource_policies,
    stock_lots,
    allocation_plan_contexts,
    allocation_executions,
    assignment_states,
    assignment_item_custody,
    assignment_lot_holds,
    stock_ledger,
)
IMMUTABLE = (allocation_plan_contexts, allocation_executions, stock_ledger)
