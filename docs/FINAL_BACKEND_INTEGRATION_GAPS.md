# ResiliNet · Final Backend Integration Gaps Report

**Baseline:** `feat/arpit-development` (`contracts/openapi.yaml` `0.1.0`, baseline `526c2b43344c9f17ca771762fdaad0c193b1aa2b`)  
**Remote Backend Status:** `origin/feat/backend` **not published**; `backend/main.py` serves `GET /api/v1/health` only.  
**Contract Freeze Rule:** Do **not** alter `contracts/openapi.yaml`, `contracts/schema.sql`, or Python `interfaces.py` without joint Arpit + Himanshu approval.

---

## Summary Distinction: Existing OpenAPI v0.1 Contracts vs. Proposed Extensions

| **Category** | Features |
| --- | --- |
| **Phase H1–H12 Resolution Update (`feat/backend-final`, `HEAD = 0009`)** | **Completed & verified on hardened `/api/*` + `/api/disasters/{disaster_id}/*` namespace (`110` OpenAPI paths, `75` app tables):** live arbitrary SOS inspection (`POST .../intelligence/analyze`), live custom simulation sandbox (`POST .../simulation/run`), structured citizen GPS (`report_locations` + `GET .../reports/{event_id}` + incident centroids), responder mission lifecycle (`/missions`, `/acknowledge`, `/mission-status`), availability & consented foreground GPS telemetry (`/responders/*`, `since` dashboard freshness), and multi-vertex road polylines + `/roads/nearest`. Legacy `/api/v1/*` routes remain intentionally unimplemented (except compatibility `GET /api/v1/health`). Physical Android handset live E2E remains pending Arpit device run; P2 media attachment uploads remain deferred per scope priority. |
| **A. Already Contracted in `contracts/openapi.yaml` (v0.1) — Awaiting `backend/` Handlers Only** | `POST /api/v1/auth/token`, `POST /api/v1/sync/events` (`report.created`, `road.status_reported`, `delivery.recorded`), `GET /api/v1/reports/{id}`, `PATCH /api/v1/reports/{id}/triage`, `GET /api/v1/incident/snapshot`, `GET /api/v1/allocations/recommendations`, `GET/POST /api/v1/inventory/reservations`, `POST .../release`, `POST /api/v1/routes/calculate`, `GET /api/v1/deliveries/{id}`, `GET /api/v1/signing-keys/{id}` |
| **B. Proposed Shared Contract Extensions Required Beyond v0.1 (Both Developers Must Approve)** | Live arbitrary SOS NLP inspection, evidence reassessment endpoint, dynamic/incomplete priority reassessment endpoint, silent-zone reassessment endpoint, arbitrary live custom simulation endpoint, structured GPS coordinates (`lat`, `lng`, `accuracy_m`, `captured_at`) on synced reports, responder availability & mission assignment/status transitions, and responder foreground GPS telemetry |

---

## Detailed Feature-by-Feature Gap Analysis

### 1. Arbitrary Live SOS Analysis
1. **Feature:** Real-time natural-language SOS extraction and local multi-label TF-IDF classification on user-entered text.
2. **Existing implementation:** `intelligence.review_sos` / `LocalIntelligence.analyze_sos` ([intelligence/sos.py](../intelligence/sos.py), [classifier.py](../intelligence/classifier.py)); frontend [Intelligence.tsx](../frontend/src/screens/Intelligence.tsx) & [Simulation.tsx](../frontend/src/screens/Simulation.tsx) (shows explicit `Pending backend integration` on arbitrary prose).
3. **Missing interface or backend operation:** `contracts/openapi.yaml` v0.1 has no endpoint returning structured SOS spans, extracted needs, unknown fields, TF-IDF classifier margins, or review flags (`getIncidentSnapshot` lacks report-level NLP spans); **Proposed Extension:** `POST /api/v1/intelligence/analyze` (or enrichment payload inside snapshot/report read).
4. **Required request fields:** `text` (`string`, `1..4000` chars), `locale` (`string`, `2..35` chars, default `"en-IN"`).
5. **Required response fields:** `needs` (`string[]`), `urgency_signal` (`Ratio`), `people_estimate` (`integer | null`), `categories` (`string[]`), `findings` (`{ field, status, snippet, start, end, reason, quantity }[]`), `unknown_fields` (`string[]`), `classifier` (`{ labels, margins, coverage, abstention, method, limitations }`), `requires_review` (`boolean`), `review_reasons` (`string[]`).
6. **Required authorization:** Bearer JWT with role in `["coordinator", "auditor"]` (scoped to incident).
7. **Relevant Python function:** `intelligence.review_sos(SosInput(text, locale)) -> Review` & `LocalIntelligence().analyze_sos(...)`.
8. **Required persistence behavior:** Pure stateless inspection endpoint (`POST /intelligence/analyze`) writes nothing; when triggered upon SOS ingestion, persist structured summary into `report_analyses` keyed by `(report_id, algorithm_version)` outside the core write transaction.
9. **Exact acceptance test:** Submit unseen multi-need mixed-negation prose (`"Overflowing canal... Two seniors need insulin and drinking water, no rescue boat required"`) over HTTP and assert HTTP `200`, `people_estimate == null`, exact substring offsets `text[start:end] == snippet`, and `requires_review == true`.
10. **Dependency owner:** **Shared contract** (`contracts/openapi.yaml` extension agreed by Arpit + Himanshu) + **Himanshu** (`backend/` route & persistence).

### 2. Evidence Reassessment
1. **Feature:** Submitting authorized field observations and re-running evidence fusion with source-key correlation, conflict preservation, and time decay.
2. **Existing implementation:** `intelligence.fuse_evidence` / `LocalIntelligence.assess_evidence` ([intelligence/evidence.py](../intelligence/evidence.py)); snapshot wire type `Assessment.evidence_confidence` + `evidence_reasons` in OpenAPI v0.1; [Intelligence.tsx](../frontend/src/screens/Intelligence.tsx) renders correlated/stale flags on fixtures.
3. **Missing interface or backend operation:** OpenAPI v0.1 lacks an endpoint to submit standalone `evidence_signals` (`field_team`, `hazard_feed`, `independent_source_key`, `supports_claim`) and lacks `getIncidentSnapshot` handler implementation; per-signal breakdown (`correlated_ids`, `stale_ids`, `contradictory`) is absent from wire `Assessment`.
4. **Required request fields:** (**Proposed**) `village_id` (`Uuid`), `source` (`"citizen" | "field_team" | "hazard_feed"`), `independent_source_key` (`string`), `supports_claim` (`boolean`), `observed_at` (`Timestamp`).
5. **Required response fields:** Existing `VillageAssessment.assessment` (`evidence_confidence`, `evidence_reasons`, `algorithm_version`, `as_of`); (**Proposed extension**) `contradictory` (`boolean`), `fresh_supporting_sources` (`integer`), `correlated_ids` (`Uuid[]`), `stale_ids` (`Uuid[]`).
6. **Required authorization:** `POST` evidence signal: `["responder", "coordinator"]`; read snapshot: `["coordinator", "auditor"]`.
7. **Relevant Python function:** `intelligence.fuse_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> EvidenceFusionResult` and `LocalIntelligence().assess_evidence(...)`.
8. **Required persistence behavior:** Append rows to `evidence_signals` (never overwrite opposing claims) and record new versioned snapshot row in `village_assessments` outside the signal-insert transaction.
9. **Exact acceptance test:** Post two correlated `supports_claim=True` signals sharing one `independent_source_key` plus one opposing `supports_claim=False` signal; fetch snapshot and assert `contradictory=True`, correlated weighting (~1 independent group), and unchanged `need_priority`.
10. **Dependency owner:** **Himanshu** (`getIncidentSnapshot` + `evidence_signals` DB writes); **Shared contract** if signal ingest & full conflict breakdown fields are exposed.

### 3. Priority Reassessment
1. **Feature:** Dynamic 6-factor priority computation (`0.30U + 0.25V + 0.15I + 0.15D + 0.10H + 0.05W`), missing-input interval bounds, and emergency override flag.
2. **Existing implementation:** `decision_engine.priority.assess_priority`, `Phase2Engine.calculate_priority` ([priority.py](../decision_engine/priority.py)), `decision_engine/orchestrator.py`; [Intelligence.tsx](../frontend/src/screens/Intelligence.tsx) renders 6-factor breakdown & `[lower, upper]` incomplete bounds.
3. **Missing interface or backend operation:** Missing `getIncidentSnapshot` backend assembly in `backend/`; additionally, wire OpenAPI `Assessment.need_priority` requires a non-null float `Ratio` in `[0, 1]`, whereas `IncompletePriority` leaves `score=None` and provides `score_range=(lower, upper)` (`emergency_review` bool + `factors` + `missing_inputs` also lack wire fields in v0.1 `Assessment`).
4. **Required request fields:** Triggered on triage/snapshot read or (**Proposed**) `POST /api/v1/priority/assess` with `{ village_id, urgency_signal, people_at_risk, vulnerable_people, requested_units, fulfilled_units, waiting_minutes }`.
5. **Required response fields:** Existing `Assessment` (`need_priority`, `priority_reasons`, `as_of`, `algorithm_version`); (**Proposed extension**) nullable `score`, `score_range: [number, number]`, `emergency_review: boolean`, `missing_inputs: string[]`, `factors: Factor[]`.
6. **Required authorization:** `["coordinator", "auditor"]` within incident scope.
7. **Relevant Python function:** `Phase2Engine(context).calculate_priority(PriorityInput)` and `decision_engine.priority.assess_priority(PriorityCase)`.
8. **Required persistence behavior:** Assemble snapshot inputs at one UTC cutoff `as_of`, persist versioned advisory outputs in `village_assessments` / `report_analyses`; never coerce missing inputs to zero and retain emergency review flags on incomplete rows.
9. **Exact acceptance test:** Inject a report with `urgency_signal=0.92` and `people_at_risk=None`, `vulnerable_people=None`; verify backend preserves incomplete `[lower, upper]` interval and `emergency_review=True` without erroring or inventing `0`.
10. **Dependency owner:** **Himanshu** (`backend/` adapter); **Shared contract** (nullable `score_range` / `emergency_review` fields on `Assessment` if exposed via OpenAPI).

### 4. Silent-Zone Reassessment
1. **Feature:** Dynamically identifying zero-report or severely underreported communities (`Reed Crossing`, `Silt Hollow`) from population, hazard, connectivity, and report counts.
2. **Existing implementation:** `Phase2Engine.detect_silent_zones`, `decision_engine.silent_zones.assess_zone` ([silent_zones.py](../decision_engine/silent_zones.py)); [ZoneCoverageMatrix](../frontend/src/screens/Intelligence.tsx) renders 5-village comparison.
3. **Missing interface or backend operation:** Missing `getIncidentSnapshot` handler left-joining ALL incident villages with report counts at cutoff `as_of`; OpenAPI v0.1 `SilentZone` schema only carries `{ village_id, reasons }` (omits `classification`, `investigation_priority`, `verification_task`, `freshness`).
4. **Required request fields:** Scoped `GET /api/v1/incident/snapshot` (no body); optional (**Proposed**) `PATCH /api/v1/villages/{id}/conditions` to update live hazard/connectivity estimates.
5. **Required response fields:** Existing `IncidentSnapshot.potential_silent_zones` (`{ village_id, reasons }[]`); (**Proposed extension**) `zone_reviews` (`classification`, `reports_per_1000`, `investigation_priority`, `verification_task`, `freshness`, `outreach_candidate`).
6. **Required authorization:** Read: `["coordinator", "auditor"]`; condition updates: `["coordinator"]`.
7. **Relevant Python function:** `Phase2Engine().detect_silent_zones(villages, as_of=as_of)` / `assess_zone(ZoneObservation(...), as_of=as_of)`.
8. **Required persistence behavior:** Include 0-report villages in snapshot query via left join on `nodes`/`reports`; recompute dynamically outside transactions (never cache stale `potential_silent_zone_ids` after a community submits its first SOS).
9. **Exact acceptance test:** Start with Reed Crossing having 0 reports (`potential_silent_zones` includes Reed Crossing); submit a Citizen SOS for Reed Crossing; reload coordinator snapshot and assert Reed Crossing drops from `potential_silent_zones`.
10. **Dependency owner:** **Himanshu** (`getIncidentSnapshot` query & adapter); **Shared contract** for extended `zone_reviews` metadata.

### 5. Live Custom Simulation
1. **Feature:** Interactive execution of arbitrary combinations of hazard levels, connectivity estimates, stock quantities, vehicle capacity, road states, SOS injections, and conflict observations from the browser.
2. **Existing implementation:** Pure Python `decision_engine.orchestrator.run_live_simulation(LiveScenarioSpec)` ([orchestrator.py](../decision_engine/orchestrator.py)) + `FloodSimulation`; frontend `#simulation` ([Simulation.tsx](../frontend/src/screens/Simulation.tsx)) exports valid `FloodScenario` drafts and renders explicit `Pending backend integration`.
3. **Missing interface or backend operation:** No endpoint exists in `contracts/openapi.yaml` v0.1 or `backend/`. (**Proposed Extension:** `POST /api/v1/simulation/run`).
4. **Required request fields (Proposed):** `seed`, `capacity`, `max_hazard`, `hazard_overrides`, `connectivity_overrides`, `inventory_available`, `road_states`, `conflicting_villages`, `sos_injections` (`{ village_id, text, locale, sku?, quantity? }`), `extra_demands`.
5. **Required response fields (Proposed):** `as_of`, `input_sha256`, `elapsed_ms`, `provenance`, `warnings`, `snapshot` (`IncidentSnapshot`), `demands`, `priority_reviews`, `zone_reviews`, `evidence_reviews`, `sos_reviews`, `route_reviews`, `allocation_fcfs`, `allocation_priority`, `briefing`.
6. **Required authorization:** Bearer JWT `["coordinator", "auditor"]` (or public exercise sandbox if rate-limited & isolated).
7. **Relevant Python function:** `decision_engine.orchestrator.run_live_simulation(spec, sos_analyzer=..., evidence_assessor=...)`.
8. **Required persistence behavior:** **Zero database mutation** (`FloodSimulation` runs purely in memory in Python and discards temporary state on response; never modifies real incident tables or Citizen outbox rows).
9. **Exact acceptance test:** `POST /api/v1/simulation/run` with custom `capacity=12`, `water_pack=6`, closed Road `203`, and new narrative SOS; assert HTTP `200`, `allocation_priority.stock_conserved == true`, `route_reviews[willow].primary.route.status == "unreachable"`, `briefing.routing_alerts` non-empty, and `GET /api/v1/incident/snapshot` unchanged.
10. **Dependency owner:** **Shared contract** (`contracts/openapi.yaml` extension) + **Himanshu** (`backend/` router wrapping Arpit's `run_live_simulation`).

### 6. Allocation Recommendations, Reservations & Hazard-Aware Routing
1. **Feature:** Live advisory FCFS/Priority stock recommendations, transactional human reservations/releases, and live NetworkX route computation (`found` / alternative / `unreachable`).
2. **Existing implementation:** `Phase3Engine.recommend_allocations`, `Phase3Engine.calculate_route`, `plan_allocations`, `plan_route` ([allocation.py](../decision_engine/allocation.py), [routing.py](../decision_engine/routing.py)); frontend [Logistics.tsx](../frontend/src/screens/Logistics.tsx) + [client.ts](../frontend/src/api/client.ts).
3. **Missing interface or backend operation:** Endpoints are ALREADY defined in `contracts/openapi.yaml` v0.1 (`GET /api/v1/allocations/recommendations`, `POST /api/v1/routes/calculate`, `GET/POST /api/v1/inventory/reservations`, `POST /api/v1/inventory/reservations/{id}/release`), but **zero handlers exist in `backend/`**. Note: `calculateRoute` returns only `primary` `Route` in v0.1 (alternative path & excluded-road diagnostics are an optional proposed extension).
4. **Required request fields:** `RouteInput` (`from_node_id`, `to_node_id`); `ReservationInput` (`id`, `responder_id?`, `depot_id`, `village_id`, `sku`, `quantity`, `reason`); `release` path `{id}`.
5. **Required response fields:** OpenAPI `Allocations`, `Route` (`status`, `as_of`, `road_ids`, `distance_m`, `reasons`), `Reservation` (`status: reserved | released | fulfilled`).
6. **Required authorization:** `recommendAllocations`, `reserveInventory`, `releaseInventory`: `["coordinator"]`; `listActiveReservations`, `calculateRoute`: `["responder", "coordinator"]`.
7. **Relevant Python function:** `Phase3Engine(constraints=..., method=..., route_options=...).recommend_allocations(...)` and `.calculate_route(...)` (mapping `UnknownEndpoint` to HTTP `404`).
8. **Required persistence behavior:** `recommendAllocations` and `calculateRoute` are read-only; `reserveInventory` / `releaseInventory` must run under `BEGIN IMMEDIATE`, re-check unreserved stock & idempotency (`200` on exact retry, `409` on changed payload or insufficient stock), let SQL triggers update `inventory.reserved`, and append `audit_log`.
9. **Exact acceptance test:** Submit `POST /api/v1/sync/events` (`road.status_reported` blocking Road `203`) -> call `POST /api/v1/routes/calculate` -> assert `status == "unreachable"`; then call `POST /api/v1/inventory/reservations` and assert concurrent over-allocation yields `409` and `on_hand - reserved` stays conserved.
10. **Dependency owner:** **Himanshu** (`backend/` implementation of existing v0.1 contract endpoints).

### 7. GPS Coordinate Synchronization
1. **Feature:** Transmitting consented citizen GPS coordinates (`latitude`, `longitude`, `accuracy_m`, `captured_at`) cleanly inside synchronized events without relying solely on free-text notes.
2. **Existing implementation:** Client captures `DeviceGps` in Dexie IndexedDB (`outbox.ts`, `Citizen.tsx`), keeps wire `ReportEvent.payload` compliant (`{ village_id, text, locale }`), optionally formats `[GPS lat, lng ±accuracy]` into `text`, and renders WGS84 pins & accuracy circles locally (`RegionMap.tsx`).
3. **Missing interface or backend operation:** `contracts/openapi.yaml` `ReportInput` (`additionalProperties: false`) forbids structured `gps` / `device_location` fields on wire JSON; server `reports` table (`contracts/schema.sql`) has no GPS coordinate columns.
4. **Required request fields (Proposed Extension on `ReportInput`):** Optional `location?: { latitude: number, longitude: number, accuracy_m: number, captured_at: Timestamp } | null`.
5. **Required response fields (Proposed Extension on `Report`):** Optional nullable `location` field in `Report` inside `getReport` and `getIncidentSnapshot`.
6. **Required authorization:** `["citizen", "coordinator"]` on `POST /api/v1/sync/events`; `["coordinator", "auditor"]` on snapshot read.
7. **Relevant Python function:** Wire `ReportEvent` schema & digest check (`contracts/events.py::event_digest`); keep coordinate extraction opt-in cleanly separated from village-level centroids.
8. **Required persistence behavior:** Persist consented coordinates alongside `reports` (preserving `NULL` when manual fallback is used) without blocking offline report queue replay.
9. **Exact acceptance test:** Grant geolocation offline on `#citizen`, submit SOS, reconnect; verify server commits `POST /api/v1/sync/events`, coordinator `GET /api/v1/incident/snapshot` returns saved `latitude`, `longitude`, `accuracy_m`, and `RegionMap` plots the server-backed GPS circle on another browser.
10. **Dependency owner:** **Shared contract** (`contracts/openapi.yaml` + `contracts/schema.sql` additive nullable schema revision) + **Himanshu** (`backend/` ingestion/projection).

### 8. Mission Assignment & Acknowledgements
1. **Feature:** Explicitly assigning relief dispatch missions to responders and tracking responder acceptance/declines (`accepted`, `en_route`, `arrived`, `completed`).
2. **Existing implementation:** OpenAPI v0.1 `Reservation` supports an optional `responder_id` UUID at reservation creation time (`reserveInventory`), listing via `GET /api/v1/inventory/reservations`. Frontend has no responder workspace yet (waiting on backend/contract per Stage 6 rules).
3. **Missing interface or backend operation:** OpenAPI v0.1 has zero mission-lifecycle status transitions beyond `reserved` → `released` / `fulfilled` (no `acknowledged`, `en_route`, or mission-decline transition, and no `listActiveReservations` handler in `backend/`). Note also v0.1 requires releasing an unassigned hold and recreating a new hold to assign a responder.
4. **Required request fields:** Existing v0.1: `ReservationInput` (`id`, `responder_id`, `depot_id`, `village_id`, `sku`, `quantity`, `reason`); (**Proposed Extension**) `PATCH /api/v1/missions/{reservation_id}/status` with `{ status: "acknowledged" | "en_route" | "arrived", observed_at, note? }`.
5. **Required response fields:** Existing `Reservation` row with assigned `responder_id`; (**Proposed Extension**) `mission_status`, `acknowledged_at`, `updated_at`, destination node coordinates, and active route preview.
6. **Required authorization:** Assignment (`reserveInventory`): `["coordinator"]`; Responder list & status updates: `["responder"]` constrained strictly to `reservation.responder_id == auth.actor_id`.
7. **Relevant Python function:** Route pairing via `Phase3Engine.calculate_route`; inventory checks in DB transactions.
8. **Required persistence behavior:** Scoped DB query returning only assigned rows to responders (`listActiveReservations`), atomic mission state checks preventing cross-responder hijacking (`403` / `404`), and `audit_log` rows per transition.
9. **Exact acceptance test:** Coordinator creates reservation assigned to responder `502`; responder `502` authenticates and lists `GET /api/v1/inventory/reservations` (`200`, 1 mission) while responder `509` receives `[]`; responder acknowledges mission and coordinator sees updated mission status.
10. **Dependency owner:** **Himanshu** (`backend/` reservations handler); **Shared contract** if sub-states (`acknowledged`, `en_route`) are added to OpenAPI.

### 9. Responder Location Telemetry
1. **Feature:** Foreground responder GPS updates (`latitude`, `longitude`, `accuracy_m`, `observed_at`) queued offline with bounded storage and displayed with freshness on the coordinator map.
2. **Existing implementation:** `RegionMap.tsx` explicitly displays `Responders: telemetry pending backend` without fabricating moving markers. Zero backend or contract schemas exist.
3. **Missing interface or backend operation:** Completely missing from both `contracts/openapi.yaml` v0.1 and `backend/` (**Proposed Extension:** `POST /api/v1/responders/telemetry` or `responder.location_updated` event kind + `GET /api/v1/responders/positions` or `IncidentSnapshot.responder_positions`).
4. **Required request fields (Proposed):** `latitude` (`-90..90`), `longitude` (`-180..180`), `accuracy_m` (`> 0`), `observed_at` (`Timestamp`), optional active `reservation_id` (`Uuid`), sharing active flag (`sharing_active: boolean`).
5. **Required response fields (Proposed):** Array of `{ actor_id, role, latitude, longitude, accuracy_m, observed_at, age_seconds, active_reservation_id? }` scoped to responders participating in active incident missions.
6. **Required authorization:** Upload: `["responder"]` for own `actor_id` only; Read: `["coordinator"]` (restricted to authorized mission participants per Stage 6 privacy boundary; citizen role strictly denied `403`).
7. **Relevant Python function:** Timestamp validation (`contracts/events.py` UTC instant comparison) + stale-location threshold flagging (> 5–15 min freshness warning).
8. **Required persistence behavior:** Store latest position per authorized responder with `observed_at` ordering rule (newer `observed_at` never overwritten by delayed offline flush); stop sharing clears/marks inactive; never store unconsented background tracking.
9. **Exact acceptance test:** Authenticate responder `502`, share foreground geolocation, assert coordinator `GET` returns position matching coordinates & freshness while citizen bearer gets `403`. Disconnect responder, queue 1 telemetry update, reconnect, verify old position does not overwrite newer timestamp.
10. **Dependency owner:** **Shared contract** (`contracts/openapi.yaml` + `contracts/schema.sql`) + **Himanshu** (`backend/` storage/API) + **Arpit** (`frontend/` Responder PWA screen once approved).

### 10. Mission Status & Road Hazard Event Ingestion (`road.status_reported`)
1. **Feature:** Responder-submitted field road blockages/reopenings updating route calculations for all coordinators.
2. **Existing implementation:** OpenAPI v0.1 defines `RoadEvent` (`kind: "road.status_reported"`, `ClosureInput`: `road_id`, `blocked`, `reason`) under `POST /api/v1/sync/events`, plus `DATA_MODEL.md` timestamp + tie-breaker projection rule; `FloodSimulation.set_road` mirrors this locally.
3. **Missing interface or backend operation:** `backend/` lacks `POST /api/v1/sync/events` handling `road.status_reported` and lacks `roads` projection query inside `getIncidentSnapshot`.
4. **Required request fields:** `SyncBatch` containing `RoadEvent` (`event_id`, `schema_version: 1`, `kind: "road.status_reported"`, `observed_at`, `payload: { road_id, blocked, reason }`).
5. **Required response fields:** `SyncResult` (`acks: [{ event_id, status, committed_at, error }]`); updated `Road.blocked` reflected in `IncidentSnapshot` and `calculateRoute`.
6. **Required authorization:** `POST /api/v1/sync/events` (`road.status_reported`): `["responder", "coordinator"]` (`citizen` must receive per-event `rejected` / `forbidden`).
7. **Relevant Python function:** `validate_event_ids`, `event_digest`, and downstream `Phase3Engine.calculate_route` / `plan_route`.
8. **Required persistence behavior:** Retain all immutable `road_reports` observations; compute current `roads.blocked` projection from latest `observed_at` (tie-breaking blocked first, then lexicographically largest `event_id`) so delayed stale reopenings never override newer closures.
9. **Exact acceptance test:** Submit `road.status_reported` blocking Road `203` as responder `502`, assert `committed`; submit an *older* reopening `observed_at` timestamp and verify Road `203` stays `blocked: true` in snapshot and routing.
10. **Dependency owner:** **Himanshu** (`backend/` sync & snapshot projection).

### 11. Signed Delivery Statements & Key Trust Registry
1. **Feature:** Responder submits Ed25519-signed delivery completion (`delivery.recorded`), server verifies proof & marks reservation `fulfilled`, and auditor/coordinator inspects receipts (`DEL-701`) against a trusted non-revoked key registry.
2. **Existing implementation:** Canonical byte rule in [contracts/events.py](../contracts/events.py) (`delivery_message`), verified by `backend/tests/test_contract.py`; local browser Ed25519 + tamper diagnostic verified in [Verification.tsx](../frontend/src/screens/Verification.tsx) and [signature.ts](../frontend/src/api/signature.ts) for `DEL-701`.
3. **Missing interface or backend operation:** `backend/` lacks `POST /api/v1/sync/events` (`delivery.recorded`), `GET /api/v1/deliveries/{id}`, and `GET /api/v1/signing-keys/{id}`. (All three endpoints and schemas are already specified in OpenAPI v0.1.)
4. **Required request fields:** `DeliveryEvent` (`kind: "delivery.recorded"`, `payload: { reservation_id, key_id, signature }`); lookup `{id}` UUID for `getDelivery` & `getSigningKey`.
5. **Required response fields:** `SyncResult` (`committed`/`replayed`/`rejected`), `Delivery` (`id`, `issuer_id`, `key_id`, `reservation_id`, `observed_at`, `verification_status: "verified"`, `signature`), `SigningKey` (`id`, `issuer_id`, `algorithm: "Ed25519"`, `public_key`, `revoked_at`).
6. **Required authorization:** Submit `delivery.recorded`: assigned `["responder"]` only; `getDelivery`: assigned responder or `["coordinator", "auditor"]`; `getSigningKey`: public (`security: []`).
7. **Relevant Python function:** `contracts.events.delivery_message(event, issuer_id=...)` + Ed25519 signature verification against `signing_keys.public_key`.
8. **Required persistence behavior:** Inside `BEGIN IMMEDIATE` transaction, verify reservation `status == "reserved"`, `responder_id == auth.actor_id`, signing key owned by responder and `revoked_at IS NULL`, and valid Ed25519 signature over canonical bytes; insert `deliveries` row, update reservation to `fulfilled` (SQL triggers deduct both `on_hand` and `reserved`), append `audit_log`. Roll back cleanly on invalid signature (`rejected` + `validation_error`) without changing stock.
9. **Exact acceptance test:** Submit exact `delivery.recorded` event (`contracts/openapi.yaml` example / freshly generated keypair) after reservation; verify HTTP `200` `committed`, `GET /api/v1/deliveries/{id}` returns `verified`, stock drops cleanly (`18 -> 13` on-hand, `5 -> 0` reserved for 5-pack vector), and tampered `+1m` signature is `rejected` with zero stock change.
10. **Dependency owner:** **Himanshu** (`backend/` sync, proof verifier, delivery/key handlers).
