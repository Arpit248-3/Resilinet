# ResiliNet — Offline-First AI for Fair and Verifiable Disaster Relief

> **When networks fail, relief must continue.**  
> *SEVA FIRST Innovation Challenge 2026 — Prototype Release Candidate (`v0.5.0-demo`)*

ResiliNet is an offline-first, multi-stakeholder disaster operations platform combining edge-resilient PWA reporting, explainable natural-language SOS triage, silent-zone detection, fair allocation under scarcity, real Indian road-network routing, responder telemetry, and Ed25519 QR receipt verification backed by persistent FastAPI + SQLite WAL transactions.

---

## Key Capabilities & Verification Status

> *Warning: ResiliNet is a mentored hackathon prototype configured for synthetic disaster drills (`disaster_id = cd5601cb-79ba-4cc4-91c0-7dcaeeee0001`). It is **not** deployed for real-world emergency dispatch.*

| Domain | Verification Classification | Core Components |
| --- | --- | --- |
| **Offline Citizen PWA & Sync** | **Implemented & physically verified** (Motorola Edge 60 Pro + Playwright) | `frontend/src/screens/Citizen.tsx`, `frontend/src/outbox.ts`, IndexedDB + Service Worker, client UUIDv4 replay/conflict safety |
| **Explainable AI (`sos-en-v2`) & TF-IDF Second Opinion** | **Implemented & automated-tested** | `intelligence/sos.py`, `intelligence/classifier.py`, subgroup/exhaustion rules, `StructuredLocation` boundary |
| **Mass SOS Clustering (`candidate-cluster-v1`)** | **Implemented & automated-tested** | `intelligence/clustering.py` (bounded diameter anti-chaining, non-summation population), `IncidentWorkspace.tsx` |
| **Silent-Zone Detection & Priority Scoring** | **Implemented & automated-tested** | `decision_engine/silent_zones.py`, `decision_engine/priority.py` (6-factor explainable score + human override) |
| **Fair Allocation vs FCFS & Live Sandbox** | **Implemented & automated-tested** | `decision_engine/allocation.py`, `decision_engine/simulation.py`, `#simulation` 12 presets + `POST /simulation/run` |
| **Real South Bengaluru OSM Corridor & Detours** | **Implemented & automated-tested** | `datasets/bengaluru_osm_corridor.json` (`180` ways, `345` intersections, ODbL), `decision_engine/india_routing.py`, `BengaluruOsmPanel.tsx` |
| **Cryptographic Ed25519 QR & Offline Verification** | **Implemented & automated-tested** | `backend/trust_ops.py` (RFC 8785 + `ResiliNet.receipt.v1\n`), `frontend/src/lib/cryptoReceipt.ts` (WebCrypto Ed25519 + `jsqr`) |
| **Multi-Stakeholder Portal & RBAC** | **Implemented & automated-tested** | `#portal`, `#verify`, `#volunteer`, `#missions`, `#operations`, `#ngo`, `#medical`, `#shelter`, `#admin` (`backend/security.py`, `access_grants`) |
| **Responder Foreground GPS & Accuracy Rings** | **Implemented (live handset walk pending USB reconnect)** | `MissionWorkspace.tsx`, `OperationsMap.tsx` (`L.circle`), `responderQueue.ts`, `tests/test_gps_telemetry_missions.py` |
| **Wireless HTTPS LAN Access (`Caddy :8443`)** | **Implemented & TLS-verified locally** | `scripts/tls_ca.py`, `scripts/start_wireless_https.ps1` (Local Demo CA + SAN leaf TLS; Android over hotspot verified pending live phone) |
| **Native Android Nearby Mesh Relay / Voice & Photo OCR** | **Deferred (`P2`)** | No JDK/Gradle/Android `platforms/` or second handset available; honestly disclosed in `#citizen` & `docs/NEARBY_COMMUNICATION_STATUS.md` |

---

## Multi-Stakeholder Architecture (`#portal`)

Authentication and data scope are strictly enforced by FastAPI (`backend/security.py`) and SQLite `access_grants`:
- **Citizen (`#citizen`)**: Guest capability offline SOS queue, device GPS capture, offline QR receipt verification, status tracking.
- **Public Verifier / Auditor (`#verify`)**: Unauthenticated read-only verification against `GET /api/disasters/{id}/keys` & `POST /api/receipts/verify`, without citizen SOS exposure.
- **Community Volunteer (`#volunteer`)**: Uses `volunteer` RBAC (`field` account) to submit persisted field/hazard observations (`POST /hazards/observations`) and view assigned missions.
- **Field Responder (`#missions`)**: Mission custody lifecycle, route calculation/hazard updates, consented foreground GPS telemetry, delivery confirmation, and QR verification.
- **Emergency Coordinator & Logistics (`#operations`, `#logistics`)**: Sanitized report previews, cluster review, priority override, silent zones, FEFO lot management, allocations, and simulations (`demo` coordinator account).
- **Domain Views (`#ngo`, `#medical`, `#shelter`, `#admin`)**: Shared authorized views scoped cleanly under existing coordinator RBAC with explicit disclosures wherever multi-org tenancy, live clinical beds, or camp occupancy counters are outside the prototype database schema.

See [Multi-Stakeholder Permission Matrix](docs/STAKEHOLDER_PERMISSION_MATRIX.md).

---

## Repository Structure

```text
backend/            FastAPI app, Alembic SQLite persistence, RBAC, workers, Ed25519 trust engine
browser_tests/      Connected Chromium Playwright + real FastAPI E2E acceptance suites
contracts/          Frozen OpenAPI 3.1 contract & shared schemas/vectors
datasets/           Synthetic flood scenarios + South Bengaluru OpenStreetMap corridor (ODbL)
decision_engine/    Allocation, priority, silent zones, simulation, & India OSM NetworkX router
docs/               Verification reports, geographic provenance, walkthroughs & wireless guides
frontend/           React 19 + TypeScript + Vite PWA + Leaflet + Playwright/Axe suites
intelligence/       NLP extraction (`sos-en-v2`), TF-IDF classifier, evidence fusion & clustering
scripts/            Safe Windows startup (`start_integrated_demo.ps1`, `start_wireless_https.ps1`)
tests/              Backend integration, sync, telemetry, RBAC, and Ed25519 interop suites
```

---

## Quick Start (Integrated Local & Wireless Demo)

### Prerequisites
- Python 3.13 virtual environment (`venv-integration` or `.venv`) with dependencies installed
- Node.js + npm (`cd frontend && npm install`)
- Caddy v2 (`winget install CaddyServer.Caddy`) for single-origin wireless HTTPS (`port 8443`)

### 1. Start Full Integrated Stack (Preserves Existing SQLite DB & `:4173` Fallback)
```powershell
.\scripts\start_wireless_https.ps1
```
To stop only ResiliNet integration processes safely:
```powershell
.\scripts\stop_resilinet.ps1
```

### 2. Standalone Fixture Mode (No Backend Required)
```powershell
cd frontend
npm.cmd run build
npm.cmd run preview -- --host 127.0.0.1 --port 4173 --strictPort
```

---

## Automated Verification Commands

```powershell
# Intelligence, decision-engine, RBAC, telemetry & Ed25519 interop tests
python -m pytest intelligence decision_engine tests/test_stakeholder_rbac.py tests/test_trust_interop.py tests/test_gps_telemetry_missions.py -v

# Connected FastAPI + SQLite + browser E2E tests
python -m pytest browser_tests -v

# Frontend TypeScript check, build & standalone Playwright + WCAG Axe suite
cd frontend
npm.cmd run build
$env:PLAYWRIGHT_PORT='4185'; $env:PLAYWRIGHT_API_PORT='4186'; .\node_modules\.bin\playwright.cmd test --workers=1
```

---

## Documentation Index
- [Final Presentation Walkthrough](docs/FINAL_PRESENTATION_WALKTHROUGH.md)
- [Wireless Mobile Deployment Guide](docs/WIRELESS_MOBILE_DEPLOYMENT.md)
- [Multi-Stakeholder Permission Matrix](docs/STAKEHOLDER_PERMISSION_MATRIX.md)
- [India Geographic Data Provenance (ODbL)](docs/INDIA_GEOGRAPHIC_DATA_PROVENANCE.md)
- [QR Cryptographic Verification](docs/QR_CRYPTOGRAPHIC_VERIFICATION.md)
- [Collective Intelligence & Clustering](docs/COLLECTIVE_INTELLIGENCE_REPORT.md)
- [Live GPS Verification & Checklist](docs/LIVE_GPS_VERIFICATION.md)
- [Nearby Communication Honest Scope](docs/NEARBY_COMMUNICATION_STATUS.md)
- [Final Acceptance Matrix](docs/FINAL_ACCEPTANCE_MATRIX.md)
- [Final Test Report](docs/FINAL_TEST_REPORT.md)

## Team Ownership
- **Arpit**: `frontend/`, offline Citizen PWA, `intelligence/`, `decision_engine/`, Bengaluru OSM routing, client QR WebCrypto & clustering, wireless deployment scripts, and frontend/E2E verification.
- **Himanshu**: `backend/`, FastAPI APIs, SQLite/Alembic persistence, authentication/RBAC, sync/idempotency engines, reservations, delivery ledger, Ed25519 receipt signing workers, and backend suites.
