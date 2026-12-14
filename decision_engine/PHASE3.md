# Phase 3 · Resource allocation, routing and simulation

Use [Phase3Engine](phase3.py) for the four [frozen decision ports](interfaces.py).
Its inherited priority and silent-zone methods retain the [Phase 2 behavior](README.md).
The two new methods are advisory. They run locally with NetworkX 3.6.1 from the
existing dependency lock. A human approves any dispatch. The scenario geometry
and travel costs are synthetic and unsuitable for operational navigation.

## Run the comparison

From the repository root in PowerShell, use the prepared project environment.

```powershell
.\.venv\Scripts\python.exe -B -m decision_engine.experiments
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -W error decision_engine/tests
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -W error
```

The first command regenerates [phase3-results.json](phase3-results.json).
The export contains the input snapshot digest, road closures, stock, load units,
priorities, waits, reachability, per-request decisions, remaining quantities by
SKU, escalation counts, fulfillment fractions and measured runtimes.

On December 14, 2026 the 47 Phase 3 tests passed in 0.74 s. All 107 decision
tests passed in 1.04 s and the full suite passed 226 tests in 4.01 s.
Checks included the closed API response schemas, scenario validation and
reset, replay of all six exported comparisons excluding timings, and 150
seeded allocation cases per method.

## Results from the December 14 synthetic run

Each pair below shows **FCFS / priority**. Counts are proposed units against
outstanding units. The simulation treats proposed units as fulfilled only for
comparison. No reservations or deliveries occurred. The exported per-SKU rows
separate food boxes from water packs. A sum of package counts gives no measure
of people helped or equivalent humanitarian value.

| Scenario | Critical units | All units | Unmet | Median allocation time, µs |
| --- | --- | --- | --- | --- |
| Sufficient supply | 12 of 12 / 12 of 12 | 47 of 47 / 47 of 47 | 0 / 0 | 40.7 / 42.3 |
| Scarce stock | 3 of 12 / 12 of 12 | 28 of 47 / 28 of 47 | 19 / 19 | 41.5 / 43.1 |
| Critical shortage | 0 of 21 / 6 of 21 | 16 of 56 / 16 of 56 | 40 / 40 | 48.8 / 51.7 |
| Unreachable critical village | 0 of 12 / 0 of 12 | 25 of 47 / 25 of 47 | 22 / 22 | 40.2 / 41.4 |
| Food shortage only | 12 of 12 / 12 of 12 | 37 of 47 / 37 of 47 | 10 / 10 | 54.9 / 55.3 |
| Tight load budget | 0 of 12 / 6 of 12 | 11 of 47 / 6 of 47 | 36 / 41 | 41.3 / 42.2 |

All twelve method and scenario combinations conserved available stock for each SKU.
Both methods left Willow Bend's critical demand unmet when its inbound roads
were closed. In the load-limited case priority served six critical water packs,
while FCFS served ten earlier food boxes and one noncritical water pack.
The simulation illustrates a trade-off. It does not establish a universal winner.

[Experiments](experiments.py) use one immutable input snapshot per pair. Both
methods get the same demand, simulated arrivals, priorities, graph-derived
access, vehicle budget and inventory. Seed 1729 controls synthetic IDs. The
algorithms are deterministic. After one warmup per method, 101 paired trials
alternate execution order. The median uses `perf_counter_ns` around allocation
only, including validation and reasons. It excludes preparation, routing, I/O,
persistence and comparisons. Timings vary by machine and run.

For this experiment only, the missing priority inputs are supplied by the
explicit synthetic profiles in `experiments.py`. Each village has a specified
urgency, cohort, vulnerable count and initial wait. The clock ages outstanding
requests. The baseline has no reservations or verified deliveries. The Phase 2
formula computes the need score. Its emergency flag and new emergency requests
carry through separately. Each water pack consumes two arbitrary load units and
each food box one. The shared load budget is 100 except in the tight case (12).

## Allocation policy

[plan_allocations](allocation.py) takes net demand and available stock for a
single depot, one demand per village and SKU, one balance per SKU. Reject
negative quantities, duplicate keys and inconsistent metadata. A missing SKU
cannot supply any units. Stock never moves between resource types.

- **FCFS** processes the longest waiting request first. Preserve input order
  for tied waits. Without metadata, supply the tuple in arrival order.
- **Priority** considers an emergency review or a score ≥ 0.80 critical.
  Sort critical requests first, then descending score, longest wait and original
  order. Try one unit per eligible critical line before filling the remaining
  demand in the same order. Even this initial pass can run out of stock or space.
- Both use the same greedy fill. Take the minimum of outstanding quantity,
  remaining SKU stock and whole units fitting the remaining capacity. Skip
  inaccessible destinations. Return every outcome and only positive suggestions.
  Escalate any residual critical demand, including unreachable cases.

The load budget models a single outbound planning batch. It does not schedule
a fleet, sequence stops, establish return routes or guarantee minimum coverage.
If no unit loads are supplied each package consumes one slot. Explicit loads
must cover every requested SKU. Omitting capacity or reachability makes
recommendations conditional on later checks. The reasons state those omissions.
The heuristic has no global optimality guarantee. No solver dependency was added.

## Routing policy

[plan_route](routing.py) builds a new directed NetworkX graph at the supplied
UTC cutoff. A separate intermediate vertex per road retains parallel segments.
Paths are ranked by the sum of `distance_m × (1 + 2 × hazard_severity)`.
The factor 2 and six-hour stale threshold are experimental. Physical distance
remains the sum of the fixture edge lengths. Cost is a relative penalty with no
estimated arrival time or probability interpretation.

Closed roads are always excluded. A configured hazard limit excludes larger
values. A known mass limit excludes vehicles that exceed it or whose loaded
mass is unknown. Check loaded gross mass in kg separately from package capacity.
Missing mass limits when mass is provided, missing condition times and selected
roads last observed at least six hours ago produce warnings. A stale closure
remains excluded. Require current field confirmation before travel.

The detailed result includes the primary path, a second distinct simple path
when one exists, ordered node and road IDs, warnings and all exclusion reasons.
Alternatives can share edges. Geometry connects supplied node locations in
order. Missing coordinates yield no geometry. No map service is called.
Known equal endpoints give zero metres. Disconnected nodes give
`unreachable`, empty road IDs and null distance. Map `UnknownEndpoint` to 404.

In the baseline exercise North Depot reaches Willow Bend via Mill Bank on
roads 202 and 203, covering 2,500 m at cost 3,512. Reopening 201 yields a
600 m primary path and the original detour as an alternative. Blocking all
inbound roads yields an unreachable result.

## Backend adapter instructions for Himanshu

1. Read one scoped snapshot at one UTC cutoff. For each village and SKU, deduct
   active holds and verified deliveries from requested demand, flooring at zero.
   Deduct active holds from on-hand stock once. The helpers below accept gross
   values. Skip these helpers when already passing net `Demand` and `Stock`.
   Retain Phase 2 incomplete reviews outside the ranking. Preserve their
   emergency task and never manufacture a point score.
2. Construct `RouteRequest` using known node UUIDs and the projected directed
   roads. Apply [observation ordering](../docs/DATA_MODEL.md#state-and-transaction-rules)
   in the backend. Supply current condition timestamps, coordinates and any
   road limits through `RouteOptions`. Recompute access for each destination
   and vehicle after a closure, reopening or applicable limit change.
3. Pass a `frozenset` of eligible destinations and load metadata through
   `Constraints`. An empty set allows no destinations. If using request
   metadata provide one record for every village and SKU. Use the detailed
   results for unmet quantities, route warnings and human review.
4. `Phase3Engine.recommend_allocations(demands, stock)` returns
   `tuple[Allocation, ...]`. `Phase3Engine.calculate_route(request)` returns
   `Route`. For the closed HTTP shapes, add the same `as_of`, convert UUIDs
   to lowercase strings and tuples to arrays. Put allocations under
   `suggestions`. Keep local details out of the shared wire objects.
5. Recheck eligibility and stock under your own transaction after human approval.
   A partial recommendation can become a smaller whole reservation. Existing
   reservation and delivery rules are unchanged. Never persist a simulated
   fulfillment as a delivery.

This runnable example uses only the synthetic branch to stand in for the
backend's snapshot queries.

```python
from uuid import UUID
from decision_engine.allocation import (
    Constraints, RequestInfo, available_stock, outstanding_demand, plan_allocations,
)
from decision_engine.interfaces import Demand, Priority
from decision_engine.phase3 import Phase3Engine
from decision_engine.routing import plan_route
from decision_engine.simulation import FloodSimulation

sim = FloodSimulation(seed=1729)
data, _ = sim.snapshot()
village = UUID(data["villages"][0]["id"])
request, options = sim.route_inputs(village)
path = plan_route(request, options=options)
assert path.primary.route.distance_m == 2500
eligible = frozenset({village}) if path.primary.route.status == "found" else frozenset()

# Separate synthetic example with two active holds and one delivered unit.
gross = Demand(village, "water_pack", 12, Priority(.85, ("Synthetic priority",)))
demands = (outstanding_demand(gross, reserved=2, fulfilled=1),)
stock = (available_stock("water_pack", on_hand=17, reserved=2),)
limits = Constraints(requests=(RequestInfo(village, "water_pack", 10, True),),
                     reachable=eligible, capacity=12, unit_loads=(("water_pack", 2),))
engine = Phase3Engine(constraints=limits, route_options=options)
assert engine.calculate_route(request) == path.primary.route
details = plan_allocations(demands, stock, constraints=limits)
assert engine.recommend_allocations(demands, stock) == details.recommendations
assert details.recommendations[0].quantity == 6 and details.escalations[0].unmet == 3
```

## Scenario operations

[FloodSimulation](simulation.py) owns independent in-memory copies of the two
shared synthetic fixtures. Every successful operation advances the scenario
clock one minute. `snapshot()` returns detached copies. `reset()` restores the
original snapshot, observation times, request history and deterministic ID stream.

| Operation | Effect |
| --- | --- |
| `increase_severity(village_id, delta)` | Increase village exposure up to 1, independently of road measurements |
| `reduce_inventory(sku, quantity)`, `set_available(sku, quantity)` | Change available units without consuming holds |
| `new_emergency(village_id, text=..., sku=..., quantity=...)` | Append a synthetic report and add explicit demand, preserving the oldest wait |
| `set_road(road_id, blocked=True)` or `blocked=False` | Update the road and current blockage projection |
| `disconnect(village_id)` | Close all inbound segments |
| `change_connectivity(village_id, estimate)` | Update the normalized estimate for reassessment |
| `add_conflicting_reports(village_id)` | Keep both opposing reports and evidence signals. Leave demand unchanged pending review |
| `route_to(village_id)` | Rebuild the graph and return detailed routing results without advancing time |

These operations are local to the exercise. They never submit sync events,
modify the shared JSON, sign proofs or contact a real responder.
