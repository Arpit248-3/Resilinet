# Arpit · Frontend, intelligence and decision engine

**Start with a synthetic report that survives a disconnect.** Use the
[client fixtures](ARCHITECTURE.md#client-fixtures) while Himanshu builds server
sync. For the December 15 presentation, distinguish a fixture simulation from a
live API call. Only `GET /api/v1/health` runs today.

## Windows startup

Use PowerShell at the repository root with Python 3.11.x on PATH. Check with
`python --version`. Skip environment creation and installation if the locked
environment is already installed.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 -m openapi_spec_validator contracts/openapi.yaml
.\.venv\Scripts\python.exe -m datasets.seed
.\.venv\Scripts\python.exe -m pytest -q -W error
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Check `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health` from a second
PowerShell window and expect `ok`. Stop Uvicorn with Ctrl+C. All contract,
interface and fixture checks run without the server. For focused checks run
`.\.venv\Scripts\python.exe -m pytest -q -W error backend/tests/test_contract.py backend/tests/test_interfaces.py`.

## Owned files and shared contracts

| Arpit owns | Current files and proposed locations |
| --- | --- |
| Field and coordinator UI, offline queue, simulation | All of `frontend/` is planned. Suggested locations are `frontend/src/api/`, `frontend/src/outbox/` and `frontend/src/simulation/` |
| NLP, AI, evidence and explanations | `intelligence/__init__.py`, `intelligence/interfaces.py`. Proposed implementations in `intelligence/sos.py` and `intelligence/evidence.py` |
| Priority, silent zones, allocation and routing | `decision_engine/__init__.py`, `decision_engine/interfaces.py`. Proposed modules in `decision_engine/priority.py`, `decision_engine/silent_zones.py`, `decision_engine/allocation.py` and `decision_engine/routing.py` |
| Frontend, end-to-end and algorithm tests | Planned `frontend/tests/`, `frontend/e2e/`, `intelligence/tests/` and `decision_engine/tests/` |
| Handoff | `docs/ARPIT_HANDOFF.md` |

**Both Arpit and Himanshu must agree before any shared contract change.**
This includes both Python interface files, [OpenAPI](../contracts/openapi.yaml),
[events.py](../contracts/events.py), [examples](../contracts/examples/sync-mixed.json),
both SQL files, [storage rules](DATA_MODEL.md) and [fixture formats](../datasets/README.md).
Arpit maintains the [device outbox reference](../contracts/outbox.sql).
[Himanshu](HIMANSHU_HANDOFF.md) maintains the [server schema](../contracts/schema.sql)
and owns all of `backend/`, including the doubles and tests used by the commands above.

## Implementation order and acceptance

1. **Build a mock client.** Use operation IDs from the design YAML and the
   [snapshot projection](ARCHITECTURE.md#client-fixtures) for `flood-v1`. Resolve
   all eight roads against five villages, one depot and one shelter. Keep fixture
   labels and context out of the response. A citizen sees only their own reports.
2. **Persist and replay.** Partition by token `actor_id` and `incident_id` outside
   the event. Persist before showing `queued`. Recover `sending` on restart and
   retry unchanged IDs and bodies. Use only the `request` and `response` halves
   of [sync-mixed.json](../contracts/examples/sync-mixed.json) on the wire.
   Acknowledge 101 and 104, flag 102 and 105 as `needs_review`. Reordered acks
   work. Missing, foreign or repeated IDs leave the batch pending.
3. **Explain SOS and evidence.** Preserve unknown counts as `None`. Provide
   reasons for needs, urgency and confidence. The four Willow Bend observations
   have three source keys and one dissenting signal. Document how age, repeated
   sources and disagreement affect results. Stub scores are illustrative.
4. **Calculate priority and detect silent zones.** Keep priority separate from
   confidence. Include zero-report villages. Test for Reed Crossing and Silt Hollow
   without passing `potential_silent_zone_ids` into the algorithm. Missing analysis
   leaves the corresponding advisory arrays empty.
5. **Allocate and route.** Bound positive suggestions by outstanding village demand
   and available stock per SKU. The seed has 18 water packs and 10 food boxes.
   Leave balances unchanged. Check the 2,500 m detour via roads 202 and 203.
   Blocking 202 makes Willow Bend unreachable from North Depot.
6. **Exercise the simulation and end-to-end flow.** Reset from the original
   fixtures. Show pending, confirmed and review states and explain suggestions.
   Keep dispatch under human control. Switch each mock after its handler passes
   tests. Drop the first sync response, reconnect and retry. Expect `replayed`
   for 104 and one report with that ID. Record which steps used live HTTP in
   `evidence/`.

## Python integration contracts

Use the exact signatures in [intelligence/interfaces.py](../intelligence/interfaces.py)
and [decision_engine/interfaces.py](../decision_engine/interfaces.py). Keep imports
standard-library only and preserve frozen input/output types. The caller supplies
aware UTC timestamps and UUIDs, validates ratios in [0, 1] and serializes tuples
as JSON arrays. Use [test doubles](../backend/tests/doubles.py) only for tests.

| Method signature | Expected integration result |
| --- | --- |
| `analyze_sos(report: SosInput) -> SosAnalysis` | Text and locale yield needs, urgency, optional headcount and reasons |
| `assess_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> EvidenceAssessment` | One claim per call. Reasons accompany confidence |
| `calculate_priority(assessment: PriorityInput) -> Priority` | Need priority and reasons, independent of confidence |
| `detect_silent_zones(villages: tuple[VillageSnapshot, ...], *, as_of: datetime) -> tuple[SilentZone, ...]` | Advisory village IDs and reasons |
| `recommend_allocations(demands: tuple[Demand, ...], stock: tuple[Stock, ...]) -> tuple[Allocation, ...]` | Suggestions for one depot |
| `calculate_route(request: RouteRequest) -> Route` | Ordered unblocked edge IDs with total metres, or `unreachable` with `()` and `None` |

## Known blockers

The frontend has no manifest, development server or test runner yet. The
PowerShell commands above cover Python, contracts and health only. The two
Python packages contain protocols and dataclasses. There are no trained models,
scoring rules or production algorithms. Live login, sync and end-to-end testing
depend on Himanshu’s handlers. Local fixture and algorithm work can start now.
