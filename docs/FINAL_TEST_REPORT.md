# ResiliNet Final Test Execution Report

**Workspace:** `C:\Users\arpit\projects\Resilinet-integration`  
**Branch:** `integration/phase-7` (`c0acd11`, pre-documentation code baseline)  
**Environment:** Windows 11, Python 3.13.17 (`venv-integration`), SQLite 3.53.4, Node + Vite v8.4.2, Playwright Chromium  

> Every result below was directly observed from command execution in this session after the final code edit. Overlapping isolated reruns are listed separately and never summed as extra unique tests.

## 1. Automated Verification Summary

| Suite | Command | Unique Count | Final Run Result | Notes |
| --- | --- | --- | --- | --- |
| Python static lint | `python -m ruff check backend migrations tests browser_tests` | — | **Pass (`0` issues)** | Run after final merge & edits |
| Frontend TypeScript + Vite connected build | `tsc --noEmit` + `VITE_DISASTER_ID=... npm run build` | — | **Pass (`✓ built in 3.18s`)** | Rebuilt cleanly with connected disaster ID after standalone suite |
| Intelligence & Decision Engine unit tests | `python -m pytest intelligence decision_engine -q` | **214** | **214 passed** (`3.83s`) | Covers `sos-en-v2`, TF-IDF, fusion, priority, silent zones, allocation, routing, simulation/orchestrator |
| Backend wire & schema contracts | `python -m pytest backend/tests -q` | **32** | **32 passed** (`14.29s`) | OpenAPI schema + fixture storage checks |
| Connected browser E2E suite | `python -m pytest browser_tests -v` | **8** | **8 passed** (`122.56s`) | `test_acceptance.py` (1), `test_phase7_e2e.py` (1), `test_sync_browser.py` (6); ran against connected `frontend/dist` + Uvicorn + Chromium |
| Full backend suite (`tests/`) — full sweep | `python -m pytest tests -q --tb=short` | **164** | **157 passed, 5 failed, 2 errors** (`719.35s`) | All 7 non-passes were transient `504 request_timeout` against the 5s `tests/conftest.py` request cap during monolithic Windows SQLite temp-DB DDL I/O |
| Backend `504` affected modules — isolated rerun | `pytest tests/test_intelligence_integration.py tests/test_inventory_execution.py tests/test_phase8b_operations_e2e.py::test_readiness_degradation_and_recovery tests/test_sync.py::test_reconnect_pressure tests/test_sync.py::test_foreign_pending_parent_cannot_attach tests/test_worker.py::test_expired_fence -v` | **28** *(subset of 164)* | **28 passed, 0 failed** (`93.31s`) | Confirms zero logic/contract failures in the 7 transient `504` cases |
| Standalone Playwright + Axe suite | `PLAYWRIGHT_PORT=4185 PLAYWRIGHT_API_PORT=4186 npm test` (`!disaster`) | **36** | **35 passed, 1 timed out** (`2.3m`) | Timeout in `offline.spec.ts:50` during parallel cold Vite optimizer startup |
| Standalone `offline browser restart` rerun | `npx playwright test tests/offline.spec.ts -g "offline browser restart"` | **1** *(subset of 36)* | **1 passed** (`26.0s`) | Passed cleanly in isolation before connected rebuild |
| Live `:4180` M1/M3/M5/M6 & 5-viewport audit | Custom Playwright check on `http://127.0.0.1:4180/` | **4 live flows + 6 viewport checks** | **Pass (`0` page errors, `0` overflows)** | Verified `DependencyHealth`, `/intelligence/analyze`, `/roads/nearest`, `/simulation/run`, `1440/1366/1280/768/390` + `#citizen` `390` |

## 2. Live Runtime & Data Preservation Checks

- `http://127.0.0.1:4173/` (Fallback Demo): HTTP `200`, untouched throughout testing.
- `http://127.0.0.1:8000/api/health/dependencies`: `{"status":"ready","ready":true,"database":"ready","database_writable":true,"migration_head_match":true,"intelligence":"ready","decision_engine":"ready","routing":"ready","simulation":"ready","signing":"ready","worker":"ready","receipt_worker":"ready","worker_queue":"idle"}`.
- `phase7.sqlite3`: Alembic `0010 (head)`, `PRAGMA integrity_check == ok`, `reports == 4`, `deliveries == 0`, physical phone report `fb7247b3` preserved at `nlp_version = sos-en-v1`.
