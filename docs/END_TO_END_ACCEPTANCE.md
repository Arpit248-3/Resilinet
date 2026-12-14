# ResiliNet · Phase 7 End-to-End Acceptance Matrix

**Evaluation Standard:** Prerecorded fixtures, mocked HTTP routes, and standalone unit tests are **NOT** counted as end-to-end live integration passes. Chromium Playwright against live FastAPI + SQLite is reported separately from physical Android handset testing.

## 1. Phase 7N Mandatory 12 Acceptance Criteria

| # | Requirement | Status | Verification Evidence & Scope |
| --- | --- | --- | --- |
| 1 | New SOS submitted to actual backend | **PASS** *(Chromium live HTTP)* · **NOT YET TESTED ON PHONE (`4180`)** | Real Chromium Citizen PWA -> `/api/sync` (`browser_tests/test_acceptance.py`, `test_phase7_e2e.py`). Physical handset verified earlier against fallback `4173` exercise server (`docs/ANDROID_DEMO_GUIDE.md`); awaiting USB reconnect for `4180`. |
| 2 | Actual persistent database record exists | **PASS** | SQLite `0008` `reports` row verified via direct SQL (`latitude`, `longitude`, `accuracy_m`, `original_json`) (`test_phase7_e2e.py`, `test_acceptance.py`). |
| 3 | Duplicate event does not create duplicate report | **PASS** | Replaying identical event returns `status: "duplicate"`, `count(reports) == 1`, `count(jobs) == 1` (`test_acceptance.py`, `test_sync_browser.py`). |
| 4 | Conflicting event is rejected | **PASS** | Altered payload fails cleanly without mutating original SQLite record (`tests/test_sync.py`, `test_acceptance.py`). |
| 5 | Backend restart preserves committed report | **PASS** | Uvicorn subprocess terminated & restarted mid-test; committed reports, priority overrides (`88%`), custody counts, and receipts persist (`test_phase7_e2e.py`, `test_acceptance.py`). |
| 6 | Actual AI analyzes arbitrary new text | **PASS** | All 3 unseen Phase 7F SOS texts processed by live `ArpitIntelligenceAdapter` worker; Coordinator `Inspect AI intelligence` renders `Need: rescue`, `water`, `medical` & provenance (`test_phase7_e2e.py`). |
| 7 | Coordinator receives the new report | **PASS** | Live `/api/dashboard` + 10s quiet poll + `Refresh` renders reports, `OperationsMap`, and incident review (`test_phase7_e2e.py`, `live_4180`). |
| 8 | Changed priority inputs produce fresh results | **PASS** | Coordinator priority review (`88%`, `90%`) and `Reassess zones` recalculate live state & `Reed Crossing · Investigate` (`test_phase7_e2e.py`, `test_acceptance.py`). |
| 9 | Current inventory produces actual allocation recommendations | **PASS** | `POST /allocations/propose` + `GET /allocation-snapshot` return real `Phase3Engine` allocation + unmet escalations (`test_acceptance.py`, `live_4180`). |
| 10 | Reservation operations preserve stock | **PASS** | `Approve plan` keeps `reserved == 0`; `Reserve and assign` atomically sets `Available 0 · Reserved 40`; concurrent stale approve returns `HTTP 409` (`test_acceptance.py`). |
| 11 | Road changes trigger actual routing | **PASS** | Flood observation invalidates `200 m -> 500 m -> no feasible route`; hazard clear restores feasible route & `OperationsMap` colors update (`test_acceptance.py`, `test_phase7_e2e.py`). |
| 12 | Actual backend failure is displayed honestly | **PASS** | Browser offline mode renders `Network offline` (Citizen) and `Offline · Last known only` + disables writes (Operations) without fixture fallback (`test_phase7_e2e.py`). |

## 2. Preserved Physical Android Evidence (`4173` Fallback) vs Live Integration (`4180`)
- **Motorola Edge 60 Pro (Android 17) on Fallback Port `4173`:** Standalone PWA launch, real `±14 m` hardware GPS capture, genuine Airplane Mode + USB disconnect persistence (`657dae7c`, `8b3f95d7`), reconnect recovery, and loopback replay protection remain **PASS** and untouched on `feat/arpit-development` (`4173`).
- **Live FastAPI Integration Port `4180`:** Desktop (`1366×768`) and mobile (`390×844`) Chromium Playwright workflows pass end to end against `http://127.0.0.1:4180` -> `127.0.0.1:8000` SQLite `0008`. Physical Android handset test on `http://127.0.0.1:4180/#citizen` is **ready for execution** once USB debugging is reconnected (`adb reverse tcp:4180 tcp:4180`).
- **OpenAPI v0.2 Contract-Blocked Workflows:** Continuous responder foreground GPS telemetry (`Responder.tsx`) and arbitrary custom HTTP simulation (`POST /api/simulation/run`) remain cleanly disabled pending joint OpenAPI v0.2 contract approval.
