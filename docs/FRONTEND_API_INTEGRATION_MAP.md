# ResiliNet · Frontend API Integration Map

**Source Audited:** [client.ts](../frontend/src/api/client.ts), [contracts.ts](../frontend/src/api/contracts.ts), [sync.ts](../frontend/src/api/sync.ts), [signature.ts](../frontend/src/api/signature.ts), [outbox.ts](../frontend/src/outbox.ts), [useCitizenSync.ts](../frontend/src/useCitizenSync.ts), [Console.tsx](../frontend/src/Console.tsx), [Simulation.tsx](../frontend/src/screens/Simulation.tsx).

## 1. Current Fixture & Test-Server Dependencies in Frontend

| Location | Current Behavior | Switch Condition to Live API |
| --- | --- | --- |
| [client.ts](../frontend/src/api/client.ts) (`demo`, `loadOperations`) | `demo = VITE_API_BASE_URL == null`. When `demo === true`, imports static `operations.json` and projects OpenAPI examples + local enrichment (`analysis`, `zones`, `zoneReviews`, `routeReviews`, `allocationSummary`). When `demo === false`, calls `GET {apiBase}/api/v1/incident/snapshot` and refuses invalid/failed responses without fixture fallback. | Set `VITE_API_BASE_URL` (e.g., `http://127.0.0.1:8000`) at Vite build/dev time; pass bearer JWT via `Console.tsx`. |
| [sync.ts](../frontend/src/api/sync.ts) (`exercise`, `post`, `signIn`) | Routes `sync/events` to `/__exercise/api/v1/sync/events` on loopback hostnames using synthetic session `exercise`; `signIn()` explicitly throws `SyncError('auth')` when `demo === true`. | Setting `VITE_API_BASE_URL` switches `post()` to `{apiBase}/api/v1/sync/events` & `auth/token` and enforces HTTPS on non-loopback hosts. |
| [outbox.ts](../frontend/src/outbox.ts) line 17 | Uses separate IndexedDB stores: `resilinet-flood-demo` (`demo === true`) vs `'resilinet-citizen-' + apiBase` (`demo === false`) — zero state leakage between exercise tests and live backend! | Automatic by `demo` flag & `apiBase` string. |
| [Simulation.tsx](../frontend/src/screens/Simulation.tsx) & [EvidenceCenter.tsx](../frontend/src/components/EvidenceCenter.tsx) | Always requires `demo === true` (`simBundle` / `evidenceBundle`); custom uncomputed SOS text & slider changes render explicit `Pending backend integration` alerts. | Intentional preservation of recorded experiments; live custom tab will call proposed `POST /api/v1/simulation/run` once approved. |
| [Logistics.tsx](../frontend/src/screens/Logistics.tsx) | `holds` state lives in browser memory (`Console.tsx` `useState`) as clearly labelled non-persisting demo holds. | Wire `Review`/`Release` modal buttons to `reserveInventory` & `releaseInventory` when `demo === false`. |
| [Verification.tsx](../frontend/src/screens/Verification.tsx) | Displays fixture `DEL-701` & public key `601`; Web Crypto verify works locally, key registry shows pending backend notice. | Fetch live deliveries via `GET /api/v1/deliveries/{id}` & `GET /api/v1/signing-keys/{id}` when `demo === false`. |

---

## 2. Complete Migration Mapping (Frontend -> Backend Endpoints)

| Feature Domain | Existing Frontend Module | Target Backend Endpoint | OpenAPI Status | Frontend Migration Readiness |
| --- | --- | --- | --- | --- |
| **Authentication** | `sync.ts::signIn`, `SyncPanel.tsx::Account`, `Console.tsx` token form | `POST /api/v1/auth/token` | v0.1 | Citizen token flow implemented; coordinator API bearer login form exists in `Console.tsx` error state (needs dedicated coordinator session storage in live mode). |
| **Incident Snapshot** | `client.ts::loadOperations` | `GET /api/v1/incident/snapshot` | v0.1 | `Snapshot.parse` + `project()` already wired (`demo === false`). |
| **Citizen SOS Sync** | `useCitizenSync.ts`, `outbox.ts`, `sync.ts::sendBatch` | `POST /api/v1/sync/events` | v0.1 (`gps` proposed v0.2) | Bounded batches (1–50), Web Locks, retry backoff, 401/409/422 recovery verified; needs optional `gps` attachment once v0.2 approved. |
| **Report Triage** | Not yet wired in `Command.tsx` | `PATCH /api/v1/reports/{id}/triage` | v0.1 | Ready to add typed coordinator triage adapter returning `Report` (`received -> triaged -> resolved`) in isolated pre-integration worktree. |
| **Allocation Recommendations** | `client.ts` (`Allocations.parse`), `Logistics.tsx` | `GET /api/v1/allocations/recommendations` | v0.1 | Fixture-projected today; live mode needs parallel fetch alongside `loadOperations`. |
| **Inventory & Reservations** | `Logistics.tsx` local holds | `GET/POST /api/v1/inventory/reservations`, `.../release` | v0.1 | Needs Zod schemas & client wrappers calling real transactional POST endpoints instead of `setHolds`. |
| **Dynamic Routing** | `client.ts::validateRoute`, `Logistics.tsx` | `POST /api/v1/routes/calculate` | v0.1 | `validateRoute` already checks strict continuity & unblocked segments; needs HTTP POST adapter. |
| **Delivery Verification** | `signature.ts::verifyStatement`, `Verification.tsx` | `GET /api/v1/deliveries/{id}`, `GET /api/v1/signing-keys/{id}` | v0.1 | Crypto verifier is 100% live-ready; needs HTTP getters for active delivery IDs & revocation check (`revoked_at !== null`). |
| **Live AI & Custom Simulation** | `Intelligence.tsx`, `Simulation.tsx` | `POST /api/v1/intelligence/analyze`, `.../simulation/run` | Proposed v0.2 | Blocked until v0.2 contract & backend endpoints exist; gated behind explicit notices today. |
| **Responder Missions & Telemetry** | `RegionMap.tsx` (legend only) | `PATCH /api/v1/missions/{id}/status`, `POST /responders/telemetry`, `GET /responders/positions` | Proposed v0.2 | Architecture planned (`docs/RESPONDER_WORKSPACE_PLAN.md`); isolated prototype component ready in worktree. |
