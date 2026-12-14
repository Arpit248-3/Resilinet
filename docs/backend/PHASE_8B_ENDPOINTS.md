# ResiliNet Phase 8B Backend Endpoints & Integration Contract

Branch `feat/backend-final` uses schema version 1. See the [full path and field index](PHASE_8B_FIELDS.md) and [verification record](PHASE_8B_STATUS.md).

The `/api/*` and `/api/disasters/{disaster_id}/*` operational API connects Arpit's Phase 8A intelligence improvements (`intelligence/interfaces.py::StructuredLocation`, `sos-en-v2`), authorized report previews, responder telemetry/missions, live AI/simulation, geographic routing, and subsystem health/readiness probes.

---

## 1. Authorized Coordinator Report Preview (`GET /api/dashboard` & `GET /api/disasters/{disaster_id}/reports/{event_id}`)

### Privacy & Trust Boundaries

- **Available to Arpit on feat/backend-final.** For current assessments read `GET /api/dashboard?disaster_id={uuid}` with a coordinator bearer token. Paginate with limit and offset. Preserve null flags until assessment is available. Preview categories and review phrases come from fixed vocabularies. Only configured civic labels in `backend/privacy.py` may appear as landmarks. Unrecognized labels stay private. Display device location and described site separately. GPS accuracy conveys measurement uncertainty only.
- **Dashboard report preview (`GET /api/dashboard?disaster_id={disaster_id}` -> `reports[]`)**:
  - Requires active `"coordinator"` role scoped to `disaster_id` (`401` unauthenticated, `403` citizen/volunteer/other-disaster).
  - Uses an explicit allowlist projection (`backend/dashboard.py::Report` + `backend/privacy.py::build_report_preview`).
  - **Never exposes**: raw `original_json`, raw citizen `text`, precise report GPS `latitude`/`longitude`/`accuracy_m`, phone numbers, email addresses, secret tokens, clinical diagnosis/PII markers, or internal debugging errors.
  - **Landmark privacy (`sanitize_landmark`)**: civic landmarks (`"Willow Bend"`, `"North School"`, `"Canal Bridge"`) pass through; private residence / house number / phone / coordinate landmarks (`"Flat 204, Sharma Residence, 42 Oak St"`, `"House 12..."`) are withheld (`null`).
  - **Assessment honesty**: distinguishes `assessment_status` in `{"pending", "failed", "available", "unavailable"}` and joins ONLY `report_intelligence` rows matching the latest job (`max(input_version)`) with `status = 'active'` (never leaking superseded assessments). When pending or failed, `summary`, `needs`, `categories`, `requires_review`, and `emergency_review` remain `null` (never coerced to `false`).
  - **Guest privacy preserved**: `GET /api/disasters/{disaster_id}/reports/{event_id}/status` with `X-Report-Capability` exposes status enums only (zero `summary`, `needs`, `landmark`, `text`, or coordinates).
- **Operational detail (`GET /api/disasters/{disaster_id}/reports/{event_id}` and `/api/reports/{event_id}?disaster_id=...`)**:
  - Authorized ONLY for the report owner or an active disaster `"coordinator"` (`404` otherwise, no enumeration).
  - Exposes structured citizen `location` (`ReportLocationView`) when needed operationally; when called by `"coordinator"`, additionally populates allowlisted `assessment_status`, sanitized `summary`, `needs`, `categories`, `requires_review`, `emergency_review`, `review_reasons`, `zone_name`, and `assessed_location_status`.

### Dashboard `Report` Projection Fields

| Field | Type | Source / Meaning |
| --- | --- | --- |
| `event_id` | `UUID` | Client-stable event identifier |
| `link_version` | `int` | Current report-to-incident grouping version (`0` unlinked) |
| `incident_id` | `UUID \| null` | Linked incident ID or `null` |
| `received_at` | `AwareDatetime` | Server UTC receipt timestamp |
| `late` | `bool` | Clock skew / delayed arrival indicator |
| `processing` | `str` | Latest job status (`pending`, `processing`, `retryable_failure`, `manual_review`, `completed`) |
| `assessment_status` | `"pending" \| "failed" \| "available" \| "unavailable"` | Assessment lifecycle state |
| `urgency_score` | `float \| null` | Interval `[0, 1]` from active assessment |
| `confidence_score` | `float \| null` | Interval `[0, 1]` from active evidence fusion |
| `summary` | `str \| null` | Sanitized structured summary (`Needs: ...; Estimated people: ...`) when `available` |
| `needs` | `str[] \| null` | Allowlisted extracted needs (`rescue`, `medical`, `water`, `food`, `shelter`, `unknown`) |
| `categories` | `str[] \| null` | Allowlisted extracted emergency categories |
| `requires_review` | `bool \| null` | `null` when assessment incomplete; active flag when `available` |
| `emergency_review` | `bool \| null` | `null` when assessment incomplete (never falsely `false`) |
| `review_reasons` | `str[] \| null` | Sanitized human review triggers |
| `zone_id` | `UUID \| null` | Explicit SOS zone or linked incident zone |
| `zone_name` | `str \| null` | Coarse zone display name |
| `landmark` | `str \| null` | Sanitized civic landmark (`null` if private residence/PII) |
| `location_status` | `str` | Intelligence location classification (`unknown`, `text_reported`, `device_gps_only`, `structured_landmark`, `reported_and_device_location`) when assessed; fallback `reported`/`structured_landmark`/`unavailable` while pending |

### Example `GET /api/dashboard?disaster_id=...` Response (`reports[0]` excerpt)

```json
{
  "event_id": "4c92c1b0-42b0-4f7c-8d19-28b5b6b0e123",
  "link_version": 0,
  "incident_id": null,
  "received_at": "2026-12-14T10:40:13.471140Z",
  "late": false,
  "processing": "completed",
  "assessment_status": "available",
  "urgency_score": 0.9,
  "confidence_score": 0.62,
  "summary": "Needs: rescue, water; Estimated people: 4; Emergency review flagged",
  "needs": ["rescue", "water"],
  "categories": ["flood", "rescue", "water"],
  "requires_review": true,
  "emergency_review": true,
  "review_reasons": [
    "High urgency cue requires human verification",
    "Device location and reported site unverified. Verify the site."
  ],
  "zone_id": "9f6b8e0d-3a6a-4f3c-9d9c-000000000101",
  "zone_name": "Willow Bend",
  "landmark": "Canal Bridge",
  "location_status": "reported_and_device_location"
}
```

---

## 2. Live Arbitrary SOS Analysis (`POST /api/disasters/{disaster_id}/intelligence/analyze` & `/api/intelligence/analyze`)

- **Role:** `volunteer` or `coordinator` (`403` for `citizen`).
- **Behavior:** Read-only (`advisory_only: true`, `persisted: false`). Maps optional `location: Location | null` into `intelligence.interfaces.StructuredLocation` via `backend/engine_adapter.py::build_structured_location` and calls `intelligence.review_sos`.
- **Example Request:**

```json
{
  "schema_version": 1,
  "text": "Drinking water is exhausted.",
  "locale": "en-IN",
  "location": {
    "latitude": 12.9125,
    "longitude": 77.5082,
    "accuracy_m": 14.0,
    "source": "gps"
  }
}
```

- **Key Response Additions (Phase 8B M1):** `location_status` (`"device_gps_only"`), `device_location_present` (`true`), `reported_incident_location_present` (`false`), `verified_location` (`false`).

---

## 3. Using the operational API

All routes below are implemented on `feat/backend-final` at revision `0010`. [The generated field index](PHASE_8B_FIELDS.md) lists the full paths, query parameters, request and response models, optional properties, nullability and enums from the 129-path FastAPI service. Inspect the running schema at `GET /openapi.json`. The frozen prototype YAML and `/api/v1` client remain separate. There are no proposed endpoints in these tables.

Use `POST /api/auth/login` with `{"username":"demo","password":"<private exercise password>"}` in demo mode. Keep the returned `access_token` in memory. Use `Authorization: Bearer <access_token>` except for public health and the guest capability flow. The token determines the actor. A user must hold an active grant in the selected disaster.

**Reading the examples** — Prefix scoped paths with `/api/disasters/{disaster_id}`. Substitute UUIDs for `A` (assignment), `P` (plan), `V` (volunteer), `E` (event), `H` (hazard), `R` (route or road as named in the request), `S` (run), `L` (delivery), `W` (warehouse), `B` (resource), `N` and `T` (nodes). `t` means an RFC 3339 timestamp. Each row is a separate request. JSON responses are illustrative excerpts of HTTP 200 bodies. Use the linked field index to deserialize the entire result.

| Prefix | Example JSON to merge with the request fragment |
|---|---|
| `J` | `{"schema_version":1}` |
| `Q` | `{"schema_version":1,"request_id":"190dc596-2cc0-4288-8fba-43bc11020f52"}` |
| `Q2` | `{"schema_version":1,"request_id":"190dc596-2cc0-4288-8fba-43bc11020f52","expected_version":2}`. Replace 2 with the indicated current version. |
| `F` | `{"schema_version":1,"event_id":"db4c500c-b010-4ab7-80a6-d01b3bd49dd5"}` |

Generate fresh UUIDs per change. Retry `Q` with exactly the same actor, operation, ID and body. A replay may return the original snapshot. Refresh the entity after retry. `F` identifies a field observation, including across offline retries. `J` alone carries no command key. GET requests have no body or version precondition. Use response versions from the affected entity. Never advance versions locally. All scoped routes support the common error envelope `{"schema_version":1,"error":{"code":"stale_version","message":"Stale version","correlation_id":"<uuid>"}}`.

Handle `401` expired or missing authentication, `403` insufficient role or scope, `404` absent or concealed resource, `409 conflict`, `409 stale_version`, `409 invalid_transition`, `413` oversized input, `422 invalid_request`, `429` throttling, `503 database_busy`, `503 database_unavailable`, `503 engine_unavailable` and `504 request_timeout`. Honor `Retry-After`, refetch on conflicts and preserve uncertain command IDs. No fabricated success or replacement route on errors.

| Preview and advice | Permission and example request | Successful response excerpt |
|---|---|---|
| `GET /api/dashboard?disaster_id={disaster_id}&limit=25&offset=0` | Coordinator, optional `since` | `{"reports":[{"assessment_status":"pending","summary":null,"requires_review":null}]}` |
| `GET /reports/{E}` | Owner or coordinator | `{"event_id":"E","location_status":"reported"}`. Private operational detail includes text and may include precise coordinates. |
| `GET /reports/{E}/status?details=true` | Owner or unexpired `X-Report-Capability` alone | `{"event_id":"E","status":"assessed","processing_status":"completed"}` |
| `POST /intelligence/analyze` | Volunteer or coordinator, `J + {"text":"Need water","locale":"en-IN"}` | `{"advisory_only":true,"persisted":false,"verified_location":false}` |

### Responder position and availability

Self means the authenticated volunteer or coordinator. The coordinator reads other responders only via scoped positions. Set availability explicitly, start sharing with consent and retain the returned server epoch. Restart sharing after a device change or sequence reset. A newer start takes over. Stop locally even when offline. Send the stop command on reconnection. No background tracking is implied.

| Scoped method and path | Permission and example request | Successful response excerpt |
|---|---|---|
| `GET /responders/me/profile` | Self | `{"availability":"unknown","sharing_status":"unavailable","sharing_seq":0}` |
| `PUT /responders/me/availability` | Self, `Q + {"availability":"available","transport_mode":"car","expected_version":1}` | `{"availability":"available","version":2}` |
| `POST /responders/me/heartbeat` | Self, `Q + {"transport_mode":"car","observed_at":"t"}` | `{"last_heartbeat_at":"t","transport_mode":"car"}` |
| `POST /responders/me/location-sharing/start` | Self, `Q` | `{"sharing_status":"active","sharing_seq":1}` |
| `POST /responders/telemetry` | Self, `F + {"assignment_id":"A","latitude":12.91,"longitude":77.55,"accuracy_m":8,"observed_at":"t","location_source":"gps","sharing_seq":1,"client_seq":7}` | `{"status":"accepted","accepted_as_latest":true,"position_status":"fresh"}` |
| `POST /responders/me/location-sharing/stop` | Self, `Q + {"clear_latest":true}` | `{"sharing_status":"stopped","latest_latitude":null}` |
| `GET /responders/positions?volunteer_id={V}&include_stopped=true` | Coordinator | `{"positions":[{"user_id":"V","position_status":"last_known","age_seconds":450}]}` |

Within one epoch send increasing `client_seq` with `sharing_seq`. An older epoch, repeated sequence or sequence downgrade cannot replace a sequenced fix. Legacy clients without either field have only timestamp ordering within a session. Never interleave legacy and sequenced senders. Accepted offline envelopes may carry an ignored or stopped result. Handle `duplicate`, `ignored_stale`, `rejected_sharing_stopped`, `409 sharing_inactive` and `422 future_timestamp`. Recent coordinate history is limited to 50 per responder. The deduplication record survives trimming. Stopping without clearing can retain a historical fix.

Age uses the earlier observation and receipt time. Fresh lasts through 120 seconds, stale through 300, then last known. Also handle `unavailable` and `sharing_stopped`. Availability is `unknown` until declared or otherwise established. `available`, `on_mission` and `off_duty` are distinct from location freshness. Heartbeats provide no safety confirmation. A return of stock is a custody event. There is no separate live returning or distress flag.

### Mission creation, acceptance and custody

C means coordinator. I means coordinator with inventory write. V means the assigned volunteer. A proposal alone creates no reservation. Approval and execution are separate. Do not duplicate plan creation after an uncertain response. Check the existing `plan_id` first. The proposal returns `plan_id`, `items`, `version`, `status`, `stale`, `escalations` and `requires_medical_review`. Use the assignment IDs returned by execution.

| Scoped method and path | Permission and example request | Successful response excerpt |
|---|---|---|
| `POST /allocations/propose` | C, `J + {"plan_id":"P","warehouse_id":"W"}` | `{"plan_id":"P","version":1,"status":"proposed","stale":false}` |
| `POST /plans/{P}/approve` | C, `Q1` using plan version | `{"entity_id":"P","version":2}` |
| `POST /plans/{P}/execute` | I, `Q2 + {"volunteer_id":"V","policy":"all_or_nothing"}` | `{"status":"committed","assignment_ids":["A"]}` |
| `PUT /assignments/{A}/owner` | C, `Q1 + {"volunteer_id":"V"}` with replacement owner | `{"entity_id":"A","version":2}` |
| `GET /missions?mission_status=assigned` | V or C, optional `volunteer_id` | `{"missions":[{"assignment_id":"A","mission_status":"assigned"}]}` |
| `GET /missions/{A}` | V or C | `{"version":1,"mission_version":1,"incident_site_verified":false}` |
| `POST /assignments/{A}/acknowledge` | V, `Q1 + {"expected_mission_version":1}` | `{"mission_status":"acknowledged","lifecycle_status":"reserved"}` |
| `POST /assignments/{A}/decline` | V or C, `Q1 + {"reason":"Transport unavailable"}` | `{"extended_status":"declined","reassignment_required":true}` |
| `POST /assignments/{A}/mission-status` | V or C, `Q + {"status":"held","reason":"Road closed"}` | `{"extended_status":"held"}` |
| `GET /assignments/{A}` | V or C | `{"assignment_id":"A","version":1,"lifecycle_status":"reserved"}` |
| `POST /assignments/{A}/pickup` | V or C, `Q1` | `{"lifecycle_status":"picked_up","items":[{"in_transit_qty":40}]}` |
| `POST /assignments/{A}/dispatch` | V or C, `Q2 + {"require_verified_route":true}` | `{"lifecycle_status":"in_transit"}` |
| `POST /assignments/{A}/deliver` | V or C, `Q3 + {"items":[{"resource_id":"B","quantity":15,"unit":"piece"}]}` | `{"lifecycle_status":"partially_delivered"}` |
| `POST /assignments/{A}/return` | V or C, `Q3 + {"reason":"Return unopened packs"}` | `{"lifecycle_status":"returned"}` |
| `POST /assignments/{A}/hold` | I, `Q1 + {"reason":"Review stock"}` | `{"lifecycle_status":"held"}` |
| `POST /assignments/{A}/cancel` | I, `Q1 + {"reason":"Duplicate allocation"}` | `{"lifecycle_status":"cancelled"}` |
| `POST /assignments/{A}/fail` | I, `Q1 + {"reason":"Vehicle unavailable"}` | `{"lifecycle_status":"failed"}` |
| `POST /assignments/{A}/reconcile` | I, `Q4 + {"reason":"Reviewed loss","items":[{"resource_id":"B","lost_quantity":5,"unit":"piece"}]}` | `{"items":[{"reconciled_loss_qty":5}]}` |
| `POST /deliveries` | V or C, `F + {"assignment_id":"A","expected_version":3,"captured_at":"t","items":[{"resource_id":"B","quantity":15,"unit":"piece"}]}` | `{"status":"accepted","assignment_lifecycle_status":"partially_delivered","signature_status":"signature_pending"}` |
| `GET /deliveries/{L}` | V or C | `{"signature_status":"signed","receipt_id":"<receipt UUID>"}` |
| `POST /deliveries/{L}/correct` | C, `Q + {"expected_assignment_version":4,"action_kind":"reverse","reason":"Duplicate entry"}` | `{"record_status":"corrected"}` |

Send `expected_version` and `expected_mission_version` on acknowledge, decline and mission progress when known. They are optional for legacy clients. Assignment custody commands require the assignment version. Acknowledge acquires one active mission per responder per disaster. Multiple pending offers can coexist. Older pickup clients acquire acceptance in the pickup transaction. Handle `409 responder_off_duty`, `409 responder_already_on_mission`, `409 mission_inactive` and `409 custody_in_transit`.

Keep `mission_status`, `extended_status` and `lifecycle_status` separate. Progress commands are `en_route`, `arrived`, `held`, `resumed`, `aborted` and `reassignment_required`. Refresh after each change. Holds preserve active ownership. A decline retains the reservation for explicit reassignment or release. Reassignment with goods in transit requires reconciliation. Returns, partial deliveries and completion come from custody accounting. Use `/deliveries` for auditable delivery and its separate asynchronous receipt. Choose one delivery interface per handoff. A signature does not prove physical handoff.

### Geographic routing

Use graph coordinates in WGS84 degrees and distances in metres. Query a current authorized fix, depot or manually validated point. Inspect candidates and choose nodes explicitly. No automatic dispatch to reported device GPS. A report centroid is an estimate. The coordinator-selected destination may be a staging location. If status is `location_not_routable` or coordinates are missing, request human review. No external map lookup is required.

| Scoped method and path | Permission and example request | Successful response excerpt |
|---|---|---|
| `GET /roads/graph` | V or C | `{"graph_version":4,"hazard_version":1,"nodes":[{"node_id":"N"}],"edges":[]}` |
| `PUT /roads/nodes/{N}` | C, `Q0 + {"name":"Depot","kind":"depot","location":{"latitude":12.9,"longitude":77.5,"source":"manual"}}` | `{"entity_id":"N","version":1}` |
| `PUT /roads/edges/{R}` | C, `Q0 + {"source_node_id":"N","destination_node_id":"T","distance_m":500,"allowed_modes":["car"]}` | `{"entity_id":"R","version":1}` |
| `GET /roads/nearest?latitude=12.9&longitude=77.5&accuracy_m=12&max_distance_m=500&limit=3` | Volunteer or C | `{"status":"candidates","matched":true,"matches":[{"node_id":"N","distance_m":0}]}` |
| `PUT /assignments/{A}/route-target` | C, `Q1 + {"from_node_id":"N","to_node_id":"T","transport_mode":"car"}` | `{"status":"pending","route_id":null}` |
| `POST /assignments/{A}/route/calculate` | V or C, `Q + {"include_precautionary_blocks":true}` | `{"status":"feasible","route_id":"R","distance_m":500,"travel_time_s":null}` |
| `GET /assignments/{A}/route` | V or C | `{"status":"stale","requires_acknowledgement":true}` |
| `POST /assignments/{A}/route/ack` | V or C, `Q2 + {"route_id":"R"}` | `{"volunteer_ack_route_id":"R","requires_acknowledgement":false}` |
| `POST /hazards/observations` | Scoped citizen, volunteer or C, `F + {"road_id":"R","observed_at":"t","reported_severity":0.95,"hazard_type":"flooding","description":"Bridge submerged"}` | `{"hazard_id":"H","hazard_version":2}` |
| `POST /hazards/{H}/decision` | C, `Q1 + {"decision":"confirmed_blocked","effective_severity":0.95,"blocked_modes":["all"],"reason":"Bridge closure"}` | `{"operational_state":"confirmed_blocked","version":2}` |

Use graph entity versions for road edits (zero creates), hazard version for decisions and assignment version for target and acknowledgement. Calculation accepts an optional request UUID. Supply it for retried writes. `409 route_target_missing`, `graph_missing`, `route_stale`, `route_blocked_by_hazard` and `simulation_contamination_blocked` require fresh context. Include matching `simulation_mode` and `scenario_id` on exercise graph writes and observations.

The nearest query requires distance plus supplied accuracy within the radius. Its response includes `schema_version`, `disaster_id`, echoed `query`, `status`, `matched` and `matches` with ID, name, kind, zone, latitude, longitude and distance. The graph returns scope, graph and hazard versions, simulation flags, nodes and edges. Display `geometry` as ordered named latitude/longitude pairs. `straight_endpoints` is schematic, `unavailable_no_coordinates` has no street trace. Supplied edge shapes follow node order, within 15 m at the endpoints. `travel_time_s` is null without segment timing. Show `freshness_status`, `last_synced_at`, warnings and offline caveat. Treat `pending`, `stale` and `no_feasible_route` as unusable. Recalculate after a closure and acknowledge the current route ID before relying on it.

### Coordinator simulation

`POST /simulation/run` is read-only. Use `J + {"seed":1729,"capacity":80}` to receive `{"simulation_only":true,"persisted":false}` with engine output. Inject synthetic data only. A stateful exercise is available in development with the locked dev dependencies. A production start returns `403 simulation_disabled`. The two controls serve different purposes.

| Scoped method and path | Coordinator example request | Successful response excerpt |
|---|---|---|
| `POST /simulation/runs` | `Q + {"simulation_run_id":"S","spec":{"schema_version":1,"seed":1729,"capacity":80}}` | `{"status":"running","step_index":0,"max_steps":11}` |
| `GET /simulation/runs/{S}` | No body | `{"status":"running","seed":1729,"simulation_mode":true}` |
| `POST /simulation/runs/{S}/pause` | `Q` | `{"status":"paused","step_index":0}` |
| `POST /simulation/runs/{S}/resume` | `Q` | `{"status":"running","step_index":0}` |
| `POST /simulation/runs/{S}/step` | `Q + {"expected_step_index":0}` | `{"step_index":1,"current_stage":"sos_arrival"}` |
| `POST /simulation/runs/{S}/advance` | `Q + {"expected_step_index":1,"steps":10}` | `{"status":"completed","step_index":11,"current_stage":"dashboard_updated"}` |
| `POST /simulation/runs/{S}/reset` | `Q` | `{"status":"running","step_index":0,"step_history":[]}` |

Step and advance share one implementation. Always include the last observed index, even though the wire schema allows omission. A missing or mismatched index on a running run returns `409 stale_version`. A paused run returns `409 simulation_paused`. Retry the identical request after a lost response. Use a new request ID after reset. A busy engine can return `429` and an unavailable drill `503 simulation_unavailable`.

Start runs the configurable advisory engine plus a fixed Willow Bend workflow in a separate temporary database. A seed controls the exercise partial quantity. Other engine overrides affect forecast fields only. The server persists the synthetic spec, redacted results, cursor, history and deduplication data. `persisted_to_operational_db:false` means no synthetic domain rows enter operational stock, reports, missions or receipts. Stepping reveals committed results. It does not rerun inventory transactions. Reset rewinds only S. Temporary signing keys and passwords are discarded. The receipt summary is never an operational issuer. Show the server cursor, event IDs and `simulated_state`. Use the connected Operations screen for playback. The Simulation tab still supports recorded presets.

### Public health

All four GETs below take no body, query, token, idempotency key or version. Core health returns 503 when schema validation or a write reservation fails. Optional failures return 200 with `degraded`. Do not use degraded dependencies as a restart signal.

| Exact request | Successful response excerpt | Client use |
|---|---|---|
| `GET /api/health/live` | `{"status":"alive"}` | Process liveness, independent of database and engine |
| `GET /api/health` | `{"status":"ready","ready":true,"database":"ready"}` | Existing readiness client |
| `GET /api/health/ready` | `{"ready":true,"status":"degraded","signing":"degraded"}` | Durable core, including with an unprovisioned signer |
| `GET /api/health/dependencies` | `{"ready":true,"database_writable":true,"migration_head_match":true,"worker":"ready","receipt_worker":"ready","worker_queue":"idle","decision_engine":"ready","simulation":"ready"}` | Capability and queue detail |

Core signing checks provisioned scopes. Dependencies checks all active scopes. More than eight scopes report degraded to bound key reads. Engine checks use local imports. Simulation health indicates the advisory engine. Each continuous worker writes a heartbeat about every 10 seconds, considered recent for 45 seconds. `idle`, `active`, `backlogged` (over 100) and `unavailable` describe the analysis queue. Heartbeats and queue depth do not certify completion of a particular job. Use the receipt record to confirm signing.
