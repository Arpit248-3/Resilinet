# Shared contract freeze, v1

No existing clients, signatures, algorithms or schemas were present. This is a proposed joint baseline. Confirm against Arpit's first branch before adoption. Add optional fields only by agreement and test consumers before changing validation. Breaking changes need parallel versions and migration. Implemented routes are enumerated in [status](IMPLEMENTATION_STATUS.md). All other records below are specifications for later stages.

## Common vocabulary

JSON objects use snake_case, schema_version integer 1, disaster_id UUID (in the path for HTTP writes). All identifiers ending in _id, including key_id, are UUID strings. Clients generate stable event_id values before offline enqueue. Do not use an ID as a credential. A trailing ? here means nullable. Client times use YYYY-MM-DDTHH:MM:SS, optional 1–6 fractional digits, and Z or a signed HH:MM offset. Server timestamps are UTC. Version counters are positive integers, expected_version 0 indicates initial creation. Compare all input versions again at execution. Units are integer base units per resource (piece, mL, g). Score values are finite. Priority [0,100] measures urgency. Confidence [0,1] measures strength of evidence. Unknown values are null, never inferred zero.

## Security update for API 1.1.0

Payloads keep schema_version 1. OpenAPI is generated at /openapi.json. There are 22 paths. No React, IndexedDB or teammate branch was available to run. The previous demo bearer was unbounded and is intentionally rejected. Keep the Authorization header format and replace its value with the login result. See [permission rules and data handling](SECURITY.md).

### Account sessions

- POST /api/auth/login with username and password returns access_token, token_type bearer and expires_at. Usernames are 3–64 lowercase ASCII letters, digits, dots, underscores or hyphens, starting with a letter or digit. Use Authorization: Bearer followed by the access_token, never a password or an old demo token. No auth cookies or refresh token.
- POST /api/auth/logout with bearer revokes this session and returns 204. PUT /api/auth/password with schema_version, current_password and new_password returns 204 and revokes all sessions. Reauthenticate. GET /api/me/operations returns up to 100 active memberships with schema_version, disaster_id, role and inventory_write. Never infer permission from cached state.
- The following paths are relative to /api/disasters/{disaster_id}. Authenticated writes require active membership. The public dashboard, guest SOS and guest status capability are the only disaster-scoped exceptions.

### SOS and guest status

For offline-first private tracking, generate 32 bytes using Web Crypto getRandomValues, encode as 64 lowercase hex characters and protect them separately from the queued SOS. Supply X-Report-Capability on the initial guest POST and each identical retry. The server stores a scoped hash. If the initial request omits this header, the server generates a capability_token and returns it once, only on the first committed acceptance. Save it securely. Losing that first response without a pre-generated secret precludes private tracking or authenticated replay. Do not invent a replacement event ID to work around a conflict. Preserve the queue item for review. Never put these values in URLs.

For guests, omit Authorization entirely. A bad or expired bearer is rejected even on an otherwise public SOS submission. Do not send the guest secret together with a bearer. Optional X-Client-Id is a random installation UUID for throttling. It conveys no authorization. GET /reports/{event_id}/status accepts the report-specific capability or the original account's valid bearer. The response contains schema_version, event_id and status received, processing, assessed or review. No text, contact details, scores or coordinates are exposed.

### Original endpoints

- POST /api/disasters/{disaster_id}/sos with an optional bearer credential. Body contains schema_version, event_id, text (1–4096 characters), captured_at, optional occurred_at?, affected_people? (0–10000000) and location?. Location has latitude? [-90,90] and longitude? [-180,180] in decimal degrees together, accuracy_m? [0,1000000], source (gps, manual, network, unknown), captured_at? and landmark? (1–256 characters). Unknown location is valid. Location fields are optional, source defaults to unknown. A single event per request, 32 KiB body limit by default. Whitespace-only text, extra fields and unsupported versions fail validation.
- Acknowledgement has schema_version, disaster_id, event_id, job_id, received_at, clock_suspect and status accepted or duplicate. 202 and 200 both follow commit. A guest may also receive the one-time capability_token described above. Replay the same event with the same credentials after timeout. Changed inputs conflict.
- PUT /api/disasters/{disaster_id}/reports/{event_id}/incident takes schema_version, change_id, expected_version, incident_id? and create_incident (default false). An operator can explicitly create a group, attach to an existing group or unlink using null. Response has schema_version, event_id, incident_id?, version and change_id. Grouping starts at version 0. Repeating change_id recovers its historical result. Never sum affected_people across reports.
- Public health /api/health and /api/health/ready return status (ready, degraded, unavailable), ready boolean, database (ready, unavailable, schema_missing), intelligence, routing and signing (ready or degraded). /api/health/live returns status alive. Optional failures allow intake. Database or schema failure returns 503.
- Errors use {schema_version, error: {code, message, correlation_id}}. Correlation IDs are server UUIDs. 400 https_required, 401 unauthorized, 403 forbidden, 404 not_found, 405 method_not_allowed, 409 conflict or stale_version, 413 body_too_large, 422 invalid_request (including unsupported schema), 429 rate_limited, 503 database_busy or database_unavailable, 504 request_timeout, 500 internal_error. Retry transient failures with identical IDs and bounded jitter.

### Scoped records and operations

| Method and relative path | Request and result |
| --- | --- |
| GET /dashboard | Public schema_version and open_incidents band suppressed, 10-49, 50-99 or 100+. No filter parameters |
| GET /records/{kind} and /records/{kind}/{object_id} | Typed restricted lists or detail. List accepts limit 1–50 and offset 0–100000. No raw citizen data. Kinds are incidents, hazards, warehouses, inventory, plans, assignments, routes, deliveries, receipts, reviews, audit and members |
| POST /assignments/lookup | schema_version and assignment_ids (1–50 UUIDs). Unauthorized IDs fail the entire request |
| POST /users | Administrator provides schema_version, username and password (15–256 characters). New account starts as citizen. No role, ID or verification flag accepted |
| PUT /members/{user_id} | Command plus role (citizen, volunteer, coordinator or administrator), active and optional inventory_write (default false, coordinator only). The path identifies the subject. Only a different scoped administrator may change it |
| POST /inventory/{stock_id}/receive | Command plus quantity in the resource base unit, integer 1–1000000000. Explicit inventory_write required |
| POST /plans/{plan_id}/approve | Command only. Coordinator approval checks current stored proposal, expiry, incident and stock versions, quantities and units. Approval does not reserve or issue stock |
| PUT /assignments/{assignment_id}/owner | Command plus volunteer_id. Only an active volunteer in the same operation may be assigned |

A command includes schema_version, request_id and expected_version. Reuse the same request_id and body for a retry. Replays are bound to operation, actor, action, target and content. Provisioning and commands return schema_version, entity_id and version. Membership changes revoke all sessions of the affected account. Consult OpenAPI for each redacted record schema. No protected export API is implemented.

### Offline evidence

1. Capture an observation with schema_version, event_id, assignment_id, expected_version, captured_at, optional location and 1–50 items containing resource_id, positive integer quantity and unit. Keep the original locally under its account and disaster until a durable acknowledgement. Never store bearer credentials with it.
2. On reconnect require a valid session and POST /delivery-observations. A 401 requires reauthentication. Keep pending data on 403, 404 or 409 for assistance or reconciliation. For 429 honor Retry-After (60 seconds), then jitter retries. Preserve the same IDs on 503, 504 or lost responses. Never silently downgrade a delivery to a guest submission.
3. A dispatched owner with a matching assignment version receives 202 submitted. A matching historical owner after reassignment, or a current owner with stale task state, receives 202 needs_review. Unknown former ownership requires coordinator assistance. Both responses include schema_version and event_id. Replays can report a later review decision.
4. If login or ownership cannot be recovered, securely hand the queued original to an authorized coordinator. POST /delivery-observations/recover accepts schema_version, observation and reason lost_access, assignment_changed or damaged_device. It records the coordinator as submitter and always requires independent review. No unauthenticated upload.
5. Read /records/reviews and its event detail as coordinator. PUT /delivery-observations/{event_id}/review accepts schema_version, decision and reason. A different coordinator may mark verified_evidence with field_records or coordinator_witness, or rejected with insufficient_evidence or conflicting_records. Decisions are immutable. Neither receipt, review nor recovery confirms physical delivery, signs anything or automatically changes inventory.

## Engine boundary

No teammate implementation or confirmed callable name was found, including for routing. Proposed inputs and outputs below use the common envelope. Adapters must run without side effects. They receive no database session. An imported Python adapter is trusted code and is not sandboxed. A missing adapter is degraded. Test fixtures supply explicit outputs only.

| Proposed call | Input | Result |
| --- | --- | --- |
| analyze_sos | AnalysisInput containing event (SOS), disaster_id and input_version | category (1–64 chars), summary (1–1024 chars) |
| assess_evidence | AnalysisInput, Finding | confidence?, evidence_codes (list of strings) |
| calculate_priority | AnalysisInput, Finding, Evidence | priority?, reason_codes (list of strings) |
| detect_silent_zones | zones, window_start, window_end, observations | list of zone_id, observed_at, report_count (integer >=0), state (unknown, silent, reporting), confidence? |
| recommend_allocations | inventory snapshots, incident versions, resource needs | allocation plans |
| routing (name TBD) | origin, destination (locations), graph_version, hazard_version | route result |

The worker invokes one synchronous callable (AnalysisInput) -> Assessment. The optional backend.advisory.IntelligenceAdapter composes the first three calls. Finding, Evidence and Urgency each require schema_version 1. The single-report interface provides no inferred incident or external evidence. Empty evidence must permit unknown confidence. This adapter persists the final assessment only. Retention of separate engine explanations and cross-report context needs a jointly agreed extension.

ZoneObservation, StockSnapshot, Recommendation and RouteResult are validation models exercised by synthetic fixtures. They do not call the remaining engines. Allocation outputs must be proposed, with 1–500 positive-quantity items. Feasible route geometry needs at least two points with coordinates. Unknown, stale and blocked outputs have an empty path. Successful validation cannot establish current stock or safe passage.

The processing adapter returns one assessment per input with schema_version, category, summary, confidence? and priority?. Persist provenance (event_id, input_version, job_id, processed_at). Incident history adds incident_id and version. The immutable input reference is the scoped event plus input_version (one more than grouping version). Group changes invalidate applicability. Never auto-create an incident from model output.

## Subsequent integrations and extended records

- Correction is a fresh SOS with corrects_event_id and expected_version. Preserve both, require actor authority, reject missing targets or stale versions. Batch sync uses batch_id and events (1–50). Return results in input order with event_id, status (accepted, duplicate, conflict, rejected, retry), received_at?, job_id? and error_code?. Remove only committed acknowledgements from the queue.
- Inventory snapshot contains warehouse_id, resource_id, unit, on_hand, reserved, available (on_hand minus reserved, all >=0), version and updated_at. Allocation plan contains plan_id, version, state (proposed, approved, rejected, executed, cancelled), expires_at and items with incident_id, incident_version, warehouse_id, resource_id, stock_version, quantity (>0) and unit.
- Hazard observation contains event_id, hazard_id, captured_at, location, state (unknown, blocked, restricted, clear) and source. Operational hazard adds version and updated_at. Route contains route_id, assignment_id, version, graph_version, hazard_version, status (unknown, blocked, feasible, stale), path (ordered location array), distance_m? and duration_s? (>=0). Unknown or blocked means no usable path. Recheck versions before dispatch.
- Delivery event contains event_id, assignment_id, expected_version, captured_at, location?, items (resource_id, quantity >0, unit) and state (observed, validated, rejected). Validation issues delivery_id independently. Receipt contains receipt_id, delivery_id, key_id, issued_at, algorithm Ed25519, payload_b64 and signature_b64 (64 bytes decoded). Sign exact versioned UTF-8 payload bytes binding operation, IDs, items and time. Finalize canonicalization and cross-language vectors before use. Verify trust and payload separately from proof of delivery.
- A future restricted dashboard may return as_of, version, incidents (incident_id, version, state open or closed, priority?, confidence?), zones, inventory, assignments (assignment_id, version, state planned, dispatched, completed or cancelled) and degraded_components (string list). Restrict by operation and role. Exclude raw medical text and credentials.

## Wire example

Use this synthetic shape with a fresh client-generated event_id per new observation. Reuse the exact event on retry. Keep the optional guest secret separate from the stored observation.

```json
{
  "schema_version": 1,
  "event_id": "00000000-0000-4000-8000-000000000001",
  "text": "Exercise report",
  "captured_at": "2026-12-14T03:00:00+05:30",
  "location": {"source": "manual", "landmark": "Exercise checkpoint"}
}
```

GET /openapi.json is the executable HTTP schema. See tests/test_api.py, tests/test_advisory.py and tests/test_live.py. No upstream schema was modified. Any existing teammate field names, ranges or route signatures remain unknown pending integration.
