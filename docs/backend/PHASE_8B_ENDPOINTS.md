# ResiliNet Phase 8B Backend Endpoints & Integration Contract

**Branch:** `feat/backend-final`  
**Schema version:** `1` (`schema_version: 1`)  
**Scope:** Extension of the hardened `/api/*` and `/api/disasters/{disaster_id}/*` operational API connecting Arpit's Phase 8A intelligence improvements (`intelligence/interfaces.py::StructuredLocation`, `sos-en-v2`), authorized report previews, responder telemetry/missions, live AI/simulation, geographic routing, and subsystem health/readiness probes.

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

## 3. Responder Identity, Missions & Foreground Telemetry (`/api/disasters/{disaster_id}/*`, aliases under `/api/*`)

*(Audit/hardening continues in M3–M4; currently active schema baseline `0009`:)*

| Method & Path | Role | Request / Query | Response Summary |
| --- | --- | --- | --- |
| `GET /responders/me/profile` | `volunteer`, `coordinator` | Scoped path/query | `ResponderProfileView` (`availability`, `sharing_status`, `sharing_seq`, `position_status`, last fix) |
| `PUT /responders/me/availability` | `volunteer`, `coordinator` | `{schema_version: 1, availability}` | Updated `ResponderProfileView` |
| `POST /responders/me/location-sharing/start` | `volunteer`, `coordinator` | `LocationSharingStartRequest` | Activates foreground sharing (`sharing_status: "active"`) |
| `POST /responders/me/location-sharing/stop` | `volunteer`, `coordinator` | `LocationSharingStopRequest` (`clear_latest?`) | Monotonic `sharing_stopped_at` barrier |
| `POST /responders/telemetry` | `volunteer`, `coordinator` | `TelemetrySubmitRequest` (also `POST /api/sync` `event_type: "telemetry"`) | `TelemetryIngestResult` (`accepted`, `duplicate`, `ignored_stale`, `rejected_sharing_stopped`) |
| `GET /responders/positions` | `coordinator` ONLY | Optional `volunteer_id`, `include_stopped` | `ResponderPositionsResponse` (`fresh`, `stale`, `last_known`, `sharing_stopped`, `unavailable`) |
| `GET /missions`, `GET /missions/{assignment_id}` | Assigned `volunteer` or `coordinator` | Optional `volunteer_id`, `mission_status` | `MissionListResponse` / `MissionView` (`items`, `incident_location`, `destination_location`, `route_status`) |
| `POST /assignments/{assignment_id}/acknowledge` | Assigned `volunteer` or `coordinator` | `MissionAckRequest` | Moves `assigned -> acknowledged` (no auto-pickup) |
| `POST /assignments/{assignment_id}/mission-status` | Assigned `volunteer` or `coordinator` | `MissionStatusRequest` (`en_route`, `arrived`) | Route-gated transition (`en_route` checks `_verify_dispatch_route_gate`) |

---

## 4. Geographic Routing & Road Network (`/api/disasters/{disaster_id}/*`)

*(Audit/hardening continues in M5:)*

- `PUT /roads/nodes/{node_id}` & `PUT /roads/edges/{road_id}` (`coordinator`): store directed NetworkX topology vertices, coordinates, optional multi-vertex `polyline`, `way_id`, `road_name`.
- `GET /roads/graph` (`volunteer`, `coordinator`): returns vertices, directional edges, stitched polylines (`geometry_status: "polyline" | "straight_endpoints"`), graph/hazard versions, and `simulation_mode`.
- `GET /roads/nearest` / `/api/roads/nearest` (`volunteer`, `coordinator`): nearest road graph nodes within `max_distance_m`.
- `PUT /assignments/{assignment_id}/route-target`, `POST /routes`, `GET /routes/{assignment_id}`, `POST /routes/{assignment_id}/acknowledge`: versioned hazard-aware NetworkX routing returning stitched `geometry_points`, excluded blocked edges, `no_feasible_route` when disconnected, and staleness detection on graph/hazard updates.

---

## 5. Dynamic Disaster Simulation (`POST /api/disasters/{disaster_id}/simulation/run` & `/api/simulation/run`)

*(Audit/hardening continues in M6:)*

- **Role:** `coordinator` ONLY (`simulation_only: true`, `persisted: false`).
- Delegates to `decision_engine.orchestrator.run_live_simulation` with real `intelligence.review_sos` and `intelligence.fuse_evidence`. Preserves zero mutation of SQLite operational tables.

---

## 6. Health, Liveness & Readiness Probes

- `GET /api/health/live`: process liveness `{ "status": "alive" }` (never depends on DB or optional engines).
- `GET /api/health` & `GET /api/health/ready`: checks DB readiness (`database`), plus optional component status (`intelligence`, `routing`, `signing`: `"ready"` or `"degraded"`). Returns HTTP `503` ONLY when DB/schema is unavailable or unmigrated. *(Audit/expansion continues in M7.)*
- `GET /api/v1/health`: legacy compatibility probe preserved (`getHealth`).
