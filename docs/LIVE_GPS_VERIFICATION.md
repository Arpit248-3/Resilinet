# Foreground Responder Live GPS Telemetry & Accuracy Verification

## Implemented Backend & UI Capabilities

- **Backend APIs (`M3` / `M4`, Himanshu):**
  - `GET /api/disasters/{disaster_id}/responders/me/profile`
  - `PUT /api/disasters/{disaster_id}/responders/me/availability`
  - `POST /api/disasters/{disaster_id}/responders/me/location/start`
  - `POST /api/disasters/{disaster_id}/responders/me/location` (bounded accuracy/bounds validation)
  - `POST /api/disasters/{disaster_id}/responders/me/location/stop`
  - `GET /api/disasters/{disaster_id}/responders/positions` (authorized coordinator visibility)
- **Responder PWA & Offline Queue (`frontend/src/screens/Responder.tsx`, `frontend/src/screens/Operations.tsx`, `frontend/src/responderQueue.ts`):**
  - Explicit operator consent toggle (`Start sharing location` / `Stop sharing location`).
  - Chronological bounded offline queue (`MAX_TELEMETRY_QUEUE = 20`) discarding out-of-order stale points safely.
  - Strict validation rejecting out-of-range coordinates (`|lat| > 90`, `|lon| > 180`, `NaN`, non-positive accuracy).
- **Coordinator Map Visualization (`frontend/src/components/OperationsMap.tsx`):**
  - Renders live responder pins (`fresh` teal, `stale` amber, `stopped/unknown` slate).
  - Draws proportional **GPS accuracy uncertainty radius circles** (`L.circle(..., { radius: Math.max(5, accuracy_m) })`).
  - Tooltips expose freshness status (`age_seconds` and `±X m` accuracy) and toggle cleanly inside `"Map layers"` (`Responder GPS & accuracy rings`).

## Verification Status Summary

- **Automated Verification:**
  - `tests/test_gps_telemetry_missions.py` verifies live start/post/stop telemetry state, bounded age freshness computation, stale status transitions, and coordinator access controls.
  - `frontend/tests/preintegration.spec.ts` verifies responder geolocation consent flow, bounded 20-entry chronological queue ordering, coordinate validation, and clean location-stop transition.
- **Physical Device Status:**
  - Current USB check (`adb devices -l`) reports zero connected physical devices (`error: no devices/emulators found`), so live volunteer GPS movement trials on the physical **Motorola Edge 60 Pro** could not be executed in this session and are **not claimed as live-walked**.

## Consolidated Physical Motorola Edge 60 Pro Acceptance Checklist

When reconnecting the Motorola Edge 60 Pro via USB for live mentorship/post-presentation validation:

1. **Restore USB Forwarding:** `adb devices` (confirm `authorized`) -> `adb reverse tcp:4180 tcp:4180` (preserve `tcp:4173` fallback).
2. **Citizen Offline GPS + Sync:** Open `http://127.0.0.1:4180/#citizen` → Tap `Capture device GPS` → Toggle Airplane Mode / remove forwarding → Submit **fictional** SOS report → Verify IndexedDB persistence + UUID across reload → Reconnect and confirm `Received by server` + SQLite count increment.
3. **Responder Live GPS Tracking:** Open `http://127.0.0.1:4180/#responder` (or Missions `#missions` as responder `field`) → Accept geolocation prompt → Tap `Start sharing location` → Walk ~30 m outdoors / wait for fix update → Observe fresh teal marker + GPS `±m` accuracy circle moving on Laptop Coordinator `http://127.0.0.1:4180/#operations`.
4. **Stop Sharing & Stale Behavior:** Tap `Stop sharing location` on handset → Confirm coordinator marker reflects stopped/stale state cleanly without fake extrapolated movement.
5. **Offline QR Scan Check:** Open Citizen `#citizen` → `Verify QR receipt` → Scan/upload delivery QR while in Airplane Mode → Confirm `Offline Ed25519 signature VALID` against synced key cache and rejection when quantity is altered.
