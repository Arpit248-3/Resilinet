# Arpit · Frontend, Intelligence & Decision Engine Handoff

**Project:** ResiliNet — Offline-First AI for Fair and Verifiable Disaster Relief  
**Milestone:** December 15, 2026 Mentorship Presentation (Pre-Integration Milestone)  
**Branch:** `feat/arpit-development` (baseline commit `645ae1c`)  
**Rule of Truthfulness:** Distinguish synthetic scenario fixtures, offline browser persistence, and loopback test doubles from live server synchronization. In `backend/`, only `GET /api/v1/health` exists on this branch (`feat/arpit-development`); all remaining endpoints live on Himanshu's backend integration track.

## Implemented Arpit Modules

| Module | Implemented Files | Purpose |
| --- | --- | --- |
| **Intelligence (`intelligence/`)** | `sos.py`, `classifier.py`, `evidence.py`, `interfaces.py` | Natural-language SOS extraction (`sos-en-v1`), negation/uncertainty handling, local TF-IDF multi-label second opinion (`synthetic-en-tfidf-v1`), evidence fusion with source-key deduplication, conflict detection, and decay |
| **Decision Engine (`decision_engine/`)** | `priority.py`, `silent_zones.py`, `allocation.py`, `routing.py`, `simulation.py`, `experiments.py`, `phase3.py`, `interfaces.py` | Explainable 6-factor priority scoring (`0.30U + 0.25V + 0.15I + 0.15D + 0.10H + 0.05W`) + emergency override + incomplete bounds, silent-zone detection, FCFS vs Priority allocation under capacity/reachability constraints, hazard-aware NetworkX routing, `FloodSimulation`, and reproducible Phase 3 experiment export (`phase3-results.json`) |
| **Frontend Command Center (`frontend/`)** | `src/Console.tsx`, `src/screens/Command.tsx`, `src/screens/Intelligence.tsx`, `src/screens/Logistics.tsx`, `src/screens/Verification.tsx`, `src/components/RegionMap.tsx`, `src/components/Details.tsx`, `src/api/client.ts` | Operational dashboard, schematic/coordinate toggle map with overlays and unreachable handling, intelligence + 6-factor breakdown + silent-zone matrix, logistics allocation advisory + route inspection, local Web Crypto Ed25519 receipt verification |
| **Citizen Offline-First PWA (`frontend/`)** | `src/screens/Citizen.tsx`, `src/outbox.ts`, `src/useCitizenSync.ts`, `src/api/sync.ts`, `src/pwa.ts`, `public/manifest.webmanifest`, `public/assets/icon-192.png`, `public/assets/icon-512.png`, `scripts/worker.js` | Offline shell caching (Service Worker), persistent IndexedDB outgoing SOS queue (Dexie), stable client-generated UUIDs, Web Locks tab coordination, exponential retry backoff, 401 token renewal recovery, partial/conflict/rejected batch ack handling |
| **Simulation Lab & Evidence Center (`frontend/`)** | `src/screens/Simulation.tsx`, `src/components/GuidedDemo.tsx`, `src/components/EvidenceCenter.tsx`, `scripts/fixtures.py`, `scripts/sim_fixtures.py`, `src/fixtures/operations.json`, `src/fixtures/simulation.json`, `src/fixtures/evidence.json` | 12 Python-executed `FloodSimulation` states, live route recalculation/unreachable states, FCFS vs Priority charts, SOS NLP examples, 12-step guided rehearsal, custom `FloodScenario` draft exporter, and experimental results replay from `decision_engine/phase3-results.json` |
| **Frontend Automated Suites (`frontend/tests/`)** | `offline.spec.ts`, `recovery.spec.ts`, `operations.spec.ts`, `simulation.spec.ts`, `visual.spec.ts`, `servers.ts` | Real browser PWA/IDB offline reload tests, loopback sync server tests, mocked FastAPI recovery tests, operations/verification UI tests, simulation/evidence tests, and `@axe-core/playwright` + desktop/mobile visual checks |

## Windows Startup & Verification Commands

Run in PowerShell from the repository root (`<repo-root>`) using Python 3.11.x (`python --version`) and Node.js:

### 1. Python Environment, Contract Check & Algorithms
```powershell
# Only needed if .venv does not exist yet:
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt

# Contract, package & test verification:
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 -m openapi_spec_validator contracts/openapi.yaml
.\.venv\Scripts\python.exe -m datasets.seed
.\.venv\Scripts\python.exe -m pytest intelligence decision_engine -q
.\.venv\Scripts\python.exe -m pytest -q -W error

# Optional: regenerate Phase 3 experimental JSON & frontend Python-backed fixtures
.\.venv\Scripts\python.exe -m decision_engine.experiments
.\.venv\Scripts\python.exe -B frontend/scripts/fixtures.py
```

### 2. Frontend Development, Production Build, Preview & Tests
```powershell
Set-Location frontend

# Install dependencies only if node_modules is missing
npm.cmd ci   # or npm.cmd install

# Development server (port 5173):
npm.cmd run dev

# TypeScript check + production build:
npm.cmd run check
npm.cmd run build

# Production PWA preview (required to test Service Worker offline caching on localhost):
npm.cmd run preview -- --host 127.0.0.1 --port 4173 --strictPort

# Full frontend verification suite (runs check -> build -> Playwright browser + offline + a11y suite):
npm.cmd test
```

### 3. Minimal Health Server (Existing Baseline Only)
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# Check from second terminal: Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

## Required Environment Configuration
- `VITE_API_BASE_URL` (optional frontend build/runtime variable, e.g., `http://127.0.0.1:8000`): When unset in synthetic demo mode, API sync login/snapshot requests return structured unavailability or route Citizen SOS sync to the loopback test harness when `offline.ts` is running. Do not store API keys, tokens, or secrets in `.env` files committed to Git.
- Python packages run self-contained with zero API keys required (`backend/requirements.lock.txt`).

## Original Phase Completion Status (Branch `feat/arpit-development`)
- **Phase 0 (Shared contracts & dataset foundation):** Implemented & verified (`contracts/openapi.yaml` valid; `226 passed` overall Python contract/domain suite).
- **Phase 1 (Intelligence & Evidence Fusion):** Implemented & verified (`intelligence` suite passes).
- **Phase 2 (Priority & Silent-Zone Detection):** Implemented & verified (`decision_engine` suite passes).
- **Phase 3 (Allocation, Routing, Simulation & Experiments):** Implemented & verified (`decision_engine` suite + `phase3-results.json`).
- **Phase 4 (Frontend & Command Center UI/UX):** Implemented & browser-verified against synthetic fixtures + mock API schemas; **live FastAPI endpoints blocked by backend**.
- **Phase 5 (Genuine Offline-First PWA):** Implemented & browser-verified for Service Worker caching, IndexedDB persistence, offline reload, UUID stability, and loopback test-double replay; **live FastAPI batch sync blocked by backend**.
- **Phase 6 (Simulation Lab & Experimental Evidence Center):** Implemented & browser-verified against Python-executed `FloodSimulation` + `phase3-results.json` bundles; **live server-side arbitrary custom text/scenario recomputation pending agreed Phase 7 adapter/endpoint**.

## Offline & Simulation Demonstration Instructions
- See [PRESENTATION_DEMO_GUIDE.md](PRESENTATION_DEMO_GUIDE.md) for the exact 15-step mentorship demo script.
- **PWA Offline Demo:** Always demonstrate offline capture using `npm.cmd run build` + `npm.cmd run preview -- --host 127.0.0.1 --port 4173 --strictPort` (not `vite dev`), wait for `Ready offline`, disconnect the browser network in DevTools, submit a fictional Citizen SOS, and reload the browser page while offline to show IndexedDB persistence and unchanged UUID.
- **Simulation Reset Isolation:** Clicking `Reset synthetic lab` inside `#simulation` restores only synthetic scenario comparisons and scenario route/stock state; it does **not** mutate or delete the Citizen outbox in IndexedDB.

## Owned Files & Shared Contracts

| Arpit owns | Current files |
| --- | --- |
| Frontend UI, PWA, fixtures & Playwright tests | `frontend/src/**`, `frontend/public/**`, `frontend/scripts/**`, `frontend/tests/**` |
| NLP, local ML classifier & evidence fusion | `intelligence/__init__.py`, `intelligence/interfaces.py`, `intelligence/sos.py`, `intelligence/classifier.py`, `intelligence/evidence.py`, `intelligence/tests/` |
| Priority, silent zones, allocation, routing, simulation | `decision_engine/__init__.py`, `decision_engine/interfaces.py`, `decision_engine/priority.py`, `decision_engine/silent_zones.py`, `decision_engine/allocation.py`, `decision_engine/routing.py`, `decision_engine/simulation.py`, `decision_engine/experiments.py`, `decision_engine/phase3.py`, `decision_engine/tests/` |
| Device outbox reference & Arpit docs | `contracts/outbox.sql`, `docs/ARPIT_HANDOFF.md`, `docs/ANTIGRAVITY_HANDOFF.md`, `docs/IMPLEMENTATION_STATUS.md`, `docs/ARPIT_PREINTEGRATION_AUDIT.md`, `docs/BACKEND_INTEGRATION_MAP.md`, `docs/PRESENTATION_DEMO_GUIDE.md` |

**Shared Contract Rule:** Both Arpit and Himanshu must agree before changing [OpenAPI](../contracts/openapi.yaml), [events.py](../contracts/events.py), [sync-mixed.json](../contracts/examples/sync-mixed.json), SQL schemas, [DATA_MODEL.md](DATA_MODEL.md), [intelligence/interfaces.py](../intelligence/interfaces.py), or [decision_engine/interfaces.py](../decision_engine/interfaces.py). Neither developer should edit the other's implementation directories (`frontend/` vs `backend/`).

## Python Integration Contracts (Summary)
See [BACKEND_INTEGRATION_MAP.md](BACKEND_INTEGRATION_MAP.md) and [decision_engine/PHASE3.md](../decision_engine/PHASE3.md) for full adapter rules and exact endpoint mappings.

| Method signature | Expected integration result |
| --- | --- |
| `analyze_sos(report: SosInput) -> SosAnalysis` | Text and locale yield needs, urgency, optional headcount and reasons |
| `assess_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> EvidenceAssessment` | One claim per call. Reasons accompany confidence |
| `calculate_priority(assessment: PriorityInput) -> Priority` | Need priority and reasons, independent of confidence |
| `detect_silent_zones(villages: tuple[VillageSnapshot, ...], *, as_of: datetime) -> tuple[SilentZone, ...]` | Advisory village IDs and reasons across all villages (including 0-report rows) |
| `recommend_allocations(demands: tuple[Demand, ...], stock: tuple[Stock, ...]) -> tuple[Allocation, ...]` | Suggestions for one depot bounded by outstanding demand, available stock, reachability & capacity |
| `calculate_route(request: RouteRequest) -> Route` | Ordered unblocked edge IDs with total metres, or `unreachable` with `()` and `None` |

## Known Limitations & Phase 7 Handoff Tasks
1. **Live FastAPI endpoints missing on this branch:** `POST /api/v1/auth/token`, `POST /api/v1/sync/events`, `GET /api/v1/incident/snapshot`, `GET/POST /api/v1/inventory/reservations`, `GET /api/v1/allocations/recommendations`, `POST /api/v1/routes/calculate`, `GET /api/v1/deliveries/{id}`, `GET /api/v1/signing-keys/{id}`, `GET /api/v1/reports/{id}`, and `PATCH /api/v1/reports/{id}/triage` must be integrated from Himanshu's backend branch.
2. **Storage security & offline scope:** Browser IndexedDB is unencrypted and subject to browser profile eviction; offline mode captures reports locally and does **not** perform peer-to-peer mesh/LoRa/Bluetooth transmission.
3. **Arbitrary live simulation inputs:** Interactive Simulation Lab switches across 12 Python-executed `FloodSimulation` states and 5 curated SOS NLP cases; evaluating brand-new custom SOS text or arbitrary slider combinations in the browser awaits an agreed Phase 7 FastAPI endpoint calling Python `LocalIntelligence` / `FloodSimulation`.
4. **Synthetic evidence disclaimer:** `flood-v1` scenario geometry, coordinates, allocations, and `phase3-results.json` metrics represent synthetic test exercises — not surveyed road conditions, real casualties, or guaranteed physical delivery.
5. **Remaining Phase 7 Tasks:** Merge `feat/backend` + `feat/arpit-development`, smoke-test real `VITE_API_BASE_URL` Citizen sync & triage against FastAPI + SQLite (`sync-mixed.json` and 401/409/422 paths), verify live Web Crypto Ed25519 against Himanshu's signing-key endpoint, and decide whether to expose a dedicated `/simulation` or `/intelligence/analyze` contract for live custom simulation inputs.
