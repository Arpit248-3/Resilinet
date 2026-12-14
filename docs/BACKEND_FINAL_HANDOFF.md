# Backend Final Handoff (`feat/backend-final`)

For Phase 8B use the [current API](backend/PHASE_8B_ENDPOINTS.md), [verification](backend/PHASE_8B_STATUS.md) and [Windows startup](WINDOWS_INTEGRATION_STARTUP.md). Earlier milestones below use the previous schema.

For frontend web dashboard, responder workspace, and Citizen/Responder Android integration with Arpit (`integration/phase-7`).

## 1. Branch & Baseline

- **Branch**: `feat/backend-final` (branched cleanly from `integration/full-system` at `6aa16da1e83172ee46e9612669ddb01d31f30c45`).
- **Alembic Schema Head**: `0009` (`migrations/versions/0009_gps_telemetry_missions.py`, `backend/persistence/v9.py`, `75` app tables / `76` total SQLite tables).
- **OpenAPI Surface**: `110` paths served via `GET /openapi.json` (`backend.main:create_app`). Zero legacy `/api/v1/*` operational duplication (`GET /api/v1/health` preserved for compatibility).

## 2. Key New Capabilities Delivered (Phases H3–H12)

1. **Authoritative Final API Contract**: Published in [`docs/FINAL_FRONTEND_BACKEND_CONTRACT.md`](./FINAL_FRONTEND_BACKEND_CONTRACT.md) covering all 16 domains, permissions, idempotency, state machines, and examples. Note: backend grant role `"volunteer"` maps 1:1 to frontend/Android `"responder"`.
2. **Structured Citizen GPS & Incident Coordinates**: `SOS.location` + optional `SOS.zone_id` persist atomically into `v9.report_locations` (both `/api/sos`, `/api/disasters/{id}/sos`, and batch `/api/sync`). Authorized retrieval added at `GET /api/disasters/{id}/reports/{event_id}` and `GET /api/reports/{event_id}` (`coordinator` or author only; `404` otherwise); guest `/status` remains strictly PII-free. `/api/dashboard` and `/api/incidents` expose conservative derived incident centroids (`latitude`, `longitude`, `accuracy_m`, `location_status`, `location_observed_at`).
3. **Responder Mission Lifecycle**: `GET .../missions`, `GET .../missions/{id}`, `POST .../assignments/{id}/acknowledge`, and `POST .../assignments/{id}/mission-status` (`assigned -> acknowledged -> en_route -> arrived`), separated cleanly from inventory custody so `acknowledge` never triggers pickup and `arrived` never triggers delivery. Enforces dispatch route gate on `en_route`, syncs owner/terminal transitions on `reassign` and `cancel`/`deliver`.
4. **Availability & Consented Foreground GPS Telemetry**: `GET/PUT .../responders/me/profile|availability`, `POST .../responders/me/location-sharing/start|stop`, `POST .../responders/telemetry` (+ `/api/sync` `"event_type": "telemetry"`), and coordinator-only `GET .../responders/positions` with `fresh <= 120s`, `stale 120–300s`, `last_known > 300s`, `sharing_stopped`, and `unavailable`. Enforces monotonic stop barrier, out-of-order ignore, future clock skew guard, `<= 50` rolling event window, and coordinate log redaction. See [`docs/RESPONDER_TELEMETRY_SPEC.md`](./RESPONDER_TELEMETRY_SPEC.md).
5. **Live AI Inspection & Dynamic Simulation Sandbox**: Read-only `POST .../intelligence/analyze` (`intelligence.review_sos`, `advisory_only: true`) and `POST .../simulation/run` (`decision_engine.orchestrator.run_live_simulation`, `simulation_only: true`) wrapped in `BoundedEngineRunner` + `Limiter`. See [`docs/LIVE_SIMULATION_API.md`](./LIVE_SIMULATION_API.md).
6. **Geographic Polylines, Snapping & Incremental Dashboard**: `PUT .../roads/edges/{id}` supports `polyline`, `way_id`, and `road_name` (`v9.road_edge_geometries`), `GET .../roads/graph` exposes geometry metadata (`polyline | straight_endpoints`), `GET .../roads/nearest` performs Haversine node snapping, and `GET /api/dashboard` supports `?since=<ISO8601>`, `responder_positions`, `freshness`, and `task.mission_status`.
7. **Windows Developer Automation**: `scripts/start_dev_stack.ps1` + [`docs/WINDOWS_INTEGRATION_STARTUP.md`](./WINDOWS_INTEGRATION_STARTUP.md).

## 3. Coordinator UI & Android Integration Checklist for Arpit

- Switch frontend `frontend/src/api/operational.ts` clients for live SOS preview and simulation to `/api/disasters/{id}/intelligence/analyze` and `/api/disasters/{id}/simulation/run` (replacing any remaining static fixture fallback when backend is online).
- Bind responder workspace buttons to `GET /api/disasters/{id}/missions`, `POST .../acknowledge`, `POST .../mission-status`, `PUT .../responders/me/availability`, and foreground toggle `POST .../responders/me/location-sharing/start|stop`.
- Display `position_status` (`fresh` vs `stale` vs `last_known` vs `sharing_stopped`) and `geometry_status` (`polyline` vs `straight_endpoints`) honestly in map legends rather than implying live tracking during paused sharing.

## 4. Explicit Release Boundaries & Unverified External Targets

- **Deferred (`Phase H14`)**: Optional photo/voice evidence file upload (`multipart`) deferred intentionally; text/actor confirmation metadata continues working cleanly.
- **Physical Android Handset Run**: Verified via simulated HTTP + SQLite + Playwright browser tests; live on-device APK run against the local FastAPI instance remains Arpit's final handset check using [`WINDOWS_INTEGRATION_STARTUP.md`](./WINDOWS_INTEGRATION_STARTUP.md).
- **Production Operations**: Off-host WAL backup shipping, TLS termination, external Redis rate limiting, and HSM/KMS Ed25519 key custody remain deployment requirements outside the single-host SQLite prototype.
