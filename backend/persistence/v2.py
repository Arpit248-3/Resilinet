"""Frozen 0002. Operational data model only. No approvals or signing here."""

from sqlalchemy import CheckConstraint, Column, Index, Text, UniqueConstraint

from .v1 import metadata, number, ref, scoped, state, text_col, version

zones = scoped("zones", "zone_id", text_col("name"), text_col("geometry_json"), version())
warehouses = scoped(
    "warehouses",
    "warehouse_id",
    text_col("zone_id"),
    ref("zones", "zone_id"),
    text_col("name"),
    version(),
)
resources = scoped(
    "resources",
    "resource_id",
    text_col("name"),
    state("piece", "mL", "g", name="unit"),
    version(),
    UniqueConstraint("disaster_id", "name", "unit"),
)

inventory = scoped(
    "inventory",
    "stock_id",
    text_col("warehouse_id"),
    ref("warehouses", "warehouse_id"),
    text_col("resource_id"),
    ref("resources", "resource_id"),
    number("on_hand"),
    number("reserved"),
    CheckConstraint("reserved<=on_hand"),
    version(),
    text_col("updated_at"),
    UniqueConstraint("disaster_id", "warehouse_id", "resource_id"),
)
movements = scoped(
    "inventory_movements",
    "movement_id",
    text_col("stock_id"),
    ref("inventory", "stock_id"),
    state("receive", "reserve", "release", "issue", name="kind"),
    number("quantity", 1),
    number("stock_version", 1),
    text_col("recorded_at"),
    UniqueConstraint("disaster_id", "stock_id", "stock_version"),
)

plans = scoped(
    "allocation_plans",
    "plan_id",
    text_col("proposal_json"),
    state("proposed", "approved", "rejected", "executed", "cancelled"),
    text_col("expires_at"),
    version(),
    text_col("updated_at"),
)
assignments = scoped(
    "assignments",
    "assignment_id",
    text_col("plan_id"),
    ref("allocation_plans", "plan_id"),
    text_col("incident_id"),
    ref("incidents", "incident_id"),
    text_col("user_id"),
    ref("memberships", "user_id"),
    state("planned", "dispatched", "completed", "cancelled"),
    version(),
    text_col("updated_at"),
    Index("ix_assignments_owner", "disaster_id", "user_id", "status"),
)
items = scoped(
    "assignment_items",
    "item_id",
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    text_col("stock_id"),
    ref("inventory", "stock_id"),
    number("quantity", 1),
    version(),
    UniqueConstraint("disaster_id", "assignment_id", "stock_id"),
)

hazards = scoped(
    "hazards",
    "hazard_id",
    text_col("zone_id"),
    ref("zones", "zone_id"),
    state("unknown", "blocked", "restricted", "clear"),
    version(),
    text_col("updated_at"),
    Index("ix_hazards_zone", "disaster_id", "zone_id", "status"),
)
observations = scoped(
    "hazard_observations",
    "event_id",
    text_col("hazard_id"),
    ref("hazards", "hazard_id"),
    text_col("original_json"),
    text_col("captured_at"),
    text_col("received_at"),
)
routes = scoped(
    "routes",
    "route_id",
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    version(),
    number("graph_version", 1),
    number("hazard_version", 1),
    state("unknown", "blocked", "feasible", "stale"),
    text_col("result_json"),
    text_col("created_at"),
    UniqueConstraint("disaster_id", "assignment_id", "version"),
)

delivery_events = scoped(
    "delivery_observations",
    "event_id",
    text_col("assignment_id"),
    ref("assignments", "assignment_id"),
    text_col("user_id"),
    ref("memberships", "user_id"),
    text_col("original_json"),
    text_col("captured_at"),
    text_col("received_at"),
)
deliveries = scoped(
    "deliveries",
    "delivery_id",
    text_col("event_id"),
    ref("delivery_observations", "event_id"),
    text_col("validated_at"),
    text_col("validated_items_json"),
    text_col("user_id"),
    ref("memberships", "user_id"),
    UniqueConstraint("disaster_id", "event_id"),
)
keys = scoped(
    "trusted_keys",
    "key_id",
    Column("algorithm", Text, CheckConstraint("algorithm='Ed25519'"), nullable=False),
    text_col("public_key_b64"),
    state("active", "retired", "revoked"),
    version(),
)
receipts = scoped(
    "receipts",
    "receipt_id",
    text_col("delivery_id"),
    ref("deliveries", "delivery_id"),
    text_col("key_id"),
    ref("trusted_keys", "key_id"),
    text_col("payload_b64"),
    text_col("signature_b64"),
    text_col("issued_at"),
    UniqueConstraint("disaster_id", "delivery_id"),
)

TABLES = tuple(
    t
    for t in metadata.sorted_tables
    if t
    in (
        zones,
        warehouses,
        resources,
        inventory,
        movements,
        plans,
        assignments,
        items,
        hazards,
        observations,
        routes,
        delivery_events,
        deliveries,
        keys,
        receipts,
    )
)
IMMUTABLE = (movements, observations, routes, delivery_events, deliveries, receipts)
