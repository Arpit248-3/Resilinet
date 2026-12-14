# ResiliNet · Backend Integration Map & Python Adapter Guide

**Contract source:** `contracts/openapi.yaml` (OpenAPI 3.1.0, `0.1.0`) and `docs/DATA_MODEL.md`
**Branch:** `feat/arpit-development`
**Current live backend surface (`backend/main.py`):** `GET /api/v1/health` only.

## 1. Feature-to-Endpoint Integration Matrix

| # | Feature | Frontend File / Component | Endpoint & Method | Request Schema | Response Schema | Auth Role | Python Function / Adapter | Existing Frontend Support | Current Status | Remaining Himanshu Action |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Authentication & roles | `src/api/sync.ts` (`signIn`), `src/components/SyncPanel.tsx` (`Account`) | `POST /api/v1/auth/token` | `Login` | `Token` | Public | Server JWT / principal auth | Implemented (`demo` blocked; API mode active) | Pending backend | Implement `createToken`, disabled-user rejection, expiring bearer tokens |
| 2 | Citizen SOS submission | `src/screens/Citizen.tsx`, `src/outbox.ts` (`enqueue`) | `POST /api/v1/sync/events` | `SyncBatch` (`ReportEvent`) | `SyncResult` | `citizen`, `coordinator` | Server sync validation + persistence | Implemented (Dexie IDB + Zod `ReportEvent`) | Tested vs loopback double; pending backend | Implement `syncEvents` transactionally |
| 3 | Offline batch sync | `src/useCitizenSync.ts`, `src/outbox.ts` (`synchronize`) | `POST /api/v1/sync/events` | `SyncBatch` (1–50 events) | `SyncResult` (`acks`) | `citizen`, `responder`, `coordinator` | `validate_event_ids`, `event_digest` | Implemented (Web Locks, backoff, 422 split) | Tested vs loopback double & Playwright routes | Implement server batch admission & per-event transactions |
| 4 | Duplicate event handling | `src/outbox.ts` (`outcome`), `src/api/sync.ts` (`validateAcks`) | `POST /api/v1/sync/events` | `SyncBatch` | `SyncAck` (`status: "replayed"`) | `citizen`, `responder`, `coordinator` | `event_digest` receipt lookup | Implemented (idempotent body replay & `replayed` ack) | Tested vs loopback double | Implement unique `sync_events` receipt check |
| 5 | Event conflict handling | `src/outbox.ts`, `src/components/SyncPanel.tsx` | `POST /api/v1/sync/events` | `SyncBatch` | `SyncAck` (`status: "conflict"`, `state_conflict`) | `citizen`, `responder`, `coordinator` | `event_digest` mismatch check | Implemented (`needs_review` state, pauses retries) | Tested via Playwright route tests | Return `conflict` ack on changed payload/actor |
| 6 | Incident retrieval | `src/api/client.ts` (`loadOperations`), `src/Console.tsx` | `GET /api/v1/incident/snapshot`, `GET /api/v1/reports/{id}` | — | `IncidentSnapshot`, `Report` | `coordinator`, `auditor` (snapshot); `citizen` (own report) | DB snapshot query | Implemented (`loadOperations` validates strict `Snapshot`) | Refuses malformed/503 API cleanly; pending backend | Implement `getIncidentSnapshot` & `getReport` |
| 7 | Village information | `src/components/RegionMap.tsx`, `src/components/Details.tsx` | `GET /api/v1/incident/snapshot` | — | `IncidentSnapshot.villages` | `coordinator`, `auditor` | `nodes` projection | Implemented (schematic + coordinate toggle) | Tested on fixture & mock API | Include all 5 villages (with 0-report rows) in snapshot |
| 8 | SOS intelligence | `src/screens/Intelligence.tsx`, `src/screens/Simulation.tsx` | `GET /api/v1/incident/snapshot` (summary) + **no detailed endpoint in v0.1** | — | `Assessment` (summary) | `coordinator`, `auditor` | `LocalIntelligence.analyze_sos`, `extract_sos`, `review_sos` | Implemented for fixture + Python lab states; live arbitrary text marked pending integration | Python tested; detailed endpoint uncontracted | Wire `analyze_sos` on commit/read; agree contract if detailed spans needed via HTTP |
| 9 | Evidence fusion | `src/screens/Intelligence.tsx` (`Evidence`) | `GET /api/v1/incident/snapshot` | — | `VillageAssessment` (`evidence_confidence`, `evidence_reasons`) | `coordinator`, `auditor` | `LocalIntelligence.assess_evidence`, `fuse_evidence` | Implemented (fixture detail + API summary fallback) | Python tested; UI verified | Populate `evidence_signals` & `assess_evidence` outside write tx |
| 10 | Priority calculation | `src/screens/Intelligence.tsx` (`Factors`), `src/screens/Command.tsx` | `GET /api/v1/incident/snapshot` | — | `VillageAssessment` (`need_priority`, `priority_reasons`) | `coordinator`, `auditor` | `Phase2Engine.calculate_priority`, `assess_priority` | Implemented (6-factor chart, incomplete score-range guard) | Python tested; UI verified | Populate `assessments` with `Phase2Engine` / `assess_priority` |
| 11 | Silent-zone investigation | `src/screens/Intelligence.tsx` (`Investigation`, `ZoneCoverageMatrix`) | `GET /api/v1/incident/snapshot` | — | `IncidentSnapshot.potential_silent_zones` | `coordinator`, `auditor` | `Phase2Engine.detect_silent_zones`, `assess_zone` | Implemented (full 5-village rate matrix + outreach panel) | Python tested; UI verified | Run `detect_silent_zones` over left-joined villages |
| 12 | Resource inventory | `src/screens/Logistics.tsx`, `src/screens/Command.tsx` | `GET /api/v1/incident/snapshot` | — | `IncidentSnapshot.inventory` | `coordinator`, `auditor` | DB `inventory` table | Implemented | Tested on fixture & mock API | Return `on_hand` & `reserved` per depot/SKU |
| 13 | Allocation recommendations | `src/screens/Logistics.tsx`, `src/screens/Simulation.tsx` | `GET /api/v1/allocations/recommendations` | — | `Allocations` | `coordinator` | `Phase3Engine.recommend_allocations`, `plan_allocations` | Fixture-projected + Zod validated (`client.ts`); live API read pending | Python tested; UI verified | Implement `recommendAllocations` using `Phase3Engine` |
| 14 | Inventory reservation | `src/screens/Logistics.tsx` (demo holds only) | `GET/POST /api/v1/inventory/reservations`, `POST .../release` | `ReservationInput` | `Reservation` | `coordinator` (write), `responder` (read own) | Transactional DB reservation + SQL triggers | Local demo holds only (clearly labelled non-persisting) | Demo tested; live endpoint pending | Implement `listActiveReservations`, `reserveInventory`, `releaseInventory` |
| 15 | Road-condition reporting | `src/screens/Logistics.tsx`, `src/screens/Command.tsx` | `POST /api/v1/sync/events` (`road.status_reported`) | `SyncBatch` (`RoadEvent`) | `SyncResult` | `responder`, `coordinator` | Road projection ordering rule | Snapshot `roads` + `blockages` displayed | Pending backend | Implement `road.status_reported` ingestion & latest-observation projection |
| 16 | Hazard-aware routing | `src/screens/Logistics.tsx`, `src/components/RegionMap.tsx` | `POST /api/v1/routes/calculate` | `RouteInput` | `Route` | `responder`, `coordinator` | `Phase3Engine.calculate_route`, `plan_route` | `validateRoute` adapter + primary/alternative rendering | Adapter unit-tested; live endpoint pending | Implement `calculateRoute` mapping `UnknownEndpoint` → 404 |
| 17 | Delivery record retrieval | `src/screens/Verification.tsx` | `GET /api/v1/deliveries/{id}` | — | `Delivery` | `responder`, `coordinator`, `auditor` | DB `deliveries` query | OpenAPI receipt `DEL-701` parsed via `Delivery.parse` | Fixture tested; live endpoint pending | Implement `getDelivery` |
| 18 | Receipt verification | `src/screens/Verification.tsx`, `src/api/signature.ts` | `GET /api/v1/signing-keys/{id}` + `POST /api/v1/sync/events` (`delivery.recorded`) | `DeliveryProof` | `SigningKey` | Public (key read), `responder` (submit proof) | `delivery_message` + Ed25519 verify | Local Web Crypto Ed25519 + tamper diagnostic | Local verify & tamper unit/browser tested | Implement `getSigningKey` + server-side proof verification |
| 19 | Audit history | `src/screens/Verification.tsx` | **No read endpoint in OpenAPI v0.1** | — | — | Server internal `audit_log` | `audit_log` table | Local view-attempt history only (labelled view-only) | Pending shared contract if UI audit feed needed | Persist `audit_log` rows per write transaction; agree endpoint if exposed |
| 20 | Simulation operations & triage | `src/screens/Simulation.tsx`, `src/components/EvidenceCenter.tsx` | `PATCH /api/v1/reports/{id}/triage` (triage); **no live sim endpoint in v0.1** | `Triage` (triage only) | `Report` | `coordinator` | `FloodSimulation`, `Phase3Engine`, `LocalIntelligence` | 12 Python-executed scenario snapshots + custom draft export (`FloodScenario`) + pending integration markers | Python & Playwright tested | Implement `triageReport`; agree simulation endpoint only if live server recomputation is added post-v1 |

## 2. Exact Python Engine Integration Contracts (For Himanshu)

Backend route handlers must treat `intelligence` and `decision_engine` as pure domain packages — assemble typed inputs from one UTC snapshot, call the functions below outside write transactions, and never reimplement scoring, allocation, or routing logic inside FastAPI handlers.

### Intelligence (`intelligence/interfaces.py` & `intelligence/__init__.py`)
- `LocalIntelligence().analyze_sos(report: SosInput) -> SosAnalysis`
  - `SosInput(text: str, locale: str)` (`len(text) <= 4000`)
  - Returns `SosAnalysis(needs: tuple[Need, ...], urgency_signal: float, people_estimate: int | None, reasons: tuple[str, ...])`
  - Extended local detail: `extract_sos(report)` (`SosDetails`) and `review_sos(report)` (`Review` with TF-IDF classifier margins & abstentions).
- `LocalIntelligence().assess_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> EvidenceAssessment`
  - `EvidenceSignal(id: UUID, source: Literal["citizen", "field_team", "hazard_feed"], observed_at: datetime, independent_source_key: str, supports_claim: bool)` — requires timezone-aware UTC `observed_at` and `as_of`.
  - Returns `EvidenceAssessment(confidence: float, reasons: tuple[str, ...])`. Use `fuse_evidence(signals, as_of=as_of)` for contradiction/stale/correlated IDs.

### Decision Engine (`decision_engine/interfaces.py`, `phase3.py`, `allocation.py`, `routing.py`, `priority.py`, `silent_zones.py`, `simulation.py`)
- **Priority (`Phase2Engine` / `assess_priority`):**
  - Frozen port: `Phase2Engine(context: PriorityContext | None = None).calculate_priority(assessment: PriorityInput) -> Priority`
  - Missing inputs: `assess_priority(PriorityCase(...))` sets `score=None` and populates `score_range=(lower, upper)` and `missing_inputs`. Callers catching `IncompletePriority` on `.to_contract()` must retain `emergency_review` outside numerical ranking without substituting `0`.
- **Silent zones (`Phase2Engine` / `detect_silent_zones` / `assess_zone`):**
  - Frozen port: `detect_silent_zones(villages: tuple[VillageSnapshot, ...], *, as_of: datetime) -> tuple[SilentZone, ...]`
  - Supply ALL villages in the incident (left join so 0-report villages like Reed Crossing and Silt Hollow are included); never pass `potential_silent_zone_ids` into algorithm inputs.
- **Allocation (`Phase3Engine` / `plan_allocations`):**
  - Frozen port: `Phase3Engine(constraints=Constraints(...), method="priority").recommend_allocations(demands: tuple[Demand, ...], stock: tuple[Stock, ...]) -> tuple[Allocation, ...]`
  - Helpers: `outstanding_demand(gross, reserved=..., fulfilled=...)`, `available_stock(sku, on_hand=..., reserved=...)`.
  - Pass `Constraints(requests=(RequestInfo(...), ...), reachable=frozenset(...), capacity=..., unit_loads=...)`.
  - Pure advisory only: recheck stock and eligibility inside a DB write transaction (`BEGIN IMMEDIATE`) before creating any `Reservation`.
- **Routing (`Phase3Engine` / `plan_route`):**
  - Frozen port: `Phase3Engine(route_options=RouteOptions(...)).calculate_route(request: RouteRequest) -> Route`
  - Detailed review: `plan_route(request, options=options) -> RouteReview` (`primary`, `alternative`, `excluded`).
  - Map `decision_engine.routing.UnknownEndpoint` to HTTP `404`. Unreachable destinations return `Route("unreachable", (), None, reasons)`.
- **Simulation (`decision_engine/simulation.py`):**
  - `FloodSimulation(seed: int = 1729)`: supports `snapshot()`, `reset()`, `increase_severity()`, `change_connectivity()`, `set_available()`, `reduce_inventory()`, `set_road()`, `disconnect()`, `new_emergency()`, `add_conflicting_reports()`, `route_to()`. Synthetic in-memory exercise only; never mutates operational DB tables.
