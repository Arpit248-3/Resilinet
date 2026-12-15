# ResiliNet Final Demonstration & Operating Walkthrough

## 1. Exact Commands & Live Access URLs

- **Start full stack (Backend + Workers + USB `:4180` + Wireless HTTPS `:8443`):**
  ```powershell
  .\scripts\start_wireless_https.ps1
  ```
- **Safe shutdown (preserves `phase7.sqlite3` & `:4173` fallback):**
  ```powershell
  .\scripts\stop_resilinet.ps1
  ```
- **Copy Coordinator password (`demo`) safely to Windows clipboard:**
  ```powershell
  .\scripts\copy_demo_password.ps1
  ```
- **Primary URLs (Active Session Verified IP `172.16.14.196`):**
  - Wireless Stakeholder & Connection QR Hub: `https://172.16.14.196:8443/#portal`
  - Wireless Citizen Offline PWA: `https://172.16.14.196:8443/#citizen`
  - Wireless Community Volunteer / Responder: `https://172.16.14.196:8443/#volunteer` · `https://172.16.14.196:8443/#missions`
  - Wireless Public Verifier: `https://172.16.14.196:8443/#verify`
  - Desktop Coordinator Dashboard (Localhost): `http://127.0.0.1:4180/#operations` (or `https://172.16.14.196:8443/#operations`)
  - Preserved Standalone Fixture Fallback: `http://127.0.0.1:4173/#command`

> **Wi-Fi Tip:** Currently the laptop's IP `172.16.14.196` is on shared Wi-Fi (`ARUBA-SBH-Wi-Fi`). Shared Wi-Fi networks often enable peer client isolation. For wireless phone presentation, turn on **Mobile Hotspot** on your phone or laptop, connect both devices to it, and re-run `.\scripts\start_wireless_https.ps1` — the script automatically updates TLS SANs and prints the fresh hotspot HTTPS link and Connection QR on `#portal`.

---

## 2. Three-Minute Executive Presentation

1. **Multi-Stakeholder Portal (`#portal`)**: Open `#portal`, show all **10 roles** mapped transparently to **backend-enforced FastAPI RBAC** (`Guest/Citizen`, `Public Verifier`, `Volunteer`, `Coordinator`), plus live Wireless HTTPS Connection QR (`Connection URL only`).
2. **Offline Citizen PWA & Wireless/USB Evidence (`#citizen` & `fb7247b3`)**: Highlight IndexedDB + client UUIDv4 persistence across Airplane Mode (`#citizen`), Citizen mobile tabs (`SOS`, `Verify QR receipt`, `Corroboration`), and preserved real phone submission `fb7247b3` on coordinator `#incidents`.
3. **Real South Bengaluru OSM Detour Routing (`#simulation` → `Bengaluru OSM Routing`)**: Show real ODbL streets (`180` ways / `345` intersections), baseline `1208.8 m` path via `Kenchenahalli Main Road` & `Janankshi Layout`, toggle `Simulate blocking Residential road connector (way 172671171)`, and watch recalculated detour (`1330.6 m` via `2nd Cross Road` / `Pattanagere`).
4. **Live AI (`sos-en-v2`), Silent Zone (`Reed Crossing`), & Ed25519 QR (`#intelligence` / `#verify`)**: Run **Live SOS intelligence** to prove subgroup non-confusion (`6` trapped vs `2` elderly) and explicit water shortage; open `#verify` to demonstrate Ed25519 QR offline signature verification + `+1` tampering rejection.

---

## 3. Seven-Minute Interconnected Stakeholder Walkthrough

1. **Citizen Offline SOS (`#citizen`)**: Capture device GPS (optional — manual area works too), save offline fictional SOS to IndexedDB, reconnect to sync cleanly (`POST /api/sync`).
2. **Volunteer Condition Observation (`#volunteer`, login `field`)**: Show `field` volunteer workspace restricted strictly by RBAC (try `#ngo` -> immediate backend-aligned RBAC notice), then submit persistent road/waterlogging observation (`POST /hazards/observations`).
3. **Coordinator Triage & Clustering (`#incidents`, login `demo`)**: Inspect sanitized report previews, confirm provisional group suggestions under **Advisory candidate cluster review**, and view **AI explanation provenance**.
4. **Silent-Zone Detection (`#silent-zones`)**: Point to **`Reed Crossing`** (`0` reports, high hazard `0.95`, `0.01` connectivity) — welfare check outreach recommended.
5. **NGO / Medical / Shelter / Logistics Coordination (`#ngo`, `#medical`, `#shelter`, `#logistics`)**: Review stock conservation (`Available`, `Reserved`, `In transit`, `Delivered`), compare FCFS vs Priority fairness in `#simulation`, and reserve relief supply safely (`demo`).
6. **Responder GPS, Custody & Signed Delivery QR (`#missions` → `#verification`)**: Enable consented foreground telemetry (`L.circle` uncertainty ring on map), record delivery, inspect Ed25519 signed QR receipt.
7. **Independent Audit Verification & Admin (`#verify` & `#admin`)**: Open `#verify` unauthenticated, import/scan signed receipt or QR PNG offline against cached `/keys`, show `Offline Ed25519 signature VALID`, click `Test tampered quantity (+1)` → rejected cleanly! Note clearly that digital receipts prove statement integrity, while physical handover still needs independent audit.
