# Final verification report

## Phase 8B on `feat/backend-final`

Use the [current verification record](PHASE_8B_STATUS.md), [API guide](PHASE_8B_ENDPOINTS.md), [field index](PHASE_8B_FIELDS.md) and [Windows launcher](../WINDOWS_INTEGRATION_STARTUP.md). Revision `0010` has 80 application tables and 129 FastAPI paths. The sections below retain earlier integration history. Where startup, schema or endpoints differ, use these Phase 8B references.

## Integrated baseline · 14 December 2026

Branch `integration/full-system` unites Himanshu's hardened backend (`himanshu/backend-integration` through `75f4905`) with Arpit's frontend, contracts, intelligence, and decision-engine packages (`origin/feat/arpit-development` merged through `68428e3`, preserving `ebe235b` and `5c3b015`), integrated in `647a411`, hardened in `aa87b05` (delivery replay/channel separation, explicit observation promotion, rejected observation block, current-evidence custody fulfillment accounting, explicit `.select_from(delivery_events)` join fix, obsolete-evidence reconciliation, and three regression tests), and verified in this final engineering gate. Arpit's separate `origin/feat/arpit-preintegration` (`8043063`) experimental `/api/v1` responder branch was inspected and intentionally left unmerged so working connected flows are preserved without protocol breakage.

- **Database schema**: Alembic `HEAD = "0008"`, `68` application tables (`69` SQLite tables including `alembic_version`), `PRAGMA foreign_keys=ON`, `PRAGMA recursive_triggers=ON`, `WAL` + `synchronous=FULL`.
- **HTTP API surface**: `82` FastAPI OpenAPI paths at version `1.2.0` (`backend/main.py` routers covering `/api/dashboard`, `/api/incidents`, `/api/zones`, `/api/inventory`, `/api/allocate`, `/api/hazards`, `/api/routes`, `/api/routes/{assignment_id}`, `/api/deliveries`, `/api/sync`, `/api/receipts/verify`, scoped `/api/disasters/{disaster_id}/*`, and preserved prototype `GET /api/v1/health` with `operationId: getHealth`).

## Clean-worktree reproducible install & startup verification

Executed in an isolated detached Git worktree (`$env:TEMP\resilinet-wt-*`) with a fresh `uv` environment (`$env:LOCALAPPDATA\ResiliNet\wt-venv-*`), Python `3.13.18`, `uv 0.13.15`, Node `v24.14.0`, and `npm 11.9.0`:

- `uv sync --locked --group browser` installed all `56` runtime/dev/browser packages from `uv.lock`; `uv pip check --python <venv>\Scripts\python.exe` reported `Checked 56 packages ... All installed packages are compatible`.
- `python -m compileall -q backend migrations tests browser_tests` exited cleanly (`0`).
- `uv run --locked --with pip-audit python -m pip_audit` reported `No known vulnerabilities found` (point-in-time advisory database check; does not guarantee future zero-day safety).
- In `frontend/`: `npm.cmd ci` installed `123` packages (`124` audited); `npm.cmd audit --omit=dev` and `npm.cmd audit` both reported `found 0 vulnerabilities`; connected production build (`VITE_DISASTER_ID=cd5601cb-79ba-4cc4-91c0-7dcaeeee0001 npm.cmd run build`) passed `tsc --noEmit` and built `dist/` in `2.52s` (`696ms` in main workspace build).
- Fresh isolated database migrated cleanly (`alembic upgrade head` -> `0008 (head)`, `alembic check` -> `No new upgrade operations detected.`), `python -m backend.exercise` seeded `cd5601cb-79ba-4cc4-91c0-7dcaeeee0001`, and started `backend.worker`, `backend.receipt_worker`, and `uvicorn backend.exercise:build --factory` on loopback (`GET /api/health/live` -> `{"status":"alive"}`, `GET /api/health/ready` -> `{"status":"degraded","ready":true,"database":"ready","intelligence":"degraded","routing":"degraded","signing":"degraded"}`, `GET /openapi.json` -> `82` paths, `GET /` -> HTTP `200`).
- Fail-closed production config verified: `Settings(environment="production")` without `RESILINET_JWT_KEY` or HTTPS `cors_origins` raises `ValidationError`, and `effective_signing_key_dir(Settings(environment="production", jwt_key=..., cors_origins=("https://example.org",)))` returns `None` rather than falling back to insecure development paths.

## Passing test suites (`421` verified automated tests)

| Suite                                  | Command                                                              | Result                                        | Scope                                                                                                                                                                  |
| -------------------------------------- | -------------------------------------------------------------------- | --------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Full pytest discovery                  | `uv run --locked pytest -q --tb=short`                               | `382 passed, 0 failed, 0 skipped` (`188.43s`) | `tests/` (`146`), `backend/tests/` (`32`), `decision_engine/tests/` (`114`), `intelligence/tests/` (`90`)                                                              |
| Connected browser & IndexedDB          | `uv run --locked --group browser pytest -q --tb=short browser_tests` | `7 passed, 0 failed, 0 skipped` (`43.12s`)    | `browser_tests/test_sync_browser.py` (`6` Web Locks/IDB sync tests) + `browser_tests/test_acceptance.py` (`1` full connected React -> SQLite -> restore E2E flow)      |
| Frontend TypeScript, Vite & Playwright | `Push-Location frontend; npm.cmd test`                               | `32 passed, 0 failed, 0 skipped` (`36.4s`)    | `tsc --noEmit`, `vite build`, `tests/offline.spec.ts`, `operations.spec.ts`, `recovery.spec.ts`, `simulation.spec.ts`, `visual.spec.ts` against fixture preview server |

- **Additional stress & formatting checks**: `test_two_workers` passed `40/40` sequential concurrent-barrier stress iterations (after investigating one earlier transient SQLite `500 ms` busy lock during concurrent background load; `tests/test_worker.py` also passes `10/10` standalone). `uv run --locked ruff check` passed repo-wide; `ruff format --check --exclude backend/tests backend migrations tests browser_tests` passed cleanly across all `82` Himanshu Python files; all `15` checked text files (backend docs, `README.md`, `evidence/README.md`, `evidence/acceptance/requests.json`, `tests/test_deliveries_trust.py`) maintain pure LF line endings and `253` tracked files passed secret scanning (`git log --all` private-key scan clean).

## Load, resilience & concurrency benchmark (`tests/load_exercise.py --seconds 60`)

Executed with `uv run --locked --with psutil python -m tests.load_exercise --seconds 60` (`psutil` injected via `--with psutil`):

| Phase                                | Clients | Requests | Duration | Req/s   | Latency `[p50, p95, p99]` ms  | Outcomes & retries                                                                                         | Peak API CPU / RSS    |
| ------------------------------------ | ------- | -------- | -------- | ------- | ----------------------------- | ---------------------------------------------------------------------------------------------------------- | --------------------- |
| `surge` (10)                         | `10`    | `15`     | `0.44s`  | `34.38` | `[121.61, 173.77, 182.68]`    | `10 accepted`, `5 rate_limited` retries                                                                    | `66.5%` / `114.1 MiB` |
| `surge` (50)                         | `50`    | `51`     | `1.51s`  | `33.73` | `[751.83, 1243.46, 1277.62]`  | `50 accepted`, `1 rate_limited` retry                                                                      | `62.6%` / `114.6 MiB` |
| `surge` (100)                        | `100`   | `127`    | `3.68s`  | `34.49` | `[1066.54, 2265.15, 2532.97]` | `100 accepted`, `27 rate_limited` retries                                                                  | `53.7%` / `117.4 MiB` |
| `reconnect_restart` (500 queued SOS) | `20`    | `211`    | `23.18s` | `9.1`   | `[344.57, 2240.23, 2302.63]`  | `495 accepted + 5 duplicate` (`141` retries across `20 transport`, `137 rate_limited`, `34 database_busy`) | `56.7%` / `118.2 MiB` |
| `sustained` (`--seconds 60`)         | `3`     | `168`    | `60.67s` | `2.77`  | `[40.98, 77.77, 327.29]`      | `56 accepted`, `112 health`, `0` retries                                                                   | `4.1%` / `118.4 MiB`  |

- **Post-drill accounting**: `persisted=716`, `jobs={"completed": 716}`, `discrepancies=0`. Note: this verification pass executed `--seconds 60` sustained traffic rather than a full 10-minute `--seconds 600` soak.
- **20-thread competing allocations (`tests/test_integration.py::test_twenty_competing_allocations`) & `100` vs `80`/`70` race (`tests/test_inventory_execution.py`)**: Exact conservation verified under `BEGIN IMMEDIATE` (`4/20` reserves of `10` succeed from `40` available; `1/2` succeeds on `80` vs `70` from `100` stock; full `100 -> 40 -> 40 -> 25 -> 15` lifecycle leaves `75` warehouse, `0` reserved, `0` in transit, `25` delivered).

## Standalone CLI backup, isolated restoration & reconciliation verification

- Exercised `backend.maintenance backup` and `backend.maintenance restore` into an isolated database configured with an empty non-existent `RESILINET_SIGNING_KEY_DIR`:
  - `alembic current`: `0008 (head)`; `alembic check`: `No new upgrade operations detected.`
  - Restored counts preserved cleanly: `reports=4`, `jobs=7` (`pending=1`), `incidents=1`, `report_links=3`, `inventory=1`, `inventory_movements=3`, `stock_ledger=4`, `assignments=1`, `delivery_records=1`, `receipt_records=1`, `signing_key_metadata=1`, `trusted_keys=1`, `audit_events=30`.
  - `/api/receipts/verify` verified the restored receipt (`valid_active`, `cryptographic_valid=True`, `trusted_issuer=True`, `physical_delivery_confirmed=False`) with zero private PEM material on disk or in SQLite bytes; `reconciliation.check` reported `total=0`, `checked_receipts=1`, `discrepancies=[]`.

## Domain status classification & release limits

| Domain / Requirement                                                                     | Classification                                    | Code, Test Evidence & Limits                                                                                                                                                                                                   |
| ---------------------------------------------------------------------------------------- | ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1. Backend foundation & worker failure isolation (`RN01-RN03`, `RN11-RN15`, `RN18-RN25`) | **Implemented and verified**                      | `backend/service.py`, `worker.py`, `http.py`, `logs.py`, `test_api.py`, `test_worker.py`, `test_recovery_faults.py` (`7` `os._exit(77)` crash points). Supervised workers required in prod                                     |
| 2. Database & WAL persistence (`RN20`, `RN22`, `RN24`, `RN26`)                           | **Implemented and verified**                      | `backend/persistence/db.py`, `v1..v8.py`, `migrations/`; append-only triggers & backup/restore verified locally; off-host encrypted replication is **Deferred production requirement**                                         |
| 3. Auth, RBAC, privacy & throttling (`RN04`, `RN27`, `RN29-RN43`)                        | **Implemented and verified**                      | `security.py`, `accounts.py`, `throttle.py`, `test_identity.py`, `test_operations.py`; external TLS, distributed multi-host ingress limiter & retention automation **Deferred production requirement**                         |
| 4. Offline SOS, sync & multi-tab Web Locks (`RN06`, `RN44-RN50`)                         | **Implemented and verified**                      | `synchronization.py`, `canonical.py`, `dependencies.py`, `frontend/src/outbox.ts`, `test_sync.py`, `test_sync_browser.py`; client `competing_corrections` merge UI not added; browser eviction is inherent                     |
| 5. Inventory, allocation & custody lifecycle (`RN07`, `RN33`, `RN56-RN60`)               | **Implemented and verified**                      | `inventory_ops.py`, `units.py`, FEFO `stock_lots`, `test_inventory_execution.py`, `test_integration.py`; disconnected warehouses cannot self-allocate shared stock (`MVP boundary`)                                            |
| 6. Hazards & safe NetworkX routing (`RN08`, `RN61-RN65`, `RN77`)                         | **Implemented and verified**                      | `hazards_ops.py`, `routing_ops.py`, `test_hazards_routing.py`, `test_acceptance.py`; checks graph/hazard model only, offline tile server & GIS map matching remain external                                                    |
| 7. Deliveries & Ed25519 trust (`RN09`, `RN38-RN40`, `RN66-RN69`, `RN76`, `RN82-RN84`)    | **Implemented and verified**                      | `delivery_ops.py`, `trust_ops.py`, `receipt_worker.py`, `test_deliveries_trust.py` (all tamper fields + flipped sig byte + attacker key + rotation/revocation); DB-admin tamper & HSM **Deferred production requirement**      |
| 8. Arpit integration (`RN05`, `RN51-RN55`, `RN80`)                                       | **Implemented and verified**                      | `engine_adapter.py`, `assessments.py`, `intelligence/`, `decision_engine/`, `frontend/`, merged `origin/feat/arpit-development` `68428e3`; `origin/feat/arpit-preintegration` `8043063` kept separate as `/api/v1` draft       |
| 9. Prototype `/api/v1/*` operational endpoints (except `/api/v1/health`)                 | **Not applicable**                                | Deliberately unimplemented in connected build (`frontend/src/api/operational.ts` & `fieldDelivery.ts` target hardened `/api/*` and `/api/disasters/{id}/*`); `contracts/openapi.yaml` `/api/v1/health` (`getHealth`) preserved |
| 10. Physical Android handset live-backend E2E & SMS/mesh radio                           | **Implemented but not fully verified / Deferred** | Chromium geolocation E2E passes (`390x844` + `test_acceptance.py`); Arpit's Motorola Edge 60 Pro ADB run exercised Vite `exercise.ts` only; real Android -> FastAPI E2E and SMS/mesh relay are unexecuted / out of MVP scope   |
| 11. Full 10-minute sustained soak & external HA infrastructure                           | **Implemented but not fully verified / Deferred** | `tests/load_exercise.py` verified through `--seconds 60` (`716` reports, `0` findings on `0008`) and `--seconds 20` (`678` reports, `0` findings on `0009`); full `--seconds 600` run, hosted TLS, HA failover & audit anchoring remain ops work |

## Phase H1–H12 Final Completion Verification (`feat/backend-final`, `HEAD = 0009`)

- Executed post-edit across `feat/backend-final` (`alembic upgrade head` -> `0009 (head)`, `alembic check` clean, `75` app tables / `76` SQLite tables, `110` OpenAPI paths):
  - `tests/`: **154 passed, 0 failed, 0 skipped** (`217.90s`, including all `tests/test_gps_telemetry_missions.py` & `tests/test_live_simulation_geo.py` suites).
  - `backend/tests/`: **32 passed, 0 failed, 0 skipped** (`4.15s`).
  - `intelligence/tests` + `decision_engine/tests/` (excluding YAML-optional `test_simulation.py`): **191 passed, 0 failed, 0 skipped** (`1.15s`).
  - `browser_tests/`: **7 passed, 0 failed, 0 skipped** (`38.22s`, connected `VITE_DISASTER_ID` build).
  - `frontend/` (`npm test`): **32 passed, 0 failed, 0 skipped** (`43.6s`).
  - Combined executed total: **416 passed, 0 failed, 0 skipped**.
  - Load/reconnect drill (`tests/load_exercise.py --seconds 20`): `persisted=678, jobs={"completed": 678}, discrepancies=0`.
  - See [`../BACKEND_FINAL_VERIFICATION.md`](../BACKEND_FINAL_VERIFICATION.md), [`../FINAL_FRONTEND_BACKEND_CONTRACT.md`](../FINAL_FRONTEND_BACKEND_CONTRACT.md), and [`../BACKEND_FINAL_HANDOFF.md`](../BACKEND_FINAL_HANDOFF.md).
