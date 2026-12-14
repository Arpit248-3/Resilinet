# ResiliNet · Responder Mobile Workspace Plan

**Gate:** Per Stage 6 governance, a production-connected Responder PWA screen awaits backend integration of `GET /api/v1/inventory/reservations` and joint OpenAPI v0.2 approval for mission acknowledgement + foreground GPS telemetry (`docs/OPENAPI_V0_2_PROPOSAL.md`). No fake missions or synthetic moving responder markers will be shipped.

---

## 1. Role Boundaries & Capabilities
Only users authenticated with `role == "responder"` (`Token.role`) scoped to the active `incident_id` access `#responder`:

| Capability | Wire Contract Basis | Offline Queue & Safety Rules |
| --- | --- | --- |
| **Responder Availability Toggle** | Proposed v0.2 profile status (`available` / `on_mission` / `off_duty`) | Explicit user action only; cleared/suspended on sign-out. |
| **Assigned Missions List** | Existing v0.1 `GET /api/v1/inventory/reservations` (`responder_id == actor_id`) | Displays depot pickup, destination village + lat/lng, SKU & quantity, and route status from `POST /api/v1/routes/calculate`; hides all other responders' assignments. |
| **Mission Acknowledgement & Progress** | Proposed v0.2 `PATCH /api/v1/missions/{reservation_id}/status` (`acknowledged -> en_route -> arrived`) | Optimistic UI blocked until accepted or safely queued; strictly enforces valid forward transitions. |
| **Consent-Based Foreground GPS Sharing** | Proposed v0.2 `POST /api/v1/responders/telemetry` | Uses explicit **`Start sharing location`** / **`Stop sharing location`** toggle driving `navigator.geolocation.watchPosition` in the **foreground only**; banner explicitly warns tracking pauses if the phone locks or browser backgrounds. |
| **Location Accuracy & Freshness** | `{ latitude, longitude, accuracy_m, observed_at, age_seconds }` | Rejects invalid coords (`|lat|>90`, `|lng|>180`, `accuracy<=0`); shows `±accuracy m` and last server receipt time. |
| **Offline Field Update Queue** | Extends Dexie partition cleanly (`resilinet-responder-<apiBase>`) for bounded (`<= 20` telemetry samples, latest-timestamp preserved + monotonic mission/road events) | Retains `road.status_reported` (`RoadEvent`) and `delivery.recorded` (`DeliveryEvent`) across offline drops using identical UUIDs (`sync.ts`). |
| **Delivery Completion Statement** | Existing v0.1 `POST /api/v1/sync/events` (`delivery.recorded` + `DeliveryProof`) | Signs canonical `ResiliNet.delivery.v1\n...` bytes with responder's Ephemeral/Device key only after confirmation (`Physical delivery` remains distinctly audited). |
