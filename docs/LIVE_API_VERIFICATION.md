# ResiliNet · Live API Verification

**Verification Environment:** `C:\Users\arpit\projects\Resilinet-integration` (`integration/phase-7`, including `6aa16da`)
**Runtime:** PSF Python `3.13.17` + PSF-signed SQLite `3.53.4` (`WAL`, `foreign_keys=ON`, `recursive_triggers=ON`, `synchronous=FULL`, Alembic `0008`), FastAPI `0.168.0`, Vite `8.4.2`.
**Important:** Loopback Chromium Playwright tests against live `uvicorn` + SQLite and API tests are reported separately from physical Android handset testing (`http://127.0.0.1:4180/#citizen` is provisioned via `adb reverse` and ready for user manual verification).

## Live HTTP & SQLite Endpoints Exercised

| Endpoint | Verified Behavior | Observed Evidence & Scope |
| --- | --- | --- |
| `GET /api/health/ready`, `GET /api/v1/health` | `200 OK`, `"ready": true, "database": "ready"` on `:8000` and proxied `:4180/api/health/ready`; optional probes report `"degraded"` in `exercise.build()` because `arpit_probes()` is not passed | Direct HTTP, `tests/test_api.py`, `arpit_probes()` inspection |
| `POST /api/auth/login`, `/api/me/operations`, `/api/auth/logout` | Argon2id + `HS256` login, per-disaster role scoping, in-memory token retention across `#operations` ↔ `#simulation`, revocation on sign out | Real Chromium HTTP in `browser_tests/test_acceptance.py`, `test_phase7_e2e.py`, live `:4180` UI smoke check |
| `POST /api/sync` | Guest batch `accepted` -> SQLite commit (`reports.latitude`, `longitude`, `accuracy_m`, `original_json`), `duplicate` replay, `conflict` rejection on altered location/text, `pending_dependency` out-of-order queue | `browser_tests/test_acceptance.py`, `test_sync_browser.py`, `test_phase7_e2e.py`, `tests/test_sync.py` |
| `GET /api/disasters/{id}/reports/{event_id}/status` | Guest `X-Report-Capability` minimal private status progression (`received` -> `assessed`) without leaking text or coordinates | `browser_tests/test_acceptance.py` |
| `PUT /api/disasters/{id}/reports/{event_id}/incident` & `GET .../incidents/{id}/assessment` | Incident grouping + real `ArpitIntelligenceAdapter` `report_intelligence` views (`needs`, `categories`, bounds, `unknown_fields`, `review_reasons`, `reasons`, `limitations`, provenance) | Live `:4180` (`Need: rescue`), `test_phase7_e2e.py` (`Need: rescue`, `water`, `medical`), `test_acceptance.py` |
| `PUT .../incidents/{id}/state` & `POST .../override` | Confirmed needs + human override (`88%`, `90%`) persisted across backend process restart | `test_acceptance.py`, `test_phase7_e2e.py` |
| `POST /zones/assess`, `GET /zones/assessments`, `PUT .../zones/{id}/telemetry` | Recalculates `decision_engine.silent_zones` (`Reed Crossing · Investigate`, `recommended_action`, `reason_codes`) | `test_acceptance.py`, `test_phase7_e2e.py`, live `:4180` |
| `GET /api/dashboard`, `GET /allocation-snapshot`, `POST /allocations/propose`, `POST /plans/{id}/approve`, `execute` | Atomic stock conservation (`Available 0 · Reserved 40`), unmet/outreach escalations displayed, concurrent stale `HTTP 409` rejection | `test_acceptance.py`, live `:4180` |
| `GET /roads/graph`, `POST /hazards/observations`, `GET /hazards`, `PUT .../route-target`, `POST .../route/calculate`, `POST /hazards/{id}/decision` | WGS84 `OperationsMap` + ODbL corridor (`0` external tile calls), flooding `200 m -> 500 m -> no feasible route`, hazard clear restores route | `test_acceptance.py`, `test_phase7_e2e.py`, live `:4180` |
| `POST /delivery-observations`, `confirm`, `pickup`, `dispatch`, `GET /receipts/{id}`, `POST /api/receipts/verify`, `GET .../reconciliation` | Online `25` + offline `5` delivery, RFC 8785 Ed25519 signing via `backend.receipt_worker`, `trust_status` + single-byte tamper rejection (`6aa16da`), `0` discrepancies | `test_acceptance.py`, `tests/test_deliveries_trust.py` |
| **Pending v0.2 Endpoints** | `POST /api/simulation/run` & `POST /assignments/{id}/telemetry` do not exist in backend | Gated cleanly in `Simulation.tsx` and `OperationsMap.tsx` |
