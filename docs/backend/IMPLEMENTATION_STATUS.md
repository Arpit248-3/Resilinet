# Implementation status

## Phase 8B on `feat/backend-final`

Use the [current verification record](PHASE_8B_STATUS.md), [API guide](PHASE_8B_ENDPOINTS.md), [field index](PHASE_8B_FIELDS.md) and [Windows launcher](../WINDOWS_INTEGRATION_STARTUP.md). Revision `0010` has 80 application tables and 129 FastAPI paths. The sections below retain earlier integration history. Where startup, schema or endpoints differ, use these Phase 8B references.

## Earlier integrated build

The entries below describe earlier milestones. The current branch `integration/full-system` includes SQLite 0008, 82 OpenAPI paths, React guest, coordinator and volunteer flows, the Python engines, explicit exercise data and reconciliation. See [verification](FINAL_VERIFICATION.md), [startup](HANDOFF.md) and [contracts](INTEGRATION_CONTRACTS.md). Only the connected build uses the operational endpoints. The default PWA remains a separate exercise.

## Discovery on 14 December 2026 (India)

The selected workspace had no files or Git metadata. Git advertised no refs before cloning. After cloning https://github.com/Arpit248-3/Resilinet.git and fetching, main was unborn, all-ref commit count was zero, no remote heads, tags or PRs existed and GitHub returned 409 for commits. The integration base is an independent root on himanshu/backend-integration. No local modifications, project instructions or teammate code needed merging. No push is authorized at this stage.

Tracked files, nested instructions, server, database, migrations, services, frontend, IndexedDB queue, shared schemas, engine functions, datasets, simulators, tests, manifests, environment templates, docs and startup scripts were absent. There were no persisted features, mocks or prior implementations to repair. The adjacent ResiliNet_Documentation.txt is a concept note outside Git. Its mesh, voice, crypto and edge routing ideas provide no executable interface. Leave it untouched.

No supported runtime or dependency manager was declared. Baseline tools included Python 3.11.9 with SQLite 3.45.1, Node 24.14.0, npm 11.9.0 and uv 0.13.15. Nothing could be installed from repository manifests. See [recorded checks](TEST_MATRIX.md). New backend target is uv with Python 3.13 and patched SQLite. Frontend runtime belongs to Arpit.

## Historical foundation verified on 14 December 2026

Branch `himanshu/backend-integration` starts at discovery commit `fd35908`. The verified foundation is `747256f`. Use `git log -1 --oneline` for the current documentation tip. The clone's local Git author uses the authenticated HimanshuMankotia account and its GitHub no-reply address. No global Git identity was changed.

| Area | Implemented and exercised | Outstanding |
| --- | --- | --- |
| Runtime | Python 3.13.18, SQLite 3.55.0, FastAPI 0.168.0, SQLAlchemy 2.0.59, Pydantic 2.14.4, Alembic 1.20.1, Uvicorn 0.56.0, locked by uv | Linux and hosted deployment verification |
| API | GET /api/health, /api/health/live and /api/health/ready. POST /api/disasters/{disaster_id}/sos. PUT /api/disasters/{disaster_id}/reports/{event_id}/incident | No batch endpoint, offline client, report correction API or public dashboard |
| Access | Database-backed bearer digest, active user and active disaster membership, operator-only grouping, author-bound retries | Seeded local exercise credential only. No enrolment, session expiry, rotation UI or production identity provider |
| Durability | Two forward migrations, 26 application tables, WAL, foreign keys, immutable SOS and history, explicit seeding and online backup/restore | No real legacy dataset existed. Recovery from physical media loss needs independent backups |
| Processing | Single-report worker, conditional completion, retries, leases, review command, grouping history and per-source assessment versions | No real engine, cross-report synthesis, fleet monitoring, automatic worker supervision or review resolution UI |
| Operations | Schema and selected boundary validation for stock, zones, allocations, assignments, hazards, routes, deliveries, public keys and receipts | No approval, dispatch, stock movement, delivery, signature or verification workflows |

All 55 foundation [regressions](TEST_MATRIX.md) passed, including all 21 mandatory cases. See [failure matrix](FAILURE_MODE_MATRIX.md) for scope and evidence. No production DB was inspected or changed. No remote delivery has occurred. The local test server shuts down after verification.

The real frontend and all six decision interfaces are absent. Tests use synthetic data and explicit callables. Default health is degraded with intake ready after migration. Pending work waits for an adapter. Never use the test adapter against real reports.

## Current security stage

Starting at 474e64e, the existing foundation passed 55/55 tests before changes. No upstream branches or client implementation were available. The security update retains v1 event payloads and migrates forward to 0003, with 34 application tables and 22 OpenAPI paths. The previous static bearer is retired. See [integration notes](INTEGRATION_CONTRACTS.md), [permissions](SECURITY.md) and [local setup](HANDOFF.md).

| Implemented | Remaining boundary |
| --- | --- |
| Registration-free guest SOS, hashed report capabilities and private status | Offline client must protect a per-event secret to recover from lost acknowledgements |
| Argon2id passwords, signed short-lived sessions, revocation, password changes and active scoped grants | No refresh flow or external identity provider. Reauthenticate after expiry |
| Restricted record views and bulk assignment lookup, coarse public dashboard | No unfiltered export, medical detail view or general search API |
| Permission-gated stock receipts, proposal approval, assignment changes and audit | No reservation, execution or dispatch automation |
| Offline evidence capture, stale-owner review, coordinator-assisted recovery and independent verification | No automatic stock deduction, physical delivery validation, receipt issuance or Ed25519 processing |
| In-process limits, production key and HTTPS checks, cache prevention and expired-access cleanup | TLS termination, shared quotas, secret management, retention policy enforcement and independent backup infrastructure remain deployment responsibilities |

The security stage passed 73 tests, including the 55 foundation regressions. No frontend, intelligence, routing or signing implementation arrived during this stage. No remote delivery occurred.

## Synchronization and incident lifecycle stage

Continuing from `c6f8347` (`0007`), Stage 8 migrates forward to `0008` (`68` application tables / `69` total SQLite tables, `70` OpenAPI paths) with separated delivery observations vs validated deliveries, conditional custody deduction, persistent Ed25519 key storage and rotation/revocation, fenced RFC 8785 `server_attested` receipt signing workers, read-only public verification (`/api/receipts/verify`), and immutable corrections/reversals (`backend/trust_ops.py`, `backend/delivery_ops.py`, `backend/receipt_worker.py`, `backend/delivery_routes.py`).

## Inventory, allocation execution and assignment custody stage

- **Exact accounting, units and lots**: `backend/units.py` validates strict integer and fixed-precision `Decimal` inputs (rejecting binary `float`s and incompatible dimensions across `piece`, `mL`/`L`, `g`/`kg`). `stock_lots` enforces FEFO eligibility (`suitability == 'suitable'` and `expires_at > now`), excluding expired or damaged lots from `allocatable` snapshots and execution while preserving physical `on_hand`.
- **Atomic reservation & demand locking**: `POST /plans/{plan_id}/execute` and `POST /allocations/reserve` execute under `BEGIN IMMEDIATE` conditional SQL `UPDATE inventory ... WHERE on_hand - reserved >= :qty` alongside per-incident demand commitment tracking (`confirmed - (reserved + in_transit + delivered)`), explicit `all_or_nothing` / `partial` policies, medical restriction checks (`resource_policies.restricted_medical`), and `v3.commands` `request_id` idempotency.
- **Custody lifecycle & reconciliation**: Explicit command routes under `/assignments/{assignment_id}` (`pickup`, `dispatch`, `deliver`, `return`, `cancel`, `hold`, `fail`, `reconcile`) and `/inventory/{stock_id}` (`adjust`, `transfer`) maintain append-only `stock_ledger` + `v2.movements` records, deduct warehouse stock once at pickup, never re-deduct on delivery, restore physical `on_hand` on actual return, and block fabricated post-pickup return stock via `reconciliation_required`.
- **Silent-zone & hazard integration**: `_collect_allocation_inputs` and `recommend_allocations_adapter` pass non-expired `allocatable` stock, silent-zone assessment metadata, and hazard `reachable_incidents` exclusions into Arpit's `decision_engine.allocation.plan_allocations` while persisting `allocation_plan_contexts` for stale-plan protection.

## Intelligence and decision-engine stage

- **Module integration & dependency wiring**: Restored Arpit's verbatim `intelligence/`, `decision_engine/`, and `datasets/` directories from `origin/main` (`645ae1c`) without mutating Arpit's algorithms, and added `networkx>=3.4,<4` (`3.7` resolved in `uv.lock`) so `decision_engine/routing.py` imports natively. Installed `arpit_probes()` in `backend/integrations.py` while keeping `create_app()` default `Probes()` degraded when unconfigured.
- **Bounded persistent analysis workflow**: `backend/worker.py` loads an immutable `AnalysisSnapshot` on claim, delegates to `BoundedEngineRunner` (`engine_timeout_seconds=10.0`, `engine_concurrency=4`), separates finite normalized `urgency_score`, `confidence_score`, and `priority_score` (`0..1`) from `None` unknowns, flags suspicious counts (`>= 10000` by default) for review, writes append-only provenance to `report_intelligence`, and guards current `incident_intelligence_state` updates with input version, `incident_version`, `evidence_revision`, and active human override checks (`superseded` on stale arrival).
- **Silent zones, overrides, and allocation compatibility**: Coordinator endpoints under `/api/disasters/{disaster_id}` expose `/incidents/{incident_id}/assessment`, `/incidents/{incident_id}/override`, `/zones/{zone_id}/telemetry`, `/zones/assess`, `/zones/assessments`, `/allocation-snapshot`, and `/allocations/propose`. Regrouping marks `incident_intelligence_state`, active human overrides (`override_stale`), and proposed `allocation_plan_states` stale without modifying or redirecting dispatched `assignments`.

After fetching `origin/main` (`645ae1c`, Arpit's prototype PWA, Dexie outbox, `contracts/openapi.yaml`, `contracts/events.py`, `intelligence/`, `decision_engine/`), the two git histories remain separate roots (`himanshu/backend-integration` vs `origin/main`). Direct wire incompatibilities between Arpit's `/api/v1/sync/events` + `/api/v1/auth/token` client and Himanshu's `/api/sync` + `/api/auth/login` contract are documented in [INTEGRATION_CONTRACTS.md](INTEGRATION_CONTRACTS.md); Arpit-owned files on `origin/main` were inspected without overwriting either history.

| Implemented | Remaining boundary |
| --- | --- |
| Canonical SHA-256 SOS & delivery normalization (`-0.0 -> 0.0`, UTC microseconds, duplicate JSON key & `NaN`/`Inf` rejection) | Arpit `contracts/events.py` uses `event_digest` on `/api/v1` raw events; unify when merging branches |
| `POST /api/sync` bounded batch (1–50), per-event atomic `BEGIN IMMEDIATE` transactions, 7 machine statuses, `sync_concurrency` backpressure | Arpit `frontend/src/api/sync.ts` targets `/api/v1/sync/events` (`acks`) and needs integration alignment |
| Out-of-order corrections (`pending_dependency`), cycle/cross-user/cross-disaster isolation, competing branch `review`, `late` flagging | No coordinator review UI for resolving `competing_corrections` branches |
| Versioned `incident_transitions`, verified owner delivery coverage for `partially_fulfilled`/`resolved`, reopening with `new_information` | Arpit PWA `Citizen.tsx` / `SyncPanel.tsx` lacks status polling for the 6 server-backed states and guest capability flow |
| Reference client adapter `contracts/sync-client.mjs` (10 honest states, `sync_in_progress` claim/Web Locks, 413/422 splits, bounded retries) + headless Chromium IndexedDB tests (`browser_tests/`) | Live integration against Arpit's React PWA (`frontend/`) awaits coordinated branch merge |
| Arpit intelligence & decision-engine integration (`backend/engine_adapter.py`, `backend/assessments.py`, `0005` schema, bounded worker timeouts, overrides, silent zones, allocation snapshots) | `decision_engine/tests/test_simulation.py` needs optional `pyyaml`/`jsonschema`; end-to-end routing dispatch endpoint and Arpit PWA merge remain open |
| Authoritative inventory lots, atomic plan execution, assignment custody lifecycle & reconciliation (`0006`, `backend/inventory_ops.py`, `backend/inventory_routes.py`, `backend/units.py`, `tests/test_inventory_execution.py`) | Offline disconnected warehouses cannot self-allocate shared stock without server sync (partitioned quotas/stock deferred to production scaling); routing dispatch UI & Ed25519 delivery receipt signing remain open |
| Versioned hazard governance, road graph & safe NetworkX routing gate (`0007`, `backend/hazards_ops.py`, `backend/routing_ops.py`, `backend/hazards_routes.py`, `backend/inventory_ops.py`, `tests/test_hazards_routing.py`) | Automated checks do not guarantee physical road safety, map tiles default to degraded state without cached tile assets, and offline volunteers cannot receive live hazard invalidations while disconnected; `decision_engine/tests/test_simulation.py` requires optional `pyyaml`/`jsonschema` |
| Delivery lifecycle separation, persistent Ed25519 key registry, RFC 8785 signing worker, `/api/receipts/verify` & immutable corrections (`0008`, `backend/trust_ops.py`, `backend/delivery_ops.py`, `backend/receipt_worker.py`, `backend/delivery_routes.py`, `tests/test_deliveries_trust.py`) | MVP issues server-attested Ed25519 receipts rather than volunteer hardware-backed keys; application triggers cannot resist compromised DB admins, stolen private PEM files, or participant collusion without external audit anchoring & HSMs |
