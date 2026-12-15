# ResiliNet Phase 8B verification

14 December 2026 · `feat/backend-final` · Alembic `0010` · 80 application tables · 129 FastAPI paths

[Coordinator and field API](PHASE_8B_ENDPOINTS.md) · [Generated field index](PHASE_8B_FIELDS.md) · [Windows startup](../WINDOWS_INTEGRATION_STARTUP.md) · [Failure matrix](FAILURE_MODE_MATRIX.md)

The branch incorporates Arpit's Phase 8A `81e38db` and the prior backend `eff320f` at merge `1ee1b21`. `488a441` introduced M1 and M2. The verified privacy checkpoint `265af43` was published first. The following evidence covers the integrated application through `6b27178`. Counts in the milestone table overlap and must not be added to the final totals.

## Milestones

All rows passed the indicated final or targeted checks. Counts are passed / failed / skipped. No unresolved dependency on Arpit blocks local integration. The final column identifies client responsibilities and operating limits. Paths without a leading directory in the file column are under `backend/`. API paths below omit the scoped prefix unless they start with `/api/`.

| Milestone and commit | Implementation and files | Available API | Executed evidence | Remaining scope |
|---|---|---|---|---|
| M1 verified · `488a441`, `265af43` | `engine_adapter.py`, `worker.py`, `live_ops.py`, `tests/test_phase8b_location_preview.py` | `/api/sync`, `/sos`, `/intelligence/analyze` | 20 / 0 / 0 in the M1–2 set. Real extractor receives the offline location including capture time and accuracy. | Keep device evidence unverified. No engine change requested. |
| M2 verified · `488a441`, `265af43` | `privacy.py`, `dashboard.py`, `schemas.py`, `service.py` | `/api/dashboard`, `/reports/{event_id}`, `/reports/{event_id}/status` | Same 20 / 0 / 0 including 4 location and privacy cases. Pending, malformed, superseded and private data exercised. | Render nullable fields and withheld landmarks. Do not use the private detail DTO as a preview. |
| M3 verified · `59377b2`, `afbde3f` | `responders.py`, `responder_routes.py`, `persistence/v10.py`, migration `0010_phase8b_operations.py` | `/responders/me/profile`, `/availability`, `/heartbeat`, `/location-sharing/start` and `/stop` under `/responders/me`, `/responders/telemetry`, `/responders/positions` | 45 / 0 / 0 in the M3–4 set. Includes delayed, duplicate, wrong owner, epoch, clock correction, stop, restart and stale fixes. | New devices should obtain a new epoch. The separate pre-integration Responder tab remains local. |
| M4 verified · `59377b2`, `afbde3f` | `responders.py`, `inventory_ops.py`, `operations.py`, `delivery_ops.py`, `reconciliation.py` | `/missions`, `/assignments/{id}/acknowledge`, `/decline`, `/mission-status`, `/owner` and custody actions on the assignment | Same 45 / 0 / 0. Concurrent acceptance, hold and resume, pickup, decline, reassignment, custody and partial delivery checked. | Several pending offers can coexist. Only one accepted active mission per person and disaster. Resolve legacy conflicts before migration. |
| M5 verified · `7b8f5e7`, `afbde3f` | `exercise.py`, `exercise_replay.py`, `simulation_runs.py`, `live_routes.py`, `config.py`, `http.py`, `frontend/src/screens/Operations.tsx`, `Simulation.tsx`, `frontend/src/api/operational.ts` | `/simulation/run`, `/simulation/runs`, run GET and pause, resume, step, advance and reset | Stateful test 1 / 0 / 0 and connected restart test 1 / 0 / 0. Repeated seed, duplicate and competing steps, two-run isolation, reset, verified partial receipt and dashboard. | Development playback. The API distinguishes configurable engine forecasts from fixed demonstration transactions. |
| M6 verified · `59377b2` | `hazards_ops.py`, `hazards_routes.py`, `routing_ops.py`, `responders.py`, `tests/test_live_simulation_geo.py` | `/roads/nearest`, `/roads/graph`, assignment `route-target`, `route/calculate`, `route`, `route/ack` and hazard endpoints | 9 / 0 / 0 selected routing, fallback, closure and workflow checks. | Select an authorized destination node. No routing claim outside the known graph or ETA without timing data. |
| M7 verified · `afbde3f`, `ce5f0e2` | `main.py`, `integrations.py`, `schemas.py`, `persistence/db.py`, `persistence/v10.py`, `worker.py`, `receipt_worker.py`, `tests/test_api.py`, `test_live.py`, `test_deliveries_trust.py` | `/api/health`, `/api/health/live`, `/api/health/ready`, `/api/health/dependencies` | 4 / 0 / 0 targeted readiness and deadline checks. 2 / 0 / 0 signing coverage and recovery recheck. | Continuous workers are required for heartbeats. Persistent ingestion remains available during optional outages. |
| M8 verified · `6b27178` | `scripts/start_dev_stack.ps1`, `backend/exercise.py`, `.env.example`, `docs/WINDOWS_INTEGRATION_STARTUP.md` | Loopback API, Vite proxy and dependency health | 8 / 0 / 0 manual launch cases. Clean smoke, repeated clean setup, demo smoke twice, occupied port, missing passwords, missing Python path and production rejection. | Bring original demo credentials on rerun. Only local Windows development was exercised. |
| M9 verified · `afbde3f`, `20cc803`, `ce5f0e2`, `6b27178` | `tests/test_phase8b_operations_e2e.py`, `browser_tests/test_phase7_e2e.py`, `frontend/tests/preintegration.spec.ts` and these engineering documents | Full operational API and connected dashboard | 410 / 0 / 0 Python, 36 / 0 / 0 frontend, 8 / 0 / 0 connected browser. | No backend merge blocker. Production rollout, continuous external monitoring and independent field validation are outside this run. |

## Reproducible checks

The final run used an index export to an independent directory under local application data, a fresh external uv environment and `npm.cmd ci`. The corrected files were exported again before retesting. Python 3.13.18, SQLite 3.55.0, Node 24.14.0. See the [PowerShell commands](../WINDOWS_INTEGRATION_STARTUP.md#regression-commands). The combined Python command used default pytest discovery with a local JUnit file. Group counts below were read from its test cases.

| Suite | Passed | Failed | Skipped |
|---|---:|---:|---:|
| `intelligence/tests` | 100 | 0 | 0 |
| `decision_engine/tests` | 114 | 0 | 0 |
| `backend/tests` | 32 | 0 | 0 |
| `tests` | 164 | 0 | 0 |
| `frontend` via `npm.cmd test` | 36 | 0 | 0 |
| `browser_tests` against the connected exercise build | 8 | 0 | 0 |
| Total | 454 | 0 | 0 |

The reported 214 engine tests and 8 browser tests were reproduced. The previous 60 backend figure did not identify its selection. The two current backend directories contain 196 passing cases in total. No fixed minimum count was substituted for discovery.

- M1–2 combined `tests/test_phase8b_location_preview.py`, `test_intelligence_integration.py`, `test_live_simulation_geo.py` and `test_live.py`.
- M3–4 combined `tests/test_phase8b_operations_e2e.py`, `test_gps_telemetry_missions.py`, `test_inventory_execution.py`, `test_deliveries_trust.py`, `test_integration.py`, `test_hazards_routing.py` and `test_live_simulation_geo.py`. An early concurrent run emitted a Pydantic field warning. The final combined run reported none.
- M6 selected `fallbacks or stitching or route or hazard or workflow` in the geographic, hazard and Phase 8B workflow suites. M7 selected `readiness or stateful or slow_body or missing_database or degrade or optional` in the API and Phase 8B workflow suites.
- `uv lock --check`, `uv pip check`, compileall, Ruff lint and the scoped Python formatting check passed. Prettier passed with automatic line endings on the selected client files. The default check flagged Windows checkout line endings. Both Vite builds passed with a chunk size advisory. The Python lock export and npm audit returned no known vulnerabilities. The tracked secret scan matched existing synthetic data, checksums, public material and test examples. No new secret finding.
- OpenAPI validation passed for 129 paths. All 53 table entries in the guide matched service methods and paths. Request fragments were checked against their schema after substituting IDs, timestamps and command fields. A missing hazard description in the example was corrected before publication.
- The connected browser exercised offline GPS capture, three real intelligence jobs, private coordinator preview, grouping, zone updates, map rendering, simulation pause, restart, resume, receipt verification and reset. In the operational database it checked three reports, zero exercise deliveries and the reset cursor.
- `test_phase8b_complete_18_step_cross_module_workflow` exercises offline synchronization, assessment, authorization, acceptance, telemetry, graph changes, reroute, delivery observation and evidence confirmation, receipt verification, incident resolution, dashboard state and reconciliation. It exercises a closure while carrying stock. The isolated replay separately exercises a closure before pickup. At seed 1729 the original 200 m route was invalidated, the 500 m detour excluded the blocked road, 14 of 40 packs were delivered, 26 remained in transit, demand was 46 outstanding and reconciliation returned zero discrepancies. Receipt verification used only the temporary exercise registry.

## Failures investigated

| Reproduction | Cause and repair | Evidence after repair |
|---|---|---|
| Raw civic-looking free text or malformed review data in previews | Constrain output to reviewed civic labels and safe structured findings. | Privacy suite passes, including the real worker adapter. |
| Live path inventory failed against an older route count | New aliases and health controls changed the live schema. | The loopback test checks the current paths and required operations. |
| An undeclared responder appeared available | The legacy storage default was treated as an explicit declaration. | Unknown until declared. Session and acceptance tests pass. |
| Backwards edge accepted and 87-second estimate shown without segment timing | Validate polyline direction near the node pair. Remove invented time on primary and alternate routes. | Geographic regression and closure tests pass. |
| Draft simulation derived deliveries and a signing key from public inputs | Replace projected deliveries with the existing migrated exercise and real receipt service. Supply the correct simulation scope on the hazard. | Verified isolated receipt and stock balance. |
| Local Chrome injected external Kaspersky requests | Use the project-pinned Playwright Chromium for the strict network test. Keep the zero-request assertion and add a same-origin document policy. | All 8 connected cases passed. Machine security settings unchanged. |
| Timeout response raised a missing path error | The document policy assumed every ASGI scope included a path. Use a safe lookup. | Existing slow body case passed. |
| Windows launcher could not find Node | PowerShell resolved two installations. Select the first application on PATH. | Vite and proxy passed twice with the same key hash. |
| Default frontend had 35 passes and one network assertion failure | The assertion used hardcoded 4178 while the preview ran on 4173. Compare URL origins using Playwright configuration. | All 36 passed with external requests still forbidden. |
| Backend integration had 163 passes and one signing readiness failure | A test with two active operations and one key failed before the delivery race. Reproduced three times. Measure configured signing in health and all-operation coverage in dependencies. | Both assertions passed, including the original delivery race. Full 410-test rerun passed. |
