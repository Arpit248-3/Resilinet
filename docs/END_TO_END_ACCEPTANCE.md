# ResiliNet · Phase 7 End-to-End Acceptance Matrix

**Evaluation Standard:** Prerecorded fixtures, mocked HTTP routes, and standalone unit tests are **NOT** counted as end-to-end live integration passes. Chromium Playwright against live FastAPI + SQLite is reported separately from physical Android handset testing.

## 1. Phase 7N Mandatory 12 Acceptance Criteria

| # | Requirement | Status | Verification Evidence & Scope |
| --- | --- | --- | --- |
| 1 | New SOS submitted to actual backend | **PASS** *(Chromium live HTTP)* · **PENDING USER PHONE EXECUTION (`4180`)** | Real Chromium Citizen PWA -> `/api/sync` (`browser_tests/test_acceptance.py`, `test_phase7_e2e.py`). Motorola Edge 60 Pro verified earlier on `4173` exercise server (`ANDROID_DEMO_GUIDE.md`); `4180` URL is open on handset for live FastAPI experiment. |
| 2 | Actual persistent database record exists | **PASS** | SQLite `0008` `reports` row verified (`latitude`, `longitude`, `accuracy_m`, `original_json`) (`test_phase7_e2e.py`, `test_acceptance.py`). |
| 3 | Duplicate event does not create duplicate report | **PASS** | Identical replay returns `duplicate` with `count(reports) == 1`, `count(jobs) == 1` (`test_acceptance.py`, `test_sync_browser.py`). |
| 4 | Conflicting event is rejected | **PASS** | Altered text, location, or count fails cleanly without overwriting SQLite (`tests/test_sync.py`, `test_acceptance.py`). |
| 5 | Backend restart preserves committed report | **PASS** | Uvicorn killed and restarted cleanly against same WAL DB; reports, overrides (`88%`), custody counts, and receipts persist (`test_phase7_e2e.py`, `test_acceptance.py`). |
| 6 | Actual AI analyzes arbitrary new text | **PASS** | 3 unseen Phase 7F SOS texts analyzed by live `ArpitIntelligenceAdapter` worker; Coordinator `Inspect AI intelligence` displays `Need: rescue`, `water`, `medical` & provenance (`test_phase7_e2e.py`). |
| 7 | Coordinator receives the new report | **PASS** | Live `/api/dashboard` + 10s quiet poll + `Refresh` displays reports, `OperationsMap`, and AI intelligence (`test_phase7_e2e.py`, live `:4180`). |
| 8 | Changed priority inputs produce fresh results | **PASS** | Coordinator priority confirmation (`88%`, `90%`) and `Reassess zones` recalculate live state (`test_phase7_e2e.py`, `test_acceptance.py`). |
| 9 | Current inventory produces actual allocation recommendations | **PASS** | `POST /allocations/propose` + `GET /allocation-snapshot` return live `Phase3Engine` recommendations + unmet escalations (`test_acceptance.py`, live `:4180`). |
| 10 | Reservation operations preserve stock | **PASS** | `Approve plan` leaves `reserved == 0`; `Reserve and assign` reserves `40`; concurrent stale approval returns `HTTP 409` (`test_acceptance.py`). |
| 11 | Road changes trigger actual routing | **PASS** | Flooding changes route `200 m -> 500 m -> no feasible route`; hazard clear restores feasible route (`test_acceptance.py`, `test_phase7_e2e.py`). |
| 12 | Actual backend failure is displayed honestly | **PASS** | Browser offline state displays `Network offline` (Citizen) and `Offline · Last known only` (Operations) without fixture fallback (`test_phase7_e2e.py`). |

## 2. Cryptographic & Physical Device Distinction
- **Tampering & Trust (`6aa16da` + `e8e9a03`):** Validated `tests/test_deliveries_trust.py` (`8/8` passing, including single-byte signature bit-flip, forged issuer, and timestamp tampering) and browser `/api/receipts/verify` tampering rejection (`test_acceptance.py`). Signature verification proves server attestation integrity, never independent physical handoff.
- **Physical Android Port `4173` vs Port `4180`:** Port `4173` physical Motorola Edge 60 Pro evidence (`b3f875f0`, `657dae7c`, `8b3f95d7`) remains preserved untouched. Live FastAPI handset sync on `http://127.0.0.1:4180/#citizen` has ADB reverse active and awaits user execution.
