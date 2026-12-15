# Live Intelligence Inspection & Custom Scenario Simulation API

Status: Implemented and verified on branch `feat/backend-final` (`backend/live_ops.py`, `backend/live_routes.py`).

Both endpoints delegate directly to Arpit's unmodified intelligence (`intelligence.review_sos`, `intelligence.fuse_evidence`) and decision-engine (`decision_engine.orchestrator.run_live_simulation`) modules inside `BoundedEngineRunner` with per-account rate limiting and zero SQLite database mutations.

## 1. Live Arbitrary SOS Analysis (`POST /api/disasters/{disaster_id}/intelligence/analyze` & `/api/intelligence/analyze`)

- **Authorization**: Active `"volunteer"` or `"coordinator"` member in `disaster_id` (`401`/`403`/`404` on invalid membership or citizen access).
- **Operational Guarantee**: `advisory_only: true`, `persisted: false`. Does **not** insert rows into `reports`, `sos_events`, `jobs`, or `incidents`.
- **Degraded Behavior**: If `intelligence` raises an unexpected error or times out inside `BoundedEngineRunner`, returns `503 engine_unavailable` — never synthesizes fallback scores.

### Request Schema (`LiveAnalyzeRequest`)

```json
{
  "schema_version": 1,
  "text": "No rescue needed, but two children need drinking water. Main road is blocked.",
  "locale": "en-IN"
}
```

Constraints: `text` length `1..4000` (must contain non-whitespace), `locale` length `2..32` (default `"en-IN"`), `extra="forbid"`.

### Response Fields (`LiveAnalyzeResponse`)

- `advisory_only` (`true`), `persisted` (`false`), `disaster_id`
- `engine_version` (`sos-en-v1`), `classifier_version`
- `urgency_signal` (`float`), `people_estimate` (`int | null`)
- `needs` (`string[]`), `categories` (`string[]`), `findings` (`{field, status, snippet, start, end, reason, count, unit}[]`)
- `unknown_fields` (`string[]`), `contradictions` (`string[]`), `review_reasons` (`string[]`), `requires_review` (`bool`)
- `classifier_labels` (`string[]`), `classifier_coverage` (`float | null`), `classifier_abstention` (`string | null`)
- `reasons` (`string[]`), `limitations` (`string`)

---

## 2. Dynamic Custom Scenario Simulation (`POST /api/disasters/{disaster_id}/simulation/run` & `/api/simulation/run`)

- **Authorization**: Active `"coordinator"` ONLY (`403 forbidden` for `"volunteer"` and `"citizen"`).
- **Operational Guarantee**: `simulation_only: true`, `persisted: false`. Executes Arpit's in-memory `run_live_simulation` against `LiveScenarioSpec` with wired `review_sos` and `fuse_evidence` callbacks. Does not alter operational DB inventory, incidents, routes, or hazards.
- **Validation**: All arrays are bounded (`hazard_overrides` <= 100, `sos_injections` <= 50, `road_states` <= 200, `evidence_signals` <= 200); finite numbers enforced; unknown seed village/road/SKU identifiers rejected with `422 invalid_request`.

### Request Schema (`LiveSimulationRequest`)

```json
{
  "schema_version": 1,
  "seed": 1729,
  "capacity": 80,
  "max_hazard": 0.9,
  "hazard_overrides": [],
  "connectivity_overrides": [],
  "inventory_available": [],
  "sos_injections": [
    {
      "village_id": "<canonical-village-uuid>",
      "text": "20 people trapped in flood need water and medical aid",
      "locale": "en-IN",
      "sku": "water",
      "quantity": 20
    }
  ],
  "conflicting_villages": [],
  "road_states": [
    { "road_id": "<canonical-road-uuid>", "blocked": true }
  ],
  "extra_demands": [],
  "evidence_signals": [
    {
      "village_id": "<canonical-village-uuid>",
      "signal": {
        "id": "<signal-uuid>",
        "source": "field_team",
        "observed_at": "2026-12-14T09:00:00Z",
        "independent_source_key": "field-alpha",
        "supports_claim": true
      }
    }
  ],
  "priority_overrides": [],
  "unit_loads": null
}
```

### Response Fields (`LiveSimulationResponse`)

Returns exact serialized Arpit simulation output:
`disaster_id`, `simulation_only: true`, `persisted: false`, `as_of`, `input_sha256`, `elapsed_ms`, `provenance`, `warnings`, `snapshot`, `demands`, `priority_reviews`, `zone_reviews`, `evidence_reviews`, `sos_reviews`, `route_reviews`, `allocation_fcfs`, `allocation_priority`, and `briefing`.
