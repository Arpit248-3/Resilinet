"""Pure single-depot recommendations. A proposed unit is never a verified delivery."""

from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from ._validation import count, identifier, ratio
from .interfaces import Allocation, Demand, Stock

Method = Literal["fcfs", "priority"]
CRITICAL = .80


@dataclass(frozen=True)
class RequestInfo:
    village_id: UUID
    sku: str
    waiting_minutes: int
    emergency_review: bool = False


@dataclass(frozen=True)
class Constraints:
    """One shared outbound load budget. None means no constraint was provided."""

    requests: tuple[RequestInfo, ...] = ()
    reachable: frozenset[UUID] | None = None
    capacity: int | None = None
    unit_loads: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Outcome:
    demand: Demand
    critical: bool
    reachable: bool | None
    proposed: int
    unmet: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    method: Method
    recommendations: tuple[Allocation, ...]
    outcomes: tuple[Outcome, ...]
    remaining_stock: tuple[Stock, ...]
    load_used: int
    capacity_left: int | None

    @property
    def unreachable(self) -> tuple[Outcome, ...]:
        return tuple(o for o in self.outcomes if o.reachable is False and o.unmet)

    @property
    def escalations(self) -> tuple[Outcome, ...]:
        return tuple(o for o in self.outcomes if o.critical and o.unmet)


def _units(name: str, n: int, *, positive: bool = False) -> None:
    if n is None:
        raise ValueError(f"Missing {name}")
    count(name, n, positive=positive)


def _sku(sku: str) -> None:
    if not isinstance(sku, str) or not sku.strip():
        raise ValueError("Expected a non-empty SKU")


def available_stock(sku: str, on_hand: int, reserved: int) -> Stock:
    """Convert the inventory row once. Delivered units are already out of on_hand."""
    _sku(sku)
    _units("on_hand", on_hand)
    _units("reserved", reserved)
    if reserved > on_hand:
        raise ValueError("Reserved stock exceeds on-hand stock")
    return Stock(sku, on_hand - reserved)


def outstanding_demand(total: Demand, *, reserved: int, fulfilled: int) -> Demand:
    """Subtract only holds and verified deliveries for this village and SKU."""
    _units("requested", total.quantity)
    _units("reserved", reserved)
    _units("fulfilled", fulfilled)
    return replace(total, quantity=max(0, total.quantity - reserved - fulfilled))


def _validate(demands: tuple[Demand, ...], stock: tuple[Stock, ...], limits: Constraints):
    balances = {}
    for row in stock:
        _sku(row.sku)
        _units("available stock", row.available)
        if row.sku in balances:
            raise ValueError("Duplicate stock SKU")
        balances[row.sku] = row.available
    keys = set()
    for d in demands:
        identifier(d.village_id)
        _sku(d.sku)
        _units("demand", d.quantity)
        if ratio("priority", d.priority.score) is None:
            raise ValueError("Missing priority")
        key = (d.village_id, d.sku)
        if key in keys:
            raise ValueError("Aggregate demand per village and SKU before planning")
        keys.add(key)
    if limits.capacity is not None:
        _units("capacity", limits.capacity)
    loads = {}
    for sku, load in limits.unit_loads:
        _sku(sku)
        _units("unit load", load, positive=True)
        if sku in loads:
            raise ValueError("Duplicate unit load")
        loads[sku] = load
    if loads and any(d.sku not in loads for d in demands):
        raise ValueError("Supply a load for every requested SKU")
    if limits.reachable is not None:
        for village in limits.reachable:
            identifier(village)
    info = {}
    for row in limits.requests:
        key = (row.village_id, row.sku)
        _units("waiting_minutes", row.waiting_minutes)
        if type(row.emergency_review) is not bool or key in info or key not in keys:
            raise ValueError("Invalid or duplicate request metadata")
        info[key] = row
    if info and keys != info.keys():
        raise ValueError("Supply metadata for every request or use input order")
    return balances, loads, info


def plan_allocations(
    demands: tuple[Demand, ...], stock: tuple[Stock, ...], *,
    method: Method = "priority", constraints: Constraints = Constraints(),
) -> Plan:
    """Compare arrival order with a greedy critical-coverage pass and priority fill."""
    if method not in ("fcfs", "priority"):
        raise ValueError("Expected fcfs or priority")
    balances, loads, info = _validate(demands, stock, constraints)
    metadata = [info.get((d.village_id, d.sku)) for d in demands]
    critical = [d.priority.score >= CRITICAL or bool(row and row.emergency_review)
                for d, row in zip(demands, metadata, strict=True)]
    waits = [row.waiting_minutes if row else 0 for row in metadata]
    access = [None if constraints.reachable is None else d.village_id in constraints.reachable
              for d in demands]
    order = sorted(range(len(demands)), key=lambda i: -waits[i])
    if method == "priority":
        # Stable ordering preserves longest wait, then original arrival order, on ties.
        order.sort(key=lambda i: (not critical[i], -demands[i].priority.score))

    proposed = [0] * len(demands)
    used = 0

    def take(i: int, limit: int) -> None:
        nonlocal used
        d = demands[i]
        if access[i] is False:
            return
        load = loads.get(d.sku, 1)
        units = min(limit, d.quantity - proposed[i], balances.get(d.sku, 0))
        if constraints.capacity is not None:
            units = min(units, (constraints.capacity - used) // load)
        if units:
            balances[d.sku] -= units
            proposed[i] += units
            used += load * units

    if method == "priority":
        for i in order:
            if critical[i]:
                take(i, 1)
    coverage = proposed.copy()
    for i in order:
        take(i, demands[i].quantity)

    suggestions, outcomes = [], []
    for rank, i in enumerate(order, 1):
        d, qty = demands[i], proposed[i]
        gap = d.quantity - qty
        timing = f"wait {waits[i]} min" if metadata[i] else f"arrival position {i + 1}"
        reasons = [f"{method} rank {rank}, {timing}, priority {d.priority.score:.3f}.",
                   f"Proposed {qty} of {d.quantity} outstanding {d.sku}. {gap} unmet."]
        if critical[i]:
            reasons.append("Critical request. Human review required.")
        if coverage[i]:
            reasons.append("Includes one unit from the initial critical coverage pass.")
        if access[i] is False:
            reasons.append("No eligible route in this snapshot.")
        elif access[i] is None:
            reasons.append("Access unverified. Check a route before approval.")
        if constraints.capacity is None:
            reasons.append("No load budget supplied. Verify vehicle capacity before approval.")
        if gap and access[i] is not False:
            if not balances.get(d.sku, 0):
                reasons.append("No unreserved units of this SKU remain.")
            if constraints.capacity is not None and constraints.capacity - used < loads.get(d.sku, 1):
                reasons.append("Remaining vehicle capacity cannot fit another unit.")
        if gap and critical[i]:
            reasons.append("Escalate unmet critical demand to the coordinator.")
        outcomes.append(Outcome(d, critical[i], access[i], qty, gap, tuple(reasons)))
        if qty:
            suggestions.append(Allocation(d.village_id, d.sku, qty, tuple(reasons)))
    remaining = tuple(Stock(sku, balance) for sku, balance in balances.items())
    left = None if constraints.capacity is None else constraints.capacity - used
    return Plan(method, tuple(suggestions), tuple(outcomes), remaining, used, left)


def recommend_allocations(
    demands: tuple[Demand, ...], stock: tuple[Stock, ...]
) -> tuple[Allocation, ...]:
    """Frozen port without supplemental constraints. Supply demands in arrival order."""
    return plan_allocations(demands, stock).recommendations
