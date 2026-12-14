from random import Random
from uuid import UUID

import pytest

from decision_engine.allocation import (
    Constraints,
    RequestInfo,
    available_stock,
    outstanding_demand,
    plan_allocations,
    recommend_allocations,
)
from decision_engine.interfaces import Allocation, Demand, Priority, Stock

A, B, C = (UUID(int=i) for i in range(1, 4))


def need(village=A, units=5, score=.9, sku="water"):
    return Demand(village, sku, units, Priority(score, ("Synthetic priority",)))


def quantities(plan):
    return {o.demand.village_id: o.proposed for o in plan.outcomes}


def test_fcfs_vs_priority_scarcity_with_waiting():
    demands = (need(A, score=.9), need(B, score=.4))
    stock = (Stock("water", 6),)
    limits = Constraints((RequestInfo(A, "water", 5), RequestInfo(B, "water", 60)))
    first = plan_allocations(demands, stock, method="fcfs", constraints=limits)
    priority = plan_allocations(demands, stock, constraints=limits)
    assert quantities(first) == {B: 5, A: 1}
    assert first.escalations[0].unmet == 4 and first.escalations[0].critical
    assert quantities(priority) == {A: 5, B: 1}
    assert not priority.escalations and stock[0].available == 6
    assert first.load_used == priority.load_used == 6


def test_critical_coverage_and_emergency_override():
    demands = (need(), need(B, score=.85), need(C, score=.1))
    meta = tuple(RequestInfo(v, "water", 0, v == C) for v in (A, B, C))
    plan = plan_allocations(demands, (Stock("water", 4),), constraints=Constraints(requests=meta))
    assert quantities(plan) == {A: 2, B: 1, C: 1}
    assert len(plan.escalations) == 3


def test_priority_ties_favor_longest_wait_then_stable_input():
    demands = (need(B, score=.6), need(A, score=.6), need(C, score=.6))
    meta = tuple(RequestInfo(v, "water", t) for v, t in [(A, 5), (B, 5), (C, 10)])
    plan = plan_allocations(demands, (Stock("water", 7),), constraints=Constraints(requests=meta))
    assert quantities(plan) == {C: 5, B: 2, A: 0}
    assert [o.demand.village_id for o in plan.outcomes] == [C, B, A]


@pytest.mark.parametrize("method", ["priority", "fcfs"])
def test_ineligible_routes_and_shared_load(method):
    demands = (need(), need(B, score=.8), need(C, score=.4, sku="food"))
    limits = Constraints(reachable=frozenset({B, C}), capacity=7, unit_loads=(("water", 3), ("food", 1)))
    plan = plan_allocations(demands, (Stock("water", 10), Stock("food", 5)),
                            method=method, constraints=limits)
    assert quantities(plan) == {A: 0, B: 2, C: 1}
    assert plan.unreachable[0].demand.village_id == A
    assert {o.demand.village_id for o in plan.escalations} == {A, B}
    assert (plan.load_used, plan.capacity_left) == (7, 0)
    assert plan.remaining_stock == (Stock("water", 8), Stock("food", 4))
    assert all(type(s) is Allocation and s.quantity > 0 and s.reasons for s in plan.recommendations)


def test_reserved_units_and_fulfillment_accounted_for_once():
    row = outstanding_demand(need(units=12), reserved=5, fulfilled=3)
    stock = available_stock("water", 8, 5)
    assert row.quantity == 4 and stock.available == 3
    assert recommend_allocations((row,), (stock,))[0].quantity == 3
    assert outstanding_demand(need(units=2), reserved=1, fulfilled=3).quantity == 0


def test_missing_sku_and_zero_capacity():
    assert not recommend_allocations((need(),), (Stock("food", 100),))
    plan = plan_allocations((need(),), (Stock("water", 9),), constraints=Constraints(capacity=0))
    assert not plan.recommendations and plan.escalations[0].unmet == 5
    assert plan.capacity_left == 0
    assert not plan_allocations((), ()).recommendations


@pytest.mark.parametrize("run", [
    lambda: available_stock("water", 4, 5),
    lambda: available_stock("water", -1, 0),
    lambda: outstanding_demand(need(), reserved=-1, fulfilled=0),
    lambda: plan_allocations((need(units=-1),), ()),
    lambda: plan_allocations((need(units=False),), ()),
    lambda: plan_allocations((need(score=float("nan")),), ()),
    lambda: plan_allocations((need(), need()), ()),
    lambda: plan_allocations((), (Stock("water", -1),)),
    lambda: plan_allocations((), (Stock("food", 1),) * 2),
    lambda: plan_allocations((), (), constraints=Constraints(capacity=-1)),
    lambda: plan_allocations((need(),), (), constraints=Constraints(unit_loads=(("water", 0),))),
    lambda: plan_allocations((need(),), (), constraints=Constraints(unit_loads=(("food", 1),))),
    lambda: plan_allocations((need(),), (), constraints=Constraints((RequestInfo(A, "water", -1),))),
])
def test_invalid_inputs_rejected(run):
    with pytest.raises(ValueError):
        run()


def test_conservation_across_seeded_random_inputs():
    rng = Random(345)
    for _ in range(150):
        stock = tuple(Stock(sku, rng.randrange(60)) for sku in ("water", "food"))
        demands = tuple(need(v, rng.randrange(30), rng.random(), s.sku) for v in (A, B, C) for s in stock)
        limits = Constraints(capacity=rng.randrange(100), unit_loads=(("water", 3), ("food", 2)),
                             reachable=frozenset(v for v in (A, B, C) if rng.random() < .75))
        for method in ("priority", "fcfs"):
            plan = plan_allocations(demands, stock, method=method, constraints=limits)
            assert plan == plan_allocations(demands, stock, method=method, constraints=limits)
            assert plan.load_used + plan.capacity_left == limits.capacity and plan.capacity_left >= 0
            assert all(0 <= o.proposed <= o.demand.quantity and o.unmet + o.proposed == o.demand.quantity
                       for o in plan.outcomes)
            assert all(a.village_id in limits.reachable for a in plan.recommendations)
            for start, end in zip(stock, plan.remaining_stock, strict=True):
                allocated = sum(a.quantity for a in plan.recommendations if a.sku == start.sku)
                assert start.available == allocated + end.available and end.available >= 0
