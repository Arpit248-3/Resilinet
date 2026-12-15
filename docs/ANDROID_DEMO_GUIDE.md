# ResiliNet · Android PWA Setup & Physical Device Demonstration Guide

**Implementation Choice:** ResiliNet uses an installable Progressive Web App (`manifest.webmanifest`, `dist/sw.js`, Dexie IndexedDB) inside `frontend/` rather than a separate native Android codebase.

## 1. Citizen Mobile Capabilities Implemented
- **Permission-Based Device GPS Capture + Manual Fallback ([Citizen.tsx](../frontend/src/screens/Citizen.tsx)):**
  - `Capture device GPS` uses `navigator.geolocation.getCurrentPosition({ enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 })`.
  - Declined permissions, timeouts, or indoor GPS failures degrade gracefully without blocking manual area selection (`Where are you?`).
  - Captured coordinates (`latitude`, `longitude`, `accuracy_m`, `captured_at` UTC) persist locally inside Dexie (`resilinet-flood-demo`) alongside the SOS outbox entry (`gps` property) while keeping the outbound `ReportEvent` schema strictly conforming to `contracts/openapi.yaml`.
  - Optional checkbox (`Include rounded GPS coordinates in report text`) safely attaches readable coordinates inside the text body.
- **PWA Standalone Installation ([main.tsx](../frontend/src/main.tsx), [manifest.webmanifest](../frontend/public/manifest.webmanifest)):**
  - Includes cached `192×192` and `512×512` PNG app icons (`purpose: "any maskable"`) and `beforeinstallprompt` install button in Citizen view when offered by Chromium.

## 2. Why Phone-to-Laptop Networking Requires Explicit Configuration
- **Important Constraint:** On an Android phone, `http://127.0.0.1:4173` refers to **the phone itself**, not the laptop! Furthermore, Android Chrome **blocks** Service Workers (`navigator.serviceWorker`) and Geolocation (`navigator.geolocation`) on plain `http://192.168.x.x` LAN IPs because non-localhost HTTP is NOT a secure context.
- **Recommended Solution (USB ADB Port Forwarding — Secure Context Preserved):**
  Connecting the Android phone to the laptop via USB maps `http://127.0.0.1:4173` and `http://127.0.0.1:8000` on the phone directly to the laptop's loopback interface, which Android Chrome treats as a valid secure context for Service Workers, IndexedDB, Web Crypto, and Geolocation!

## 3. Exact Reproducible Android USB Demo Steps (Windows PowerShell)
1. Enable **Developer Options → USB Debugging** on the Android handset and connect via USB cable (accept the RSA debugging prompt on the phone).
2. Verify device connection from PowerShell:
   ```powershell
   adb devices
   ```
3. Forward both frontend (`4173`) and future backend (`8000`) ports from phone loopback to laptop loopback:
   ```powershell
   adb reverse tcp:4173 tcp:4173
   adb reverse tcp:8000 tcp:8000
   ```
4. Build and start the ResiliNet production PWA preview on the laptop:
   ```powershell
   Set-Location frontend
   npm.cmd run build
   npm.cmd run preview -- --host 127.0.0.1 --port 4173 --strictPort
   ```
5. On the Android phone in Google Chrome, open `http://127.0.0.1:4173/#citizen`:
   - Confirm **`Ready offline`** appears in teal, then tap **`Install app`** (or Chrome menu → *Install app*).
   - Grant location permission when tapping **`Capture device GPS`** (or verify fallback if declined).
   - Enable **Airplane Mode** on the phone, submit an SOS, force-close/reload Chrome while offline, confirm the UUID and GPS capture persist in IndexedDB, then disable Airplane Mode to watch automatic replay against the laptop preview server (`exercise.ts` until FastAPI is integrated).

## 4. Physical Device Verification Record
- **Browser Emulation (`PASS`):** Verified in Chromium Playwright (`frontend/tests/offline.spec.ts:250` at `390×844` mobile & geolocation API mock).
- **Physical Android Handset (`PASS` — PWA Shell, Hardware GPS, Offline Persistence & Exercise Sync):**
  - **Device:** Motorola Edge 60 Pro (Android 17) over USB reverse tunnel (`adb reverse tcp:4173 tcp:4173`) on consistent origin `http://127.0.0.1:4173/#citizen` (exact device serial and GPS coordinates omitted for privacy).
  - **Service Worker & Standalone PWA:** Installed cleanly and activated `resilinet-shell-5e7ac11519ea66afe825`.
  - **Hardware GPS Capture:** Observed real device GPS acquisition reporting `±14 m` accuracy, retained in IndexedDB and payload text (`has_gps: true`) across genuine offline Airplane Mode isolation.
  - **Offline Retention, Recovery & Duplicate Prevention:**
    - `b3f875f0`: previously acknowledged (`committed` at `2026-12-14T07:08:57.776Z`).
    - `657dae7c`: created offline (`Pending synchronization`, `0` prior attempts), survived offline state, auto-synchronized on USB reconnect (`attempts: 1`, `committed` at `2026-12-14T08:10:02.933Z`).
    - `8b3f95d7`: created offline with `±14 m` hardware GPS metadata, survived `2` failed sync attempts while disconnected (`Pending synchronization`), then automatically recovered and committed on reconnect (`attempts: 3`, `committed` at `2026-12-14T08:10:02.933Z`).
    - Replay check against the live exercise server returned HTTP `200` with `status: "replayed"` and byte-identical `committed_at` across all three UUIDs, while altered-body replay triggered `state_conflict`.
  - **FastAPI Backend Disclosure:** These sync acknowledgements confirm Vite's in-memory loopback exercise server (`exercise.ts`); durable SQLite FastAPI persistence remains **pending backend integration**.
