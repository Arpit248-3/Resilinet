# ResiliNet · Live API Verification

**Verification Environment:** `C:\Users\arpit\projects\Resilinet-integration` (`integration/phase-7`)  
**Runtime:** Python `3.13.17` + PSF-signed SQLite `3.53.4` (`WAL`, `foreign_keys=ON`, `recursive_triggers=ON`, `synchronous=FULL`, Alembic `0008`), FastAPI `0.168.0`, Vite `8.4.2`, Chromium Playwright (`1366×768` desktop & `390×844` mobile).  
**Important:** Loopback Chromium/Playwright tests against live `uvicorn` + SQLite are cleanly distinguished from physical Android handset testing (`4180` awaits USB reconnect).

## Live HTTP & SQLite Endpoints Exercised

| Endpoint | Verified Behavior | Observed Evidence & Test Scope |
| --- | --- | --- |
| `GET /api/health/ready` & `GET /api/v1/health` | `200 OK`, `"ready": true, "database": "ready"` on `127.0.0.1:8000` and proxied `127.0.0.1:4180/api/health/ready` | Direct HTTP (`Invoke-WebRequest`), `tests/test_api.py`, `browser_tests/` |
| `POST /api/auth/login`, `/api/me/operations`, `/api/auth/logout` | Issues `HS256` bearer session, scopes coordinator/volunteer access per disaster, revokes on sign out | Real HTTP Chromium login in `browser_tests/test_acceptance.py`, `test_phase7_e2e.py`, live `4180` UI smoke check |
| `POST /api/sync` | Guest batch `accepted` -> SQLite commit in `reports` (including `latitude`, `longitude`, `accuracy_m`, `original_json`), `duplicate` replay on identical UUID+payload, `invalid` item isolation, `pending_dependency` out-of-order queue | Real Chromium IndexedDB -> FastAPI -> SQLite in `browser_tests/test_acceptance.py`, `test_sync_browser.py`, `test_phase7_e2e.py` |
| `GET /api/disasters/{id}/reports/{event_id}/status` | Guest `X-Report-Capability` status progression (`received` -> `assessed`) without leaking text or coordinates | `browser_tests/test_acceptance.py` |
| `PUT /api/disasters/{id}/reports/{event_id}/incident` | Creates incident & links multiple reports, triggers worker reassessment jobs | `browser_tests/test_acceptance.py`, `test_phase7_e2e.py` |
| `GET /api/disasters/{id}/incidents/{incident_id}/assessment` | Returns `IncidentAssessmentView` with real `ArpitIntelligenceAdapter` `report_intelligence` history (`needs`, `categories`, `unknown_fields`, `review_reasons`, `reasons`, `limitations`, provenance) | Live `4180` Playwright inspection (`Need: rescue` verified) & `browser_tests/test_phase7_e2e.py` (`Need: rescue`, `water`, `medical`) |
| `PUT .../incidents/{id}/state` & `POST .../override` | Persists confirmed needs, human priority override (`88%`, `90%`), and survives full backend process restart (`restart()`) | `browser_tests/test_acceptance.py`, `test_phase7_e2e.py` |
| `POST /zones/assess`, `GET /zones/assessments`, `PUT /zones/{id}/telemetry` | Recalculates real `decision_engine.silent_zones` (`Reed Crossing · Investigate`, `recommended_action`, `reason_codes`) | `browser_tests/test_acceptance.py`, `test_phase7_e2e.py`, `live_4180` |
| `GET /api/dashboard`, `GET /allocation-snapshot`, `POST /allocations/propose`, `POST /plans/{id}/approve`, `POST /plans/{id}/execute` | `allocation-snapshot` shows unmet & silent-zone escalations; `propose` + `approve` leave `inventory.reserved == 0` until `execute` atomically reserves `40`; concurrent stale approve fails with `HTTP 409` | `browser_tests/test_acceptance.py`, `live_4180` |
| `GET /roads/graph`, `POST /hazards/observations`, `GET /hazards`, `PUT .../route-target`, `POST .../route/calculate`, `POST /hazards/{id}/decision` | WGS84 nodes rendered on `OperationsMap.tsx` with ODbL corridor (`0` external tile requests); flooding recalculates `200 m -> 500 m -> no feasible route`; hazard clear restores feasible route | `browser_tests/test_acceptance.py`, `browser_tests/test_phase7_e2e.py` |
| `POST /delivery-observations`, `POST /delivery-observations/{id}/confirm`, `POST .../pickup`, `dispatch`, `GET /receipts/{id}`, `POST /api/receipts/verify`, `GET .../reconciliation` | Volunteer online `25` + offline `5` + retry delivery; `backend.receipt_worker` signs RFC 8785 Ed25519 receipt; `/api/receipts/verify` verifies authentic payload, rejects tampered quantity (`Signature rejected`), reconciliation reports `0 discrepancies · 2 receipts checked` | `browser_tests/test_acceptance.py` |
| **Missing / Blocked Live Endpoints** | Arbitrary custom live simulation (`POST /api/simulation/run`) and responder foreground GPS telemetry (`POST /assignments/{id}/telemetry`) are **NOT implemented in backend** | Explicitly gated in UI (`Simulation.tsx` & `OperationsMap.tsx`); awaits OpenAPI v0.2 approval |

## Live Database Persistence & Restart Durability Check
- Verified via `browser_tests/test_acceptance.py` (line 294) and `browser_tests/test_phase7_e2e.py` (line 195): shutting down and restarting `uvicorn` against the same SQLite WAL database preserves committed SOS reports, GPS coordinates, grouped incidents, overridden priorities (`88%`), custody states (`In transit 10 · Delivered 30`), and signed Ed25519 receipts cleanly across process restarts.
- Persistent demo DB at `%LOCALAPPDATA%\ResiliNet\live-phase7\phase7.sqlite3` runs continuously with `backend.worker`, `backend.receipt_worker`, FastAPI `:8000`, and proxied Vite preview `:4180`.
