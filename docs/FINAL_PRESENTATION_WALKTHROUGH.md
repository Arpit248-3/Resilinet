# ResiliNet Presentation Walkthrough (3-Minute & 7-Minute Scripts)

## Ground Rules During Live Demo
- Always state clearly that the exercise uses fictional flood drill data (`Synthetic flood drill · cd5601cb`) combined with real OpenStreetMap street geometry (`© OpenStreetMap contributors, ODbL`).
- Keep physical phone report `fb7247b3` intact during coordinator walkthroughs.

---

## Quick 3-Minute Flow (Core Thesis + Live Prototype + V3 Innovations)

1. **Offline Citizen PWA & Mobile Verification (`http://127.0.0.1:4180/#citizen`)**:
   - Point out the 3 mobile tabs (`SOS & My Requests`, `Verify QR receipt`, `Corroboration`) and honest non-mesh / non-upvote disclosures.
   - Show an offline-capable report (or `fb7247b3` on the synced coordinator dashboard), highlighting client UUIDv4 preservation and IndexedDB durability.
2. **Command Center & Real Indian Geography (`http://127.0.0.1:4180/#operations`)**:
   - Show **`AI: ready · Queue: idle · Signer: ready`**, the WGS84 map badge (`REAL GEOGRAPHY — BENGALURU OSM (ODbL)`), **Map layers** toggle (Bengaluru OSM streets, hazards, responder GPS + accuracy radius circles, silent-zone beacons), and **Reed Crossing** silent-zone alert.
3. **Real South Bengaluru OSM Detour (`#simulation` → `Bengaluru OSM Routing`)**:
   - Switch to **`Simulation lab`** → **`Bengaluru OSM Routing`**. Show real OSM corridor route `1208.8 m` along `Kenchenahalli Main Road` / `Janankshi Layout` / `80 Feet Road`.
   - Click **`Simulate blocking Residential road connector (way 172671171)`** and highlight the recalculated `1330.6 m` detour via `2nd Cross Road` and `Pattanagere`, with `REAL GEOGRAPHY — SIMULATED DISASTER EXERCISE` clearly disclosed.
4. **Live AI Intelligence & Mass SOS Clustering (`#intelligence` / `#incidents`)**:
   - Run **Live SOS intelligence tester** (`sos-en-v2` + `StructuredLocation`) to prove subgroup separation and explicit water exhaustion handling.
   - Explain `candidate-cluster-v1` (bounded diameter anti-chaining, never summing population estimates across redundant witness reports, human confirm-first clustering).

---

## Detailed 7-Minute Walkthrough

1. **Offline Resilience & Phone Evidence**: Walk through Citizen PWA IndexedDB queueing, Service Worker shell reload (`41` Playwright specs verified), and idempotent replay (`POST /api/sync/events`).
2. **Privacy-Safe Incident Triage & Clustering (`#incidents`)**: Inspect `fb7247b3` sanitized preview (`Urgency 90%`, `Confidence 50%`), **Advisory candidate cluster review**, and **`Load operational detail`** separation of unverified device GPS vs reported incident landmarks.
3. **Silent-Zone Detection (`#silent-zones`)**: Point to **`Reed Crossing · High-risk silent zone`** (`0` reports, high hazard `0.95`, connectivity `0.01`): *Missing reports establish neither safety nor confirmed casualties.*
4. **Fairness Comparison Under Scarcity (`#simulation`)**: Compare **FCFS vs Priority** across the 12 Python-verified presets AND click **`Run live Python simulation`** (`POST /simulation/run`, `persisted: false`) for real-time recalculation.
5. **Cryptographic Ed25519 QR Verification (`#verification` & `#citizen`)**:
   - Explain **Format A (Self-contained Ed25519 + RFC 8785 JCS)** vs **Format B Reference URI**, plus `.resilinet-receipt.json` export.
   - Show how citizen/coordinator verifiers import a signed QR PNG or JSON offline, verify signature math against cached `/api/disasters/{id}/keys` public keys (`Offline Ed25519 signature VALID`), and immediately reject a `+1` tampered quantity — while clearly separating cryptographic record integrity from independent physical handover proof.

---

## Consolidated Physical Motorola Edge 60 Pro Checklist (When USB Connected)

Follow `docs/LIVE_GPS_VERIFICATION.md` (`adb devices` → `adb reverse tcp:4180 tcp:4180`):
1. Confirm `fb7247b3` intact on `#citizen` (`My requests`).
2. Test responder live location start/stop (`#missions` / `#responder`) and confirm marker + GPS `±m` accuracy ring on coordinator `#operations`.
3. Scan/upload a signed receipt QR offline inside Citizen PWA **`Verify QR receipt`** tab.
