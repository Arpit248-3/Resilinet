# ResiliNet Final Test Execution Report (Version 3 Release)

**Workspace:** `C:\Users\arpit\projects\Resilinet-integration`  
**Branch:** `integration/phase-7`  
**Environment:** Windows 11, Python 3.13.17 (`venv-integration`), SQLite, Node + Vite v8.4.2, Playwright Chromium

> Every check reported below reflects directly observed command output executed after our final code edits. Overlapping isolated reruns are itemized cleanly and never summed as duplicate tests.

## 1. Automated Verification Matrix

| Suite | Exact Command | Count | Result | Scope & Conditions |
| --- | --- | --- | --- | --- |
| Python Static Lint (`ruff`) | `python -m ruff check intelligence decision_engine/india_routing.py decision_engine/tests/test_india_routing.py scripts/fetch_bengaluru_osm.py tests/test_trust_interop.py` | — | **Pass (`0` errors)** | Verified after final Python/lint edits |
| Frontend TypeScript + Exercise Build | `tsc --noEmit` + `npm run build` (`!VITE_DISASTER_ID`) | — | **Pass (`✓ built in 2.88s`)** | Compiled prior to standalone Playwright suite |
| Frontend TypeScript + Connected Build | `tsc --noEmit` + `VITE_DISASTER_ID=cd5601cb-79ba-4cc4-91c0-7dcaeeee0001 npm run build` | — | **Pass (`✓ built in 3.57s`)** | Active connected bundle deployed on `http://127.0.0.1:4180/` |
| Intelligence & Decision Engine | `python -m pytest intelligence decision_engine -q` | **224** | **224 passed (`5.06s`)** | 214 baseline + `test_clustering.py` (5) + `test_india_routing.py` (5) after final edits |
| Connected E2E + Interop + Telemetry | `python -m pytest tests/test_trust_interop.py tests/test_gps_telemetry_missions.py browser_tests -v` | **15** | **15 passed (`214.55s`)** | `test_trust_interop.py` (2), `test_gps_telemetry_missions.py` (5), `browser_tests/` (8 connected Chromium tests against real FastAPI/SQLite) |
| Standalone Playwright + Axe Accessibility | `PLAYWRIGHT_PORT=4185 PLAYWRIGHT_API_PORT=4186 playwright test --workers=1` | **41** | **40 passed, 1 timed out (`2.7m`)** | All new `qr_crypto.spec.ts` (2), `v3_features.spec.ts` (3), and 4-viewport WCAG Axe `visual.spec.ts` (4) passed; single transient 45s cold persistent-context timeout in `offline.spec.ts:50` |
| Isolated Rerun of `offline browser restart` | `playwright test tests/offline.spec.ts:50 --workers=1` | **1** *(subset of 41)* | **1 passed (`22.1s` test / `25.6s` total)** | Confirmed clean persistent Service Worker + IndexedDB offline reload recovery |

## 2. Live Running Stack & Data Preservation Verification

- **Fallback Demo Server (`http://127.0.0.1:4173/`):** HTTP `200`, untouched throughout Version 3 development.
- **Integrated Command Center (`http://127.0.0.1:4180/`):** HTTP `200`, refreshed with latest `VITE_DISASTER_ID=cd5601cb-79ba-4cc4-91c0-7dcaeeee0001` build.
- **Backend Dependency Health (`http://127.0.0.1:8000/api/health/dependencies`):** `{"status": "ready", "ready": true, "worker": "ready", "receipt_worker": "ready", "migration_head_match": true}`.
- **Persistent SQLite Integration DB (`phase7.sqlite3`):** `4` persisted reports, `1` incident, `0` deliveries; original Motorola Edge 60 Pro report `fb7247b3` intact (`cd5601cb`).
- **Inherited Unmodified Backend Suite Baseline:** Earlier full `tests/` sweep recorded `157 passed, 5 failed, 2 errors` with `28/28` passing on isolated reruns (`backend/`, `contracts/` remained untouched by Version 3 changes).
