# Operational HTTP and engine contracts

## Phase 8B on `feat/backend-final`

Use the [current verification record](PHASE_8B_STATUS.md), [API guide](PHASE_8B_ENDPOINTS.md), [field index](PHASE_8B_FIELDS.md) and [Windows launcher](../WINDOWS_INTEGRATION_STARTUP.md). Revision `0010` has 80 application tables and 129 FastAPI paths. The sections below retain earlier integration history. Where startup, schema or endpoints differ, use these Phase 8B references.

Use the generated [/openapi.json](http://127.0.0.1:8000/openapi.json) for exact field definitions, unions and constraints. The integrated application serves 82 paths at API version 1.2.0. JSON payloads use integer `schema_version` 1 where specified. [Run the connected build](HANDOFF.md) before using these endpoints. The [reconciliation runbook](RECONCILIATION.md) covers review and corrections.

## Endpoint map

Short operations below use the required UUID query parameter `disaster_id` unless specified otherwise. The matching long form starts with `/api/disasters/{disaster_id}`. Aliases call the same endpoint handler. An actor needs an active session and a live scoped grant unless the operation explicitly permits guests. A volunteer can access only assigned tasks.

| Method and path | Caller and input | Success |
| --- | --- | --- |
| GET `/api/health`, `/api/health/ready`, `/api/health/live` | Public, no scope | `Health` or `{status: alive}` for liveness. Readiness can return 503. Prototype `GET /api/v1/health` preserves `getHealth` only. |
| POST `/api/sos` | Guest with optional capability or scoped member, `SOS` | `Ack`, 202 new or 200 replay |
| POST `/api/sync` | `Batch` carries its own disaster ID, 1–50 events. Guest secret per report or authenticated actor, field delivery needs authorization | 200 `SyncResponse`, inspect every `Result` before removing any pending item |
| GET `/api/incidents`, `/api/zones`, `/api/inventory` | Coordinator, `Filter` | Arrays of `Incident`, `Zone` or `Stock` from `backend/dashboard.py` |
| GET `/api/dashboard` | Coordinator, `Filter` | `Dashboard` with `as_of`, `mode`, `page`, aggregate counts, grouped jobs, assignments, hazards and signatures plus paged reports, incidents, demand, inventory, zones, tasks, deliveries and volunteers |
| POST `/api/allocate` | Coordinator, `ProposePlanRequest` | Proposed plan ID, version, status, items, stale flag, escalations and medical review flag. No reservation. |
| POST `/api/hazards` | Citizen, volunteer or coordinator, `HazardObservationRequest` | `HazardObservationResult`. Only a coordinator may decide a restriction. |
| GET `/api/hazards` | Volunteer or coordinator | Array of `HazardSummaryView` |
| POST `/api/routes` | Coordinator or assigned volunteer, `assignment_id` query and `RouteCalculateRequest` | `AssignmentRouteView`, including a possible `no_feasible_route` |
| GET `/api/routes/{assignment_id}` | Coordinator or assigned volunteer | `AssignmentRouteView`, 404 if absent |
| POST `/api/deliveries` | Assigned volunteer or coordinator with reason as required, `DeliveryConfirmRequest` | `DeliveryDetailView` separates custody, evidence and signature |
| POST `/api/receipts/verify` | Public, `VerifyReceiptRequest` contains receipt and signature, no scope query | `ReceiptVerifyResponse`. Inspect signature, issuer, record and evidence independently even on HTTP 200. |
| GET `/api/disasters/{disaster_id}/reconciliation` | Coordinator, path scope | `Report` with bounded findings and total |

`Filter` requires `disaster_id`. Optional `limit` defaults to 25 and accepts 1–50. `offset` defaults to zero and accepts 0–100000. Sort order is fixed, extra parameters fail validation. Each page has one SQLite read transaction. Totals span the entire operation. Later requests can observe new commits. There is no dashboard result cache. The desk stamps the last retrieval, labels offline data and requires online operations for shared stock. The long-form `/dashboard` remains a suppressed public band. Graph and hazard detail lists target small local exercises. Scaling those lists will require pagination.

Confirmed demand counts once per incident and resource. Dashboard `outstanding` deducts delivered units only. `uncommitted` also deducts reserved and in-transit units. The allocation snapshot's historical `outstanding_quantity` means uncommitted need. `fulfilled_quantity` excludes transit. High priority counts open, current assessments at least 0.8. Evidence confidence, urgency and priority use separate nullable ratios. The priority adapter divides a 0–100 engine score by 100. Estimated zone risk is a category, including `urgent`. Unknown people remain null. Stock availability excludes expired and unsuitable lots.

## Prototype boundary

Arpit's `contracts/openapi.yaml`, `contracts/events.py`, SQL design and Python interfaces remain separate prototype contracts. The original fixture console and simulation have no authority over the SQLite ledger. The connected build uses `frontend/src/api/operational.ts`, `fieldDelivery.ts` and the existing outbox. It maps the citizen form into `text`, `captured_at`, optional people, manual landmark and consented coordinate fields. Capture generates one stable UUID and a private 32-byte capability. The browser stores both locally in IndexedDB. The server stores a scoped hash. Use a protected device. Device storage is unencrypted by this application.

The connected client sends up to two guest items at once, checks the operation, batch ID, result count, index, event ID and receipt time, and isolates rejected envelopes. A transient failure keeps the event queued with backoff. Review is required for conflicts and permanent validation errors. An offline delivery is first an observation. Only its explicit confirmation can consume custody. A direct confirmation or assignment delivery reusing an observation ID receives 409. Changes to location, reason or reconciliation intent conflict on replay. A rejected observation receives 409 `evidence_rejected`. A correction needs fresh evidence.

The prototype's `/api/v1/sync/events`, `/api/v1/auth/token`, `acks`, responder roles and proof formats cannot grant real permissions or be replayed as operational records. Use the session, authorization and evidence protocols below. No automatic importer or fallback to fixture responses is enabled.

## Common vocabulary

JSON objects use snake_case, schema_version integer 1, disaster_id UUID (in the path for HTTP writes). All identifiers ending in _id, including key_id, are UUID strings. Clients generate stable event_id values before offline enqueue. Do not use an ID as a credential. A trailing ? here means nullable. Client times use YYYY-MM-DDTHH:MM:SS, optional 1–6 fractional digits, and Z or a signed HH:MM offset. Server timestamps are UTC. Version counters are positive integers, expected_version 0 indicates initial creation. Compare all input versions again at execution. Units are integer base units per resource (piece, mL, g). Score values are finite. Legacy analysis priority uses [0,100]. The current incident projection uses [0,1]. Confidence [0,1] measures strength of evidence. Unknown values are null, never inferred zero.

## Security update for API 1.1.0

Payloads keep schema_version 1. OpenAPI is generated at /openapi.json. The previous demo bearer was unbounded and is intentionally rejected. Keep the Authorization header format and replace its value with the login result. See [permission rules and data handling](SECURITY.md).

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

The following initial interfaces explain the generic adapter. The concrete Arpit adapter and its conversions follow. Adapters must run without side effects. They receive no database session. An imported Python adapter is trusted code and is not sandboxed. A missing adapter is degraded. Test fixtures supply explicit outputs only.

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

### Arpit intelligence & decision-engine adapters (`backend/engine_adapter.py`, `backend/assessments.py`)

- **Integrated package versions**: `intelligence.sos` (`RULE_VERSION="sos-en-v1"`), `intelligence.classifier` (`VERSION="synthetic-en-tfidf-v1"`), `intelligence.evidence` (`FUSION_VERSION="source-decay-v1"`, `STALE_AFTER=12h`), `decision_engine.priority` (`PRIORITY_VERSION="proposal-priority-v1"`), `decision_engine.silent_zones` (`ZONE_VERSION="reporting-gap-v1"`, `STALE_AFTER=12h`), `decision_engine.allocation`, and `decision_engine.routing` (`networkx==3.7`, `STALE_AFTER=6h`).
- **Contract alignments & bounds**:
  - Backend intake `SOS.text` allows `1..4096` characters while `intelligence.sos` enforces `MAX_TEXT=4000`; inputs exceeding `4000` characters move the processing job to `manual_review` (`PermanentFailure`) while preserving the accepted report.
  - Normalized `urgency_score`, `confidence_score`, and `priority_score` stay separated in `[0.0, 1.0]` (`decision_engine.priority` `0..100` scores divide by `100.0`). Missing or incomplete priority factors keep `priority_score = None` alongside bounds/urgency and surface `emergency_review=true` instead of coercing unknowns to `0`.
  - Counts `>= suspicious_people_threshold` (`10000` default) stay persisted with `requires_review=true` rather than auto-committing demand.
  - Execution uses `BoundedEngineRunner` (`engine_timeout_seconds=10.0`, `engine_concurrency=4`); timed-out threads keep holding their semaphore slot until exit so saturated engines yield `EngineBusyError` (`retryable_failure`) without spawning unbounded threads.
- **Coordinator intelligence, override, zone & allocation routes (`/api/disasters/{disaster_id}`)**:
  - `GET /incidents/{incident_id}/assessment` -> `IncidentAssessmentView` (live `incident_version`, `evidence_revision`, separate scores, active `override`, full `history`).
  - `POST /incidents/{incident_id}/override` -> `OverrideRequest` (`schema_version`, `request_id`, `expected_version`, `reason`, `urgency_score`, `confidence_score`, `priority_score`, `people_estimate`, `emergency_review`, `zone_id`, `source_evidence_ids`) returning updated `IncidentAssessmentView`; rejects stale versions with `409 stale_version`.
  - `PUT /zones/{zone_id}/telemetry`, `POST /zones/assess`, and `GET /zones/assessments` (`ZoneAssessmentView` preserving `connectivity_status='unknown'` separately from `confirmed_loss`, and marking prior assessments `stale=true` upon new telemetry).
  - `GET /allocation-snapshot` -> advisory `AllocationSnapshotView` (includes `allocatable` non-expired stock, split `reserved`/`in_transit`/`delivered` demand commitments, silent-zone context, hazard-blocked filtering) and `POST /allocations/propose` -> versioned plan persisted with `allocation_plan_contexts`.

### Inventory, allocation execution and assignment custody contracts (`backend/inventory_routes.py`, `backend/inventory_ops.py`)

- **Units & exact accounting (`backend/units.py`)**: Authoritative inventory accepts positive integers or fixed-precision decimal strings in `piece` (integral only), `mL`/`L` (`1 L = 1000 mL`), and `g`/`kg` (`1 kg = 1000 g`). Binary JSON floats, zero/negative amounts, and incompatible units fail with `422 invalid_request` / `incompatible_unit` / `indivisible_quantity`. All write `/api/*` endpoints reject duplicate JSON keys.
- **Inventory & lot endpoints (Coordinator + `inventory_write = true`, with `request_id` idempotency)**:
  - `PUT /resources/{resource_id}/policy` (`category`, `restricted_medical`, `reason`).
  - `POST /inventory` (lot-aware stock creation/addition with `lot_code`, `expires_at`, `suitability`) & `GET /inventory/{stock_id}` (`StockDetailView` returning `on_hand`, `reserved`, `available`, `allocatable`, `lots`, and immutable `stock_ledger` movements).
  - `POST /inventory/{stock_id}/receive` (backwards-compatible with Stage 3 + optional `unit`, `lot_code`, `expires_at`, `suitability`).
  - `POST /inventory/{stock_id}/adjust` (`restock`, `count_adjustment`, `damage`, `expire`, `loss`, mandatory `reason`; stock shrinkage or lot invalidation below active reserves releases shortfall reservations and flags affected unpicked assignments `reconciliation_required`).
  - `POST /inventory/{stock_id}/transfer` (`destination_warehouse_id`, `quantity`, `unit?`, `reason`).
- **Execution & direct reservation endpoints (Coordinator + `inventory_write = true`, with `request_id` idempotency)**:
  - `POST /plans/{plan_id}/execute` (`ExecutePlanRequest`: `policy = "all_or_nothing" | "partial"`, `volunteer_id?`, `contingency_overcommit?`, `contingency_reason?`, `medical_approval_reason?`). Re-checks `allocation_plan_states.stale`, `expires_at`, `stock.version`, `incidents.version`, relevant `zone_assessments.assessment_id`, remaining unmet demand, lot expiry/suitability, and restricted medical approval before executing atomically. `POST /plans/{plan_id}/approve` remains backwards-compatible command-only proposal approval.
  - `POST /allocations/reserve` (`ReserveAllocationRequest`) executes direct coordinator-authorized reservations through the same transactional reservation/custody pipeline.
- **Custody & assignment lifecycle endpoints (`/api/disasters/{disaster_id}/assignments/{assignment_id}`, explicit command verbs only)**:
  - `GET /assignments/{assignment_id}` (`AssignmentDetailView`; owner volunteer or coordinator).
  - `POST .../pickup` (owner volunteer or `inventory_write` coordinator; partial pickup supported; deducts `on_hand` & `reserved` once; rejects expired/unsuitable lots).
  - `POST .../dispatch` (`picked_up -> in_transit`).
  - `POST .../deliver` (multiple partial deliveries supported; deducts `in_transit_qty` without deducting warehouse `on_hand` again; rejects `> in_transit_qty` with `409 excess_delivery`).
  - `POST .../return` (restores `on_hand` once back to warehouse/lot without duplicating on repeat).
  - `POST .../cancel`, `POST .../hold`, `POST .../fail`, `POST .../reconcile` (pre-pickup cancel releases reserves and reopens demand; post-pickup cancel NEVER fabricates returned stock and moves transit custody to `reconciliation_required` until physical return or audited loss reconciliation).
- **Disconnected warehouse limitation**: Authoritative reservations and allocation executions require server connectivity (`BEGIN IMMEDIATE` single writer). Disconnected offline devices cannot independently allocate unrestricted shared warehouse stock; production scaling via preassigned quotas or partitioned depot stock ownership is documented as future work and not claimed as implemented here.

### Versioned hazards and NetworkX routing contracts (`backend/hazards_routes.py`, `backend/hazards_ops.py`, `backend/routing_ops.py`)

Twelve REST endpoints under `/api/disasters/{disaster_id}` expose graph authoring, hazard governance, route planning, dynamic recalculation, offline volunteer freshness metadata, and dispatch gating (`60` total OpenAPI paths):

- **Road graph**: `PUT /roads/nodes/{node_id}`, `PUT /roads/edges/{road_id}`, and `GET /roads/graph` manage versioned nodes (`zone_id`, finite `(latitude, longitude)` or GeoJSON `[longitude, latitude]`) and directed edges (`distance_m`, `baseline_hazard_severity`, `allowed_modes` within `walking`/`motorcycle`/`car`/`truck`, optional `mass_limit_kg`).
- **Hazard ingestion & governance**: `POST /hazards/observations` accepts citizen/volunteer/coordinator `hazard_reports` keyed by `(disaster_id, event_id)` and canonical payload `fingerprint`; `GET /hazards` returns authoritative hazard status plus `stale` evaluation; `POST /hazards/{hazard_id}/decision` (coordinator-only) records audited decisions (`confirmed_blocked`, `confirmed_restricted`, `temporarily_restricted`, `cleared`, `under_review`, `stale_unknown`); `POST /hazards/expire-stale` marks expired clearances/unverified hazards as `stale_unknown` without auto-clearing blocked roads.
- **Routing & dynamic recalculation**: `PUT /assignments/{assignment_id}/route-target`, `POST /assignments/{assignment_id}/route/calculate`, and `POST /routes/recalculate` construct an unlocked snapshot (`calc_fence`, `graph_version`, `hazard_version`, hard-blocked edges with `Road.blocked=True`, `RoadInfo.mass_limit_kg`, clamped `as_of`), invoke Arpit's `decision_engine.routing.plan_route` inside `BoundedEngineRunner`, strictly validate outputs via `_validate_route_review`, and persist immutable versioned `route_records` (or structured `no_feasible_route` with `DISCONNECTED_GRAPH`, `VEHICLE_RESTRICTED`, or `KNOWN_ROAD_CLOSURES`).
- **Offline volunteer freshness & dispatch safety**: `GET /assignments/{assignment_id}/route` and `POST /assignments/{assignment_id}/route/ack` report `freshness_status` (`fresh`/`aging`/`stale`/`unknown`), `last_calculated_at`, `last_synced_at`, `volunteer_ack_route_id`, `requires_acknowledgement`, `map_tiles_status = "unavailable_degraded"`, and explicit `offline_caveat`. `POST /assignments/{assignment_id}/dispatch` enforces `_verify_dispatch_route_gate` inside `BEGIN IMMEDIATE` whenever a disaster graph or assignment route state exists (or `require_verified_route=True`).
- **Simulation & safety boundaries**: Mixing `simulation_mode=True` with live disaster entities or `scenario_id` mismatches raises `409 simulation_contamination_blocked`. Automated checks verify mapped road/hazard state only and never guarantee physical road safety or offline alert receipt without connectivity.

### Delivery lifecycle, persistent Ed25519 keys, canonical receipts, and verification (`backend/delivery_routes.py`, `backend/delivery_ops.py`, `backend/trust_ops.py`, `backend/receipt_worker.py`)

Ten REST endpoints expose validated delivery confirmations, observation promotion, corrections, persistent key registry governance, receipt worker processing, and read-only public verification.

- **Delivery validation & observation promotion**: `POST /api/disasters/{disaster_id}/deliveries`, `POST /api/disasters/{disaster_id}/delivery-observations/{event_id}/confirm`, and `GET /api/disasters/{disaster_id}/deliveries/{delivery_id}` separate unvalidated field observations from validated custody deductions (`in_transit_qty` conditionally deducted inside `BEGIN IMMEDIATE`, zero duplicate `on_hand` deduction, assignment reassignment & stale-version protection, idempotent replay/lost-ack recovery via canonical payload fingerprint, partial deliveries allowed up to remaining custody, never auto-resolving incidents). `POST /assignments/{id}/deliver` also enqueues the same validated delivery and signing job.
- **Persistent key management**: Keys use `cryptography` Ed25519 with PKCS#8 PEM storage outside Git/DB/logs under `RESILINET_SIGNING_KEY_DIR` (`0o700` dir / `0o600` file permissions; no auto-generation at startup and no production fallback). Public key metadata (`active`, `retired`, `revoked`, `compromised`) is queried via `GET /api/disasters/{disaster_id}/keys` (read-only public endpoint, zero private bytes), rotated via `POST /api/disasters/{disaster_id}/keys/rotate` (or CLI `maintenance provision-key` / `rotate-key`), and revoked via `POST /api/disasters/{disaster_id}/keys/{key_id}/revoke` (or CLI `revoke-key`).
- **Canonical RFC 8785 receipts & persistent signing worker**: `backend/receipt_worker.py` (`python -m backend.receipt_worker --once` or coordinator `POST /api/disasters/{disaster_id}/receipts/process`) claims pending jobs with fenced leases, builds deterministic `ReceiptPayload` v1 (`receipt_schema_version=1`, `attestation_type="server_attested"`, zero sensitive citizen PII/coordinates), signs `b"ResiliNet.receipt.v1\n" + rfc8785.dumps(...)` (`base64url`), self-verifies before persistence, and isolates failures cleanly into `retryable_failure`/`manual_review` without losing committed deliveries. `GET /api/disasters/{disaster_id}/receipts/{receipt_id}` returns the signed envelope and live evidence/trust status to authorized callers.
- **Read-only receipt verification & trust policy (`POST /api/receipts/verify`)**: Unauthenticated read-only verification evaluates `ReceiptPayload` + `signature_b64` strictly against the server's trusted registry (rejecting caller-supplied public keys). Separately returns `cryptographic_valid`, `trusted_issuer`, `trust_status` (`valid_active`, `valid_retired`, `revoked_untrusted`, `unknown_issuer`, `invalid_signature`, `key_issuer_mismatch`), `record_status` (`current`, `superseded`, `corrected`, `unknown_record`, `record_mismatch`), and `physical_delivery_evidence_status` / `physical_delivery_confirmed` without leaking private delivery items, volunteer IDs, or sensitive locations.
- **Delivery corrections (`POST /api/disasters/{disaster_id}/deliveries/{delivery_id}/correct`)**: Preserves original `deliveries`, `delivery_records`, `receipts`, and `receipt_records`; applies compensating `count_adjustment` movements back to `in_transit_qty`; optionally confirms a replacement delivery and enqueues a linked superseding receipt (`supersedes_delivery_id`, `supersedes_receipt_id`).

## Subsequent integrations and extended records

- **Batch synchronization (`POST /api/sync`)** accepts `{schema_version: 1, disaster_id, batch_id, events}` with 1–50 items (`ReportItem` or `DeliveryItem` with `event_type: "delivery"`). Malformed envelopes or duplicate top-level keys return `422 invalid_request` with zero writes; valid envelopes process each item in an independent `BEGIN IMMEDIATE` transaction and return ordered `results` with `{index, event_id, status, error_code, received_at, job_id, server_ref, retry_after_seconds, clock_suspect, evidence_status}`. Statuses are `accepted`, `duplicate`, `conflict`, `invalid`, `retryable_error`, `authentication_required` and `pending_dependency`. Guests must supply a client-generated 64-hex `capability_token` per `ReportItem` so lost acknowledgements can recover safely. Delivery items require an active authenticated volunteer/coordinator session.
- **Sync queue monitoring (`GET /api/disasters/{disaster_id}/sync/queue`)** requires an active coordinator and returns integer backlog counts (`pending`, `processing`, `completed`, `retryable_failure`, `manual_review`, `pending_dependency`) with zero private text, identities or coordinates.
- **Canonical payload fingerprinting and normalization (`backend/canonical.py`, `backend/http.py`)**: Duplicate JSON object keys (`unambiguous_json`) and non-finite numbers (`NaN`, `Infinity`, `-Infinity`) are rejected per item in `/api/sync` or as `422` on single-event endpoints. Before SHA-256 hashing, mutable transport metadata (`retry_count`, `batch_position`, `capability_token`, headers and server-generated `received_at`/`job_id`) is excluded. Participating SOS fields (`schema_version`, `disaster_id`, `event_type` `"sos"|"correction"`, `event_id`, `text`, `captured_at`, `occurred_at`, `affected_people`, `location`, `corrects_event_id`, `expected_version`) and delivery `Observation` fields materialize defaults, convert timestamps to UTC ISO-8601 microsecond precision, normalize `-0.0` to `0.0`, serialize UUIDs as lowercase hyphenated strings and encode compact sorted UTF-8 JSON (`sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False`).
- **Corrections and out-of-order events**: A correction is a fresh immutable SOS referencing `corrects_event_id` and `expected_version` (`1..31`). Out-of-order arrivals persist in `pending_dependency` (`error_code: "missing_parent"`) until the parent arrives or worker polling drains them. Self-references and cycles fail with `dependency_cycle`; cross-user, expired-capability, or stale-version branches cannot mutate the original and competing branches move to `review` (`competing_corrections`) with `409`. Cross-disaster references remain isolated in the target disaster and never attach across scopes. Late reports (`received - min(captured_at, occurred_at or captured_at) > 24h`) set `late = true`, retain original occurrence/capture times alongside server UTC receipt times, and never auto-create incidents.
- **Incident state transitions (`GET` and `PUT /api/disasters/{disaster_id}/incidents/{incident_id}/state`)**: Coordinator-only conditional versioned transitions (`reported`, `assessing_needs`, `response_pending`, `response_in_progress`, `partially_fulfilled`, `resolved`, `manual_review`, `cancelled`) with explicit `needs`, verified `evidence_event_ids` and `reason`. Transitioning to `partially_fulfilled` or `resolved` requires `field_review` and independently verified owner delivery evidence covering needs; delivering one resource (e.g. water) never resolves another outstanding need (e.g. medical kit). Reopening from `resolved`/`cancelled` requires `assessing_needs` with reason `new_information` and ignores pre-reopening deliveries.
- **Offline honesty and 10-state vocabulary (`contracts/sync-client.mjs` & `GET .../status?details=true`)**:
  1. `Saved locally` (queued on device; offline storage is not offline communication and cannot reach responders without a working communication channel)
  2. `Awaiting synchronization` (eligible for automatic or manual retry)
  3. `Synchronization in progress` (claimed in IndexedDB with `claim` UUID + Web Locks lease)
  4. `Received by server` (durable `accepted`/`duplicate` commit acknowledgement)
  5. `Analysis pending` (`status: "received"`, `processing_status: "pending"`)
  6. `Under assessment` (`processing_status: "processing"`, `status: "assessed"`, or `incident_state: "assessing_needs"`/`"response_pending"`)
  7. `Response assigned` (`assignment_state: "response_assigned"` for a planned assignment)
  8. `Response in progress` (`assignment_state: "response_in_progress"` for a dispatched assignment or `incident_state: "response_in_progress"`)
  9. `Partially fulfilled` (`incident_state: "partially_fulfilled"`)
  10. `Resolved` (`incident_state: "resolved"`)
  An acknowledged SOS does not mean a volunteer has been assigned; an assigned volunteer does not mean relief has been delivered. Never display "help is on the way" merely because an SOS is saved locally. Browser storage eviction, private browsing clears, or device loss can destroy unsynchronized reports and guest secrets; production apps must request persistent storage (`navigator.storage.persist()`), surface storage risks honestly, and rely on alternative communication channels when network paths fail.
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

## Final Backend Completion Extensions (0009, API `v1.2.0`)

See the authoritative full contract in [`docs/FINAL_FRONTEND_BACKEND_CONTRACT.md`](../FINAL_FRONTEND_BACKEND_CONTRACT.md), telemetry spec in [`docs/RESPONDER_TELEMETRY_SPEC.md`](../RESPONDER_TELEMETRY_SPEC.md), and live simulation spec in [`docs/LIVE_SIMULATION_API.md`](../LIVE_SIMULATION_API.md):

- **Citizen GPS & Authorized Report Retrieval (`backend/service.py`, `backend/main.py`)**: `SOS` accepts optional `zone_id` (`UUID`) alongside `location`, hashes `zone_id` into canonical SOS fingerprints when provided, persists structured coordinates in `report_locations` (`0009`), and exposes `GET /api/reports/{event_id}` + `GET /api/disasters/{disaster_id}/reports/{event_id}` strictly to `coordinator` or the report author (`404` otherwise, while `/status` remains non-PII).
- **Responder Missions & Foreground GPS Telemetry (`backend/responders.py`, `backend/responder_routes.py`, `backend/synchronization.py`)**: Adds `GET .../missions`, `GET .../missions/{id}`, `POST .../assignments/{id}/acknowledge`, `POST .../assignments/{id}/mission-status` (`acknowledged -> en_route -> arrived` with dispatch route safety gate), `GET/PUT .../responders/me/profile|availability`, `POST .../responders/me/location-sharing/start|stop`, `POST .../responders/telemetry` (+ `event_type: "telemetry"` in `/api/sync`), and coordinator-only `GET .../responders/positions` (`fresh | stale | last_known | sharing_stopped | unavailable`).
- **Live Advisory Inspection, Custom Simulation & Geo Polylines (`backend/live_ops.py`, `backend/hazards_ops.py`, `backend/routing_ops.py`, `backend/dashboard.py`)**: Adds read-only `POST .../intelligence/analyze`, `POST .../simulation/run`, `RoadEdgeUpsertRequest.polyline` / `way_id` / `road_name` stored in `road_edge_geometries`, traversal-directed polyline stitching in `RouteView.geometry`, `GET .../roads/nearest` Haversine node matcher, and `since` + `responder_positions` + `freshness` + derived geo coords in `/api/dashboard`.

GET /openapi.json (`110` paths) is the executable HTTP schema. See `tests/test_api.py`, `tests/test_advisory.py`, `tests/test_live.py`, `tests/test_gps_telemetry_missions.py`, and `tests/test_live_simulation_geo.py`. Connected consumers are exercised by `browser_tests/test_acceptance.py`.
