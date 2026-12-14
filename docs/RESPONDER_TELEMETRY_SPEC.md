# Responder Identity, Availability & Foreground GPS Telemetry Specification

Status: Implemented and verified on branch `feat/backend-final` (Migration `0009`, `backend/responders.py`, `backend/responder_routes.py`).

## 1. Role Mapping & Authorization Boundaries

- Backend RBAC uses `"volunteer"` in `access_grants` / `memberships`, corresponding directly to "Responder" in Arpit's responder workspace UI and Android application.
- Self-service responder endpoints (`/responders/me/*`, `/responders/telemetry`) allow roles `("volunteer", "coordinator")` and **always derive responder identity strictly from the verified JWT bearer token** (`identity.user`). Any client-supplied user ID override is rejected (`422 extra_forbidden` or ignored).
- Mission read/update endpoints enforce object-level ownership (`assignments.user_id == actor.user` for `"volunteer"`), returning `404 not_found` to unrelated volunteers and `409 assignment_reassigned` if the caller previously held the assignment before reassignment.
- Coordinator fleet view (`GET /api/disasters/{disaster_id}/responders/positions`) is strictly restricted to `"coordinator"` (`403 forbidden` for `"volunteer"` and `"citizen"`).

## 2. Consented Foreground-Only Location-Sharing Lifecycle

```
[unavailable] ──POST /location-sharing/start──► [active]
      ▲                                            │ ▲
      │                               POST /stop   │ │ POST /start
      │                                            ▼ │
      └──────────────────────────────────────── [stopped]
```

- **Default state**: New responders start at `sharing_status = "unavailable"`, `availability = "available"`, with zero stored coordinates (`position_status = "unavailable"`).
- **Explicit activation**: `POST /responders/me/location-sharing/start` sets `sharing_status = "active"` and increments monotonic `sharing_seq`. Coordinates remain `"unavailable"` until a valid GPS ping is ingested — no synthetic locations are ever generated.
- **Foreground-only policy**: The Android / Web client must capture telemetry ONLY when the user has actively opted in (`location-sharing/start`) and only while active in foreground (or queued briefly from an active session before pressing Stop).
- **Monotonic Stop Barrier (`sharing_stopped_at`)**:
  - `POST /responders/me/location-sharing/stop` records `sharing_stopped_at = max(now, min(observed_at, now))` and sets `sharing_status = "stopped"`.
  - If `clear_latest = true`, stored `latest_latitude`, `latest_longitude`, `latest_accuracy_m`, `latest_observed_at`, and `latest_received_at` are cleared cleanly (`position_status = "sharing_stopped"`).
  - Delayed/buffered telemetry samples arriving after `stop` (with `sharing_status == "stopped"` OR `observed_at <= sharing_stopped_at`) are recorded in the bounded log with `accepted_as_latest = false`, `rejection_reason = "sharing_stopped"`, HTTP `200` `status = "rejected_sharing_stopped"`, and **never revive `sharing_status = "active"` or overwrite `latest_*`**.
  - Samples submitted before explicit `start` (`sharing_status == "unavailable"`) are rejected with `409 sharing_inactive`.

## 3. Telemetry Ingestion & Validation (`POST /api/disasters/{disaster_id}/responders/telemetry` & `/api/sync`)

### Accepted Fields (`TelemetrySubmitRequest`)

| Field | Type | Constraints |
| --- | --- | --- |
| `schema_version` | `int` | Literal `1` |
| `event_id` | `UUID` | Client-generated stable UUID per GPS fix |
| `assignment_id` | `UUID \| null` | Optional; must exist in disaster and belong to caller if `"volunteer"` |
| `latitude` | `float` | Finite, `-90.0 <= latitude <= 90.0` |
| `longitude` | `float` | Finite, `-180.0 <= longitude <= 180.0` |
| `accuracy_m` | `float` | Finite, `0.0 <= accuracy_m <= 1_000_000.0` |
| `observed_at` | `AwareDatetime` | Must include TZ offset; rejected (`422 future_timestamp`) if `> server_now + 120s` |
| `sharing_active` | `bool` | Default `true`; if `false`, rejected cleanly without updating latest position |

### Out-of-Order & Idempotency Rules

1. **Idempotency (`responder_telemetry_idempotency`)**: Immutable table keyed by `(disaster_id, event_id)` storing `user_id` and `SHA-256` canonical payload digest. Retrying with identical payload returns stored result (`status = "duplicate"`). Reusing `event_id` with different payload or user raises `409 conflict`.
2. **Monotonic Ordering**: If `sharing_status == "active"` and an incoming valid sample has `observed_at <= profile.latest_observed_at`, it is recorded as `accepted_as_latest = false`, `status = "ignored_stale"`, preserving newer coordinates already held.
3. **Bounded Retention Window (`<= 50` samples)**: `responder_telemetry_events` prunes older entries per `(disaster_id, user_id)` beyond the newest `50` samples by `(received_at DESC, event_id DESC)` to prevent unbounded location history retention.
4. **Log Privacy**: Server structured logs (`logs.record`) and `audit_events` (`trace`) log `responder.telemetry` with `(disaster_id, user_id)` only and **never emit raw latitude/longitude/accuracy values**.

## 4. Honest Freshness Classification (`classify_position_status`)

Age is computed defensively against device clock skew as:
`age_seconds = max(0, int((cutoff - min(latest_observed_at, latest_received_at)).total_seconds()))`

| Condition | `position_status` | Coordinator UI Meaning |
| --- | --- | --- |
| No stored coordinates & `sharing_status == "stopped"` | `"sharing_stopped"` | Responder paused sharing and cleared coordinates |
| No stored coordinates otherwise | `"unavailable"` | Sharing not started or no sample received yet |
| Coordinates present & `sharing_status == "stopped"` | `"sharing_stopped"` | Historical last fix captured before sharing stopped |
| `sharing_status == "active"` & `age_seconds <= 120` | `"fresh"` | Live foreground telemetry (`<= 2m` old) |
| `sharing_status == "active"` & `120 < age_seconds <= 300` | `"stale"` | Aging fix (`2–5m` old; warn before dispatch reliance) |
| `sharing_status == "active"` & `age_seconds > 300` | `"last_known"` | Stale/offline fix (`> 5m` old; do NOT treat as live tracking) |

## 5. Offline Batch Flush via `POST /api/sync`

Offline Android/Web queues can flush buffered responder GPS samples (`<= 20` recommended; `/api/sync` allows up to `50` items/batch) by including items with `"event_type": "telemetry"` in `SyncRequest.events`. Anonymous requests for telemetry items fail with per-item `status = "authentication_required"` (`error_code = "unauthorized"`).

## 6. Mission State Machine (`assignment_mission_states`)

- Initial state on allocation approval/reservation: `assigned`.
- Explicit transitions:
  - `assigned` ──(`POST .../assignments/{id}/acknowledge`)──► `acknowledged` (does **NOT** mark inventory picked up)
  - `acknowledged` ──(`POST .../assignments/{id}/mission-status`, `status="en_route"`)──► `en_route` (enforces `_verify_dispatch_route_gate` whenever route state/graph exists; blocked/stale routes return `409`)
  - `en_route` ──(`POST .../assignments/{id}/mission-status`, `status="arrived"`)──► `arrived` (does **NOT** mark relief delivered or deduct custody)
- Coordinated custody synchronization:
  - `fully_delivered` lifecycle transition sets `mission_status = "completed"`.
  - `cancelled` / `failed` / `returned` sets `mission_status = "cancelled"`.
  - `reconciliation_required` sets `mission_status = "reconciliation_required"`.
  - `PUT .../assignments/{id}/owner` updates `owner_user_id` atomically and resets active non-terminal missions (`assigned`/`acknowledged`/`en_route`/`arrived`) back to `assigned`.
