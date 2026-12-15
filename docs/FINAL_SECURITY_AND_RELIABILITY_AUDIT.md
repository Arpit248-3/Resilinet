# ResiliNet Security, Privacy & Reliability Audit

**Audit Scope:** Connected Phase 8B frontend (`integration/phase-7`), FastAPI `backend/` (`origin/feat/backend-final` merged), Alembic `0001–0010`, Windows demo scripts, and `frontend/public/` + `scripts/worker.js`

## 1. Security & Secrets Hygiene

- **Repository Scan**: Verified `frontend/src/` contains zero hardcoded passwords, JWT keys, private signing keys, personal phone numbers, or real GPS coordinates.
- **Credential Storage & Helper Safety**: Local demonstration passwords are stored only outside Git in `%LOCALAPPDATA%\ResiliNet\live-phase7\env.json`. `scripts/copy_demo_password.ps1` transfers the selected credential via `Set-Clipboard` without printing it to stdout or logs.
- **Authentication Handling**: Coordinator and volunteer JWT bearer tokens reside only in React memory (`OpsSession` in `main.tsx`), are cleared on sign-out or session expiration, and are never persisted to `localStorage`.

## 2. Privacy Boundaries

- **Sanitized Dashboard Projection (`backend/privacy.py`, `IncidentWorkspace.tsx`)**: Unassigned and overview queues show only sanitized structured summaries, needs, categories, coarse zones/allowlisted civic landmarks, and location classification status. Citizen prose and raw coordinates require explicit coordinator request (`Load operational detail` -> `GET /api/disasters/{id}/reports/{event_id}`).
- **Guest Capability Isolation**: Public status checks require an unpredictable `X-Report-Capability` token and return strictly enums without prose or coordinates.
- **Map & Location Transparency**: Reported device GPS is never auto-treated as a verified emergency site (`verified_location: false`). Map legends explicitly distinguish `polyline` geometry from `straight_endpoints` schematic lines and never interpolate live responder motion.

## 3. Reliability Controls Verified

- **Rate-Limit Resilience**: Fixed an initial burst regression where `refresh()` fired 8 parallel requests per click and hit `HTTP 429` under `test_acceptance.py`. `Operations.tsx` now reads `responder_positions` from `/api/dashboard` and scopes `/missions` + `/api/health/dependencies` cleanly.
- **Offline Sync & Idempotency**: Static `SyncPanel.tsx` caption no longer contains ambiguous `"Received by server"` string before upload completes. All 6 `test_sync_browser.py` multi-tab/lock/backoff/offline/reload scenarios pass.
- **Database Backup & Migration Safety**: Verified `sqlite3.Connection.backup()` + Ed25519 key copy saved under `%LOCALAPPDATA%\ResiliNet\backups\pre-backend-final-20261214\` and `quiesced-0008-20261214` before upgrading SQLite `0008 -> 0010`.
- **Simulation Isolation**: Confirmed live `POST /simulation/run` and interactive 12-preset lab execute with `persisted: false` and leave SQLite operational tables untouched (`4` reports, `0` deliveries).
