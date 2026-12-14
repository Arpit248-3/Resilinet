# Final Frontend–Backend Integration Contract (API `v1.2.0`)

For Phase 8B use the [current API](backend/PHASE_8B_ENDPOINTS.md), [verification](backend/PHASE_8B_STATUS.md) and [Windows startup](WINDOWS_INTEGRATION_STARTUP.md). Earlier milestones below use the previous schema.

**Status**: Authoritative contract implemented on branch `feat/backend-final` (alembic `HEAD = 0009`, `110` OpenAPI paths verified via `GET /openapi.json`).

This document supersedes earlier draft extension proposals (`docs/OPENAPI_V0_2_PROPOSAL.md`) and specifies exact live HTTP endpoints, authentication, schemas, state constraints, idempotency, error formats, and verified examples across Web (Coordinator/Responder) and Android (Citizen/Responder) clients.

---

## 0. Conventions, Role Mapping & Error Envelope

- **Base Namespaces**:
  - Health compatibility check: `GET /api/v1/health` (`operationId: getHealth`) -> `{"status": "ok"}`.
  - Operational endpoints: `/api/*` and disaster-scoped `/api/disasters/{disaster_id}/*`.
  - Legacy `/api/v1/*` operational routes are **not** recreated.
- **Role Mapping**:
  - Backend RBAC grant roles: `"administrator"`, `"coordinator"`, `"volunteer"`, `"citizen"`.
  - Arpit's "Responder" role maps directly to backend `"volunteer"`.
  - Coordinators (`"coordinator"`) can also invoke responder self-service/mission actions when testing or overseeing field missions, while fleet-wide responder coordinates (`GET .../responders/positions`) and simulations (`POST .../simulation/run`) remain `"coordinator"`-only.
- **Error Envelope (`ErrorResponse`)**:
  ```json
  {
    "schema_version": 1,
    "error": {
      "code": "invalid_transition",
      "message": "Invalid transition",
      "correlation_id": "550e8400-e29b-41d4-a716-446655440000"
    }
  }
  ```
- **Number, Time & JSON Safety**:
  - Reject duplicate JSON object keys and non-finite numbers (`NaN`, `Infinity`, `-Infinity`) with `422 invalid_request`.
  - Timestamps (`ClientTime` / `AwareDatetime`) must include an explicit timezone offset (normalized to UTC ISO-8601 microsecond strings server-side).
  - Never send `(0.0, 0.0)` when GPS is unavailable; send `null` or omit `location`.

---

## 1. Authentication & Accounts

| Method & Path | Auth | Purpose |
| --- | --- | --- |
| `POST /api/auth/login` | Public (`{username, password}`) | Returns `{access_token, token_type: "bearer", expires_at, user_id}` |
| `POST /api/auth/logout` | Bearer JWT | Revokes active session (`204`) |
| `PUT /api/auth/password` | Bearer JWT | Updates password and revokes prior sessions (`204`) |
| `GET /api/me/operations` | Bearer JWT | Lists disasters & roles granted to caller |
| `POST /api/disasters/{disaster_id}/users` | Coordinator / Admin | Creates user in operation (`201`) |
| `PUT /api/disasters/{disaster_id}/members/{user_id}` | Admin | Grants/updates member role (`administrator`, `coordinator`, `volunteer`, `citizen`) |

---

## 2. Citizen SOS Synchronization & Citizen GPS

| Method & Path | Auth | Statuses / Notes |
| --- | --- | --- |
| `POST /api/sos` (`?disaster_id=...`) / `POST /api/disasters/{disaster_id}/sos` | Guest (`X-Report-Capability` optional) or Bearer JWT | `202 accepted` (or `pending_dependency`), `200 duplicate`, `409 conflict`, `422 invalid_request` / `invalid_zone` |
| `POST /api/sync` | Optional Guest capability (per item) or Bearer JWT | Bounded batch (`1..50` items): accepts `sos`, `correction`, `delivery`, and `telemetry` events |
| `GET /api/disasters/{disaster_id}/sync/queue` | Coordinator JWT | Returns integer queue counts without private citizen text or GPS |
| `PUT /api/disasters/{disaster_id}/reports/{event_id}/incident` | Coordinator JWT | Regroups/merges/splits reports across incidents with optimistic `expected_version` |

### Validated Citizen GPS Request Example (`POST /api/disasters/{disaster_id}/sos`)

```json
{
  "schema_version": 1,
  "event_id": "2c8353f0-9045-4c04-9530-9f56fd3d1001",
  "text": "Flood water entering school shelter; 6 people need clean water.",
  "captured_at": "2026-12-14T10:15:00+05:30",
  "affected_people": 6,
  "zone_id": "431efd3e-1f04-4843-8d18-b39e230601d1",
  "location": {
    "latitude": 12.9279,
    "longitude": 77.6271,
    "accuracy_m": 9.5,
    "source": "gps",
    "captured_at": "2026-12-14T10:14:58+05:30",
    "landmark": "Main Gate"
  }
}
```

### Actual Response (`202 Accepted`)

```json
{
  "schema_version": 1,
  "disaster_id": "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001",
  "event_id": "2c8353f0-9045-4c04-9530-9f56fd3d1001",
  "job_id": "8e10cd9c-f184-47f4-9c1c-91ecbc732100",
  "received_at": "2026-12-14T04:45:01.102400+00:00",
  "clock_suspect": false,
  "status": "accepted"
}
```

### Idempotency & Constraints

- `event_id` is client-generated once at capture time and reused across retries.
- Identical payload replay returns `200 duplicate` without creating new reports, jobs, or incidents.
- Reusing `event_id` with altered text, coordinates, `zone_id`, or owner returns `409 conflict`.
- `location` is optional; missing GPS stores `location_status = "unavailable"` cleanly without rejection.

---

## 3. Guest Report Status vs Authorized Report Detail

| Method & Path | Auth | Privacy & Behaviour |
| --- | --- | --- |
| `GET /api/disasters/{disaster_id}/reports/{event_id}/status` (`?details=true`) | Reporter JWT OR `X-Report-Capability` (`64` hex chars) | Returns non-PII status stages (`received`, `processing`, `assessed`, `review`); **never exposes GPS coordinates or report text** |
| `GET /api/reports/{event_id}` (`?disaster_id=...`) / `GET /api/disasters/{disaster_id}/reports/{event_id}` | Bearer JWT ONLY (`coordinator` or report author) | Returns full `ReportDetailView` including `location` (`location_status: "reported" | "unavailable"`). Returns `404 not_found` for unauthorized callers to prevent `event_id` enumeration |

---

## 4. Coordinator Dashboard, Lists & Reconciliation

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `GET /api/dashboard` (`?disaster_id=...&limit=25&offset=0&since=...`) | Coordinator JWT | Single-transaction snapshot returning `counts`, `jobs`, `hazards`, `signatures`, `assignments`, `reports` (with geo), `incidents` (with derived geo centroid & uncertainty), `demand`, `inventory`, `zones`, `tasks` (with `mission_status`), `deliveries`, `volunteers`, `responder_positions`, and `freshness` |
| `GET /api/incidents`, `GET /api/inventory`, `GET /api/zones` | Coordinator JWT | Paginated single-section views (`since` supported) |
| `GET /api/disasters/{disaster_id}/dashboard` | Public | Aggregate PII-free summary counts only (no query params, no coordinates, no citizen text) |
| `GET /api/disasters/{disaster_id}/reconciliation` | Coordinator JWT | Read-only consistency checker across FK, ledger, custody, routes, receipts, missions, and telemetry bounds |

---

## 5. Intelligence Assessment & Live Advisory Inspection

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `POST /api/intelligence/analyze` (`?disaster_id=...`) / `POST /api/disasters/{disaster_id}/intelligence/analyze` | Volunteer or Coordinator JWT | Synchronous read-only wrapper around Arpit's `intelligence.review_sos`; returns `advisory_only: true`, `persisted: false` (or `503 engine_unavailable` on engine failure/timeout) |
| `GET /api/disasters/{disaster_id}/incidents/{incident_id}/assessment` | Volunteer or Coordinator JWT | Persisted worker intelligence assessment separating `urgency_score`, `confidence_score`, `priority_score`, `people_estimate`, `stale`, and human override provenance |
| `POST /api/disasters/{disaster_id}/incidents/{incident_id}/override` | Coordinator JWT | Persists versioned human override without allowing old worker results to overwrite it |

---

## 6. Silent-Zone Investigation

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `PUT /api/disasters/{disaster_id}/zones/{zone_id}/telemetry` | Coordinator JWT | Records zone connectivity / vulnerability telemetry observation (`unknown` vs `confirmed_degraded`) |
| `GET /api/disasters/{disaster_id}/zones/assessments` | Volunteer or Coordinator JWT | Lists persisted silent-zone assessments with `outreach_candidate`, `confidence_score`, `freshness`, `recommended_action` |
| `POST /api/disasters/{disaster_id}/zones/assess` | Coordinator JWT | Executes Arpit's silent-zone assessment engine under fenced versioning |

---

## 7. Inventory & Lots

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `PUT /api/disasters/{disaster_id}/resources/{resource_id}/policy` | Coordinator JWT | Sets resource unit conversion/perishability policy |
| `POST /api/disasters/{disaster_id}/inventory` | Coordinator + `inventory_write` | Creates/restocks lot with FEFO `expires_at` and `suitability` (`suitable`, `quarantined`, `damaged`, `expired`) |
| `GET /api/disasters/{disaster_id}/inventory/{stock_id}` | Coordinator / Volunteer | Returns `on_hand`, `reserved`, `available`, lots, and ledger summary |
| `POST /api/disasters/{disaster_id}/inventory/{stock_id}/adjust` | Coordinator + `inventory_write` | Audited count/damage/expiry stock reconciliation |
| `POST /api/disasters/{disaster_id}/inventory/{stock_id}/transfer` | Coordinator + `inventory_write` | Atomic warehouse-to-warehouse transfer |
| `POST /api/disasters/{disaster_id}/inventory/{stock_id}/receive` | Coordinator + `inventory_write` | Legacy restock command endpoint |

---

## 8. Reservations & Allocations

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `GET /api/disasters/{disaster_id}/allocation-snapshot` | Coordinator JWT | Consistent snapshot of inventory, unmet needs, incidents, and silent zones for Arpit's engine |
| `POST /api/allocate` / `POST /api/disasters/{disaster_id}/allocations/propose` | Coordinator JWT | Persists `proposed` plan using Arpit's `Phase3Engine` without reserving stock |
| `POST /api/disasters/{disaster_id}/plans/{plan_id}/execute` | Coordinator + `inventory_write` | Stale-protected (`expected_plan_version`, incident/stock version) atomic reservation + assignment creation (`all_or_nothing` / `partial`) |
| `POST /api/disasters/{disaster_id}/allocations/reserve` | Coordinator + `inventory_write` | Direct atomic conditional reservation + assignment + `assignment_mission_states(status="assigned")` |
| `POST /api/disasters/{disaster_id}/plans/{plan_id}/approve` | Coordinator + `inventory_write` | Idempotent approval command |

---

## 9. Assignments, Custody & Responder Missions

### Custody Lifecycle (`assignment_states.lifecycle_status`)

- `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/pickup` (`reserved -> picked_up`, reduces warehouse `on_hand` & `reserved`, increases `in_transit_qty`)
- `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/dispatch` (`picked_up -> in_transit`, checks dispatch route gate)
- `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/deliver` / `/return` / `/cancel` / `/hold` / `/fail` / `/reconcile`
- `PUT /api/disasters/{disaster_id}/assignments/{assignment_id}/owner` (Coordinator reassign; atomically resets active mission owner to `"assigned"`)
- `GET /api/disasters/{disaster_id}/assignments/{assignment_id}` (Custody detail)

### Responder Mission Lifecycle (`assignment_mission_states.mission_status`)

| Method & Path | Auth | Transition & Guarantees |
| --- | --- | --- |
| `GET /api/missions` / `GET /api/disasters/{disaster_id}/missions` | Volunteer (own only) / Coordinator | Enriched missions with `incident_location`, `destination_location`, `route_status`, `mission_status`, `mission_version`, `items` |
| `GET /api/missions/{assignment_id}` / `GET /api/disasters/{disaster_id}/missions/{assignment_id}` | Assigned Volunteer (`404` to others) / Coordinator | Single mission detail (`409 assignment_reassigned` for prior owner on update) |
| `POST /api/assignments/{assignment_id}/acknowledge` / `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/acknowledge` | Assigned Volunteer / Coordinator | `assigned -> acknowledged`. Idempotent by `request_id`; does **NOT** trigger inventory pickup |
| `POST /api/assignments/{assignment_id}/mission-status` / `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/mission-status` | Assigned Volunteer / Coordinator | `acknowledged -> en_route` (enforces hazard/route gate if graph/route exists), `en_route -> arrived` (does **NOT** trigger delivery confirmation) |

---

## 10. Road Network, Polylines, Hazards & Safe Routing

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `PUT /api/disasters/{disaster_id}/roads/nodes/{node_id}` | Coordinator JWT | Upserts geo-located node (`location: {latitude, longitude, source}`) |
| `PUT /api/disasters/{disaster_id}/roads/edges/{road_id}` | Coordinator JWT | Upserts road edge + optional `polyline` vertices, `way_id`, `road_name` in `road_edge_geometries` |
| `GET /api/disasters/{disaster_id}/roads/graph` | Volunteer / Coordinator | Returns nodes & edges with `way_id`, `road_name`, `polyline`, and `geometry_status: "polyline" | "straight_endpoints"` |
| `GET /api/roads/nearest` / `GET /api/disasters/{disaster_id}/roads/nearest` | Volunteer / Coordinator | Haversine nearest geo-located road nodes within `max_distance_m`; returns `matched: false` cleanly if none nearby |
| `POST /api/hazards` / `POST /api/disasters/{disaster_id}/hazards/observations` | Citizen / Volunteer / Coordinator | Records hazard observation (`unverified` or `temporarily_restricted` for life-threatening types; conflicts move to `under_review`) |
| `POST /api/disasters/{disaster_id}/hazards/{hazard_id}/decision` | Coordinator JWT | Authoritative decision (`confirmed_blocked`, `confirmed_restricted`, `cleared`, `stale_unknown`); bumps `hazard_version` and marks affected routes `stale` |
| `GET /api/hazards` / `GET /api/disasters/{disaster_id}/hazards` | Volunteer / Coordinator | Lists hazard observations & authoritative states |
| `PUT /api/disasters/{disaster_id}/assignments/{assignment_id}/route-target` | Coordinator JWT | Sets `from_node_id`, `to_node_id`, `transport_mode`, `vehicle_mass_kg` (`expected_version` checks `assignment.version`) |
| `POST /api/routes` / `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/route/calculate` | Volunteer / Coordinator | Executes Arpit's NetworkX router; stitches stored edge `polyline` vertices in traversal direction; returns `status: "no_feasible_route"` cleanly when blocked/disconnected |
| `GET /api/routes/{assignment_id}` / `GET /api/disasters/{disaster_id}/assignments/{assignment_id}/route` | Assigned Volunteer / Coordinator | Returns current/stale/invalidated route with freshness (`fresh`, `aging`, `stale`, `unknown`) |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/route/ack` | Assigned Volunteer / Coordinator | Records volunteer hazard/route change acknowledgement |

---

## 11 & 12. Delivery Lifecycle & Ed25519 Cryptographic Receipts

| Method & Path | Auth | Behaviour |
| --- | --- | --- |
| `POST /api/deliveries` / `POST /api/disasters/{disaster_id}/deliveries` | Assigned Volunteer / Coordinator | Idempotent delivery confirmation against `in_transit_qty`, creates `receipt_signing_jobs`, never double-deducts warehouse stock |
| `POST /api/disasters/{disaster_id}/delivery-observations` | Volunteer / Coordinator | Queues unvalidated observation without touching inventory or demand |
| `POST /api/disasters/{disaster_id}/delivery-observations/{event_id}/review` | Coordinator JWT | Reviews/promotes physical confirmation or rejects |
| `POST /api/disasters/{disaster_id}/delivery-observations/{event_id}/confirm` | Coordinator JWT | Converts validated observation into confirmed delivery |
| `GET /api/disasters/{disaster_id}/deliveries/{delivery_id}` | Assigned Volunteer / Coordinator | Delivery + custody + `evidence_status` + `signature_status` + signed `receipt` |
| `POST /api/disasters/{disaster_id}/deliveries/{delivery_id}/correct` | Coordinator JWT | Append-only reversal / replacement delivery + superseding receipt |
| `POST /api/disasters/{disaster_id}/receipts/process` | Coordinator JWT | Runs synchronous receipt-signing step |
| `GET /api/disasters/{disaster_id}/receipts/{receipt_id}` | Assigned Volunteer / Coordinator | Fetch canonical receipt + `signature_b64` |
| `POST /api/receipts/verify` | Public (Read-only) | Verifies RFC 8785 canonical payload against domain-prefixed `Ed25519` signature + trusted key registry (`valid_active`, `valid_retired`, `revoked_untrusted`, `unknown_issuer`, `invalid_signature`) |
| `GET /api/disasters/{disaster_id}/keys` / `/rotate` / `/{key_id}/revoke` | Public `GET`; Admin `POST` | Public key registry and key lifecycle management |

---

## 13 & 14. Responder Availability & Foreground Telemetry

See detailed rules in [RESPONDER_TELEMETRY_SPEC.md](./RESPONDER_TELEMETRY_SPEC.md).

- `GET /api/responders/me/profile` / `GET /api/disasters/{disaster_id}/responders/me/profile` (`volunteer`/`coordinator`)
- `PUT /api/responders/me/availability` / `PUT /api/disasters/{disaster_id}/responders/me/availability` (`available | on_mission | off_duty`, idempotent)
- `POST /api/responders/me/location-sharing/start` / `POST /api/disasters/{disaster_id}/responders/me/location-sharing/start`
- `POST /api/responders/me/location-sharing/stop` / `POST /api/disasters/{disaster_id}/responders/me/location-sharing/stop` (`clear_latest: false | true`, monotonic `sharing_stopped_at`)
- `POST /api/responders/telemetry` / `POST /api/disasters/{disaster_id}/responders/telemetry` (or batch item `"event_type": "telemetry"` in `POST /api/sync`)
- `GET /api/responders/positions` / `GET /api/disasters/{disaster_id}/responders/positions` (**Coordinator-only**: `fresh <= 120s`, `stale 120–300s`, `last_known > 300s`, `sharing_stopped`, `unavailable`)

### Telemetry Request Example (`POST /api/disasters/{disaster_id}/responders/telemetry`)

```json
{
  "schema_version": 1,
  "event_id": "a72a76ef-a29f-4e6a-a7a0-41b3edaa2101",
  "assignment_id": "58b35eab-a22f-411b-961d-5515b03353a6",
  "latitude": 12.915,
  "longitude": 77.568,
  "accuracy_m": 6.0,
  "observed_at": "2026-12-14T10:20:00+00:00",
  "sharing_active": true
}
```

### Telemetry Response (`200 OK`)

```json
{
  "schema_version": 1,
  "disaster_id": "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001",
  "user_id": "2e0848b1-643d-405d-8e5f-4e377ced5111",
  "event_id": "a72a76ef-a29f-4e6a-a7a0-41b3edaa2101",
  "assignment_id": "58b35eab-a22f-411b-961d-5515b03353a6",
  "status": "accepted",
  "accepted_as_latest": true,
  "rejection_reason": null,
  "sharing_status": "active",
  "position_status": "fresh",
  "observed_at": "2026-12-14T10:20:00+00:00",
  "received_at": "2026-12-14T10:20:01.042100+00:00"
}
```

---

## 15. Live Custom Scenario Simulation Sandbox

See detailed schema in [LIVE_SIMULATION_API.md](./LIVE_SIMULATION_API.md).

- `POST /api/simulation/run` (`?disaster_id=...`) / `POST /api/disasters/{disaster_id}/simulation/run` (Coordinator-only; executes `decision_engine.orchestrator.run_live_simulation` cleanly without DB mutations).

---

## 16. Honest Unsupported Items & Deferrals

- **Optional P2 Evidence Upload (`Phase H14`)**: Binary voice/photo attachments remain out of `v1.2.0` scope (deferred to preserve core transactional stability before deadline); delivery records continue capturing text/UUID recipient/camp confirmation metadata without requiring photos or smartphones from recipients.
- **Physical Android Handset Live Verification**: REST API contracts, guest privacy boundaries, sync batch idempotency, citizen GPS persistence, and responder foreground telemetry are executable-tested against isolated SQLite + FastAPI `TestClient`; physical handset GPS UI verification rests on Arpit's Android build pointed at the running local backend.
