# Handoff

## Phase 8B on `feat/backend-final`

Use the [current verification record](PHASE_8B_STATUS.md), [API guide](PHASE_8B_ENDPOINTS.md), [field index](PHASE_8B_FIELDS.md) and [Windows launcher](../WINDOWS_INTEGRATION_STARTUP.md). Revision `0010` has 80 application tables and 129 FastAPI paths. The sections below retain earlier integration history. Where startup, schema or endpoints differ, use these Phase 8B references.

Use the following query on a revision 0009 backup to identify duplicate accepted missions before starting the forward-only migration. Review the underlying assignments, owners and goods in transit with the coordinator before proceeding.

```sql
SELECT disaster_id, owner_user_id, COUNT(*) AS active_count
FROM assignment_mission_states
WHERE owner_user_id IS NOT NULL
  AND mission_status IN ('acknowledged', 'en_route', 'arrived')
GROUP BY disaster_id, owner_user_id
HAVING COUNT(*) > 1;
```

## Integrated application · 14 December 2026

Use `integration/full-system` for the Stage 9 milestone, or `feat/backend-final` for completed Phases H1–H12 (`0009 (head)`, `75` app tables, `110` OpenAPI paths, [`docs/BACKEND_FINAL_HANDOFF.md`](../BACKEND_FINAL_HANDOFF.md), [`docs/FINAL_FRONTEND_BACKEND_CONTRACT.md`](../FINAL_FRONTEND_BACKEND_CONTRACT.md), and `scripts/start_dev_stack.ps1` / [`docs/WINDOWS_INTEGRATION_STARTUP.md`](../WINDOWS_INTEGRATION_STARTUP.md)). This baseline joins Himanshu's hardened backend with Arpit's development history (`68428e3`) while keeping `origin/feat/arpit-preintegration` (`8043063`) experimental `/api/v1` drafts unmerged. See the [verification report](FINAL_VERIFICATION.md), [operational API](INTEGRATION_CONTRACTS.md) and [consistency checks](RECONCILIATION.md). The earlier prototype documents and frozen YAML describe a separate exercise.

### Start a new synthetic drill

Use PowerShell at the repository root with uv and Node 24.14.0. Keep the database outside synced folders. Use a clean private browser profile when changing exercise databases under the same origin. Stop on any failed command.

```powershell
$env:UV_LINK_MODE = 'copy'
$dir = Join-Path $env:LOCALAPPDATA ("ResiliNet\exercise-" + [guid]::NewGuid())
$env:UV_PROJECT_ENVIRONMENT = Join-Path $dir 'venv'
uv python install 3.13.18
uv sync --locked --group browser
$env:RESILINET_DB_PATH = Join-Path $dir 'drill.sqlite3'
$env:RESILINET_SIGNING_KEY_DIR = Join-Path $dir 'private'
$env:RESILINET_JWT_KEY = uv run --locked --group browser python -c "import secrets; print(secrets.token_hex(32))"
$env:RESILINET_DEMO_TOKEN = uv run --locked --group browser python -c "import secrets; print(secrets.token_hex(32))"
$env:RESILINET_FIELD_PASSWORD = uv run --locked --group browser python -c "import secrets; print(secrets.token_hex(32))"
uv run --locked --group browser alembic upgrade head
uv run --locked --group browser alembic current
uv run --locked --group browser alembic check
uv run --locked --group browser python -m backend.exercise
$coordinatorPassword = $env:RESILINET_DEMO_TOKEN
$fieldPassword = $env:RESILINET_FIELD_PASSWORD
Remove-Item Env:RESILINET_DEMO_TOKEN,Env:RESILINET_FIELD_PASSWORD
Push-Location frontend
npm.cmd ci
$env:VITE_DISASTER_ID = 'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'
npm.cmd run build
Pop-Location
$python = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts\python.exe'
$analysis = Start-Process -WindowStyle Hidden -PassThru $python -ArgumentList '-m','backend.worker','--adapter','backend.engine_adapter:analyze'
$signer = Start-Process -WindowStyle Hidden -PassThru $python -ArgumentList '-m','backend.receipt_worker'
& $python -m uvicorn backend.exercise:build --factory --host 127.0.0.1 --port 8000 --no-access-log
```

Keep the same settings on restart. Stop Uvicorn with Ctrl+C. After the drill stop the two worker processes started above and clear the password variables. Keep setup secrets out of shared terminals and logs. Open [Operations](http://127.0.0.1:8000/#operations) or [Citizen SOS](http://127.0.0.1:8000/#citizen). [Swagger](http://127.0.0.1:8000/docs) and [OpenAPI](http://127.0.0.1:8000/openapi.json) come from the same application. Use `demo` with the coordinator password and `field` with the volunteer password.

The full seed refuses an existing operation. It creates three fictional communities, three conflicting and delayed reports linked to one incident, one outreach candidate, 40 water packs against a need of 60, a persistent signing key and a two-path simulated road graph. Reference IDs are deterministic. Commands, keys, timestamps and server results are fresh. Use `--base-only` for the acceptance flow starting before intake. Both seeds require a dedicated development database.

1. Inspect the evidence and zone estimates, recommend an allocation, approve, select the volunteer and reserve. Only execution reserves stock.
2. Calculate the route, report exercise flooding and recalculate. Block the detour, inspect the no-route result, clear one inspected road and recalculate.
3. In a separate profile sign in as field, pick up and dispatch. Save 25 pieces and synchronize, then record 5 more offline. Reconnect and choose Sync delivery. Retry the same event.
4. Refresh as coordinator, inspect outstanding demand and signing, verify the receipt, try the altered copy and check consistency. Incident closure still requires verified field evidence.

The default build without `VITE_DISASTER_ID` remains the fixture exercise (`Remove-Item Env:VITE_DISASTER_ID` before rebuilding if switching back from a drill build). Run the loopback load drill with `uv run --locked --with psutil python -m tests.load_exercise --seconds 60`. The connected desk is sized for this drill. Its controls use the first warehouse, resource and matching depot/village pair on the page. Use explicit IDs through the scoped API for other operations. No live telemetry, automatic road matching or independent handoff verification is implied.

### Earlier milestones and backend-only reference

Himanshu owns the API, storage, authorization, synchronization, execution, audit, integration and backend tests. Arpit owns the React PWA, offline queue, simulations, NLP, evidence, priority, silence, recommendation and routing algorithms. Both review [contracts](INTEGRATION_CONTRACTS.md).

The integration history preserves both roots. Use the root uv lockfile for the combined Python environment. The requirements files under backend belong to the earlier prototype.

## First local run on Windows

Read [security and permissions](SECURITY.md) and the [frontend protocol](INTEGRATION_CONTRACTS.md) first. Run in PowerShell at the repository root. The example creates a fresh development path outside the OneDrive checkout. Keep the chosen path if restarting. The .env.example file documents environment values. Settings read the process environment. Never commit local tokens or databases.

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
uv python install 3.13.18
uv sync --locked
$dir = Join-Path $env:LOCALAPPDATA ("ResiliNet\exercise-" + [guid]::NewGuid())
$env:RESILINET_DB_PATH = Join-Path $dir 'development.sqlite3'
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
$env:RESILINET_DEMO_TOKEN = uv run --locked python -c "import secrets; print(secrets.token_hex(32))"
uv run --locked python -m backend.maintenance seed
$demoPassword = $env:RESILINET_DEMO_TOKEN
Remove-Item Env:RESILINET_DEMO_TOKEN
uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log --timeout-keep-alive 5
```

Seeding creates a synthetic demo coordinator with disaster ID cd5601cb-79ba-4cc4-91c0-7dcaeeee0001. Repeating with the same setup secret is safe. A changed secret fails. The seed environment variable is now a password for username demo. It is never valid as a bearer. Retain it only in protected local storage. The example keeps it in the shell's demoPassword variable. Clear that variable when finished. The server runs in the foreground. Guests can submit the [v1 example](INTEGRATION_CONTRACTS.md) directly. For privileged actions, sign in with POST /api/auth/login from a separate trusted client. Never print access headers. Production blocks the demo account.

### Administrator setup

After migration, an OS-authorized maintainer can initialize an operation and its first administrator. Use a previously chosen UUID and inject a 15–256 character RESILINET_BOOTSTRAP_PASSWORD from protected storage into the maintenance process only. The command refuses an existing administrator. Use the same database and configuration as the server.

```powershell
uv run --locked python -m backend.maintenance bootstrap cd5601cb-79ba-4cc4-91c0-7dcaeeee0001 local-admin
Remove-Item Env:RESILINET_BOOTSTRAP_PASSWORD
uv run --locked python -m backend.maintenance prune-access
```

Use POST /users and PUT /members/{user_id} under the disaster prefix to provision operational accounts. An administrator has no implicit warehouse or delivery access. Rotate setup passwords with PUT /api/auth/password. Schedule prune-access locally to remove expired guest and session hashes. It never deletes emergency evidence.

Use GET /api/health/live for process checks and GET /api/health/ready for traffic decisions. The default response is degraded with ready true on a migrated disk. Injectable probes must be fast local indicators. There is no live engine heartbeat. A timeout may leave a synchronous transaction finishing in its worker thread. Retry with the identical original ID and content. Do the same after disconnect or 503, with bounded backoff. Keep 409 conflicts for review.

## Worker and review

The API enqueues work even without intelligence. Run a separate process on the same host using the same RESILINET_DB_PATH. A trusted adapter is required. The command below selects the bundled adapter.

```powershell
uv run --locked python -m backend.worker --adapter backend.engine_adapter:analyze
uv run --locked python -m backend.maintenance review cd5601cb-79ba-4cc4-91c0-7dcaeeee0001
```

The worker polls until stopped or accepts --once. Never run tests.support:fixture_analysis outside isolated tests. Review lists job IDs, attempts, timestamps and fixed error codes only. The operator needs OS-level database access. Distinguish superseded work from failures requiring investigation. Preserve failed rows. A future audited reprocessing action must check current grouping and issue a new applicable input. Do not manually reset fences. Supervise the process and set adapter timeouts below the lease.

## Online backup and isolated restore

Use a separate maintenance shell with the same environment and existing database directory. Both commands refuse an existing destination. Each uses [SQLite's backup mechanism](https://www.sqlite.org/backup.html) and verifies integrity and foreign keys. A WAL database may have committed pages outside the main file. Never copy the live main file alone.

```powershell
$dir = Split-Path -Parent $env:RESILINET_DB_PATH
$id = [guid]::NewGuid()
$backup = Join-Path $dir "snapshot-$id.sqlite3"
$restored = Join-Path $dir "rehearsal-$id.sqlite3"
uv run --locked python -m backend.maintenance backup $backup
uv run --locked python -m backend.maintenance restore $backup $restored
$env:RESILINET_DB_PATH = $restored
uv run --locked alembic current
uv run --locked python -c "from backend.persistence.db import Session, Settings, database, ready; from sqlalchemy import text; s=Session(database(Settings())); print(ready(s)); print({t:s.scalar(text('SELECT count(*) FROM '+t)) for t in ('reports','jobs','audit_events','memberships')}); s.close()"
```

Check exit codes after each command. Discard any incomplete destination after interruption. Compare expected IDs, counts and job states at snapshot time in a restricted environment. The automated drill compares all report, job, user and audit rows with a live reader pinning WAL pages. Keep the original untouched. For an actual cutover, stop writers, reconcile any later events, verify the replacement's migration level, rotate session signing keys, address any restored guest capabilities under the incident response policy, then switch every process together. Do not process live and restored copies simultaneously.

A same-disk rehearsal protects against neither disk loss nor an infrastructure failure. Encrypt snapshots, transfer verified copies to independent durable storage, restrict access and schedule restore drills. Configure retention and recovery objectives with operators. Use a persistent local volume with reliable flush semantics. Temporary storage, network shares and sync folders are unsuitable. A process restart test cannot simulate power loss.

## Deployment work still required

Configure production secrets and HTTPS origins, actual TLS termination, trusted forwarding, shared ingress quotas, encrypted storage, restricted ACLs, monitoring and off-host recovery. Test credential provisioning and review staffing in the target deployment. Disable raw proxy/access logging of request bodies, query strings and credentials. Keep signing private keys outside Git, database, and application logs: set `RESILINET_SIGNING_KEY_DIR` to a restricted non-synced local path (`0o700` dir / `0o600` PEM files) and provision keys explicitly before running workers (`python -m backend.maintenance provision-key <disaster_id>`, `rotate-key`, `revoke-key`); production environments never auto-generate or fall back to default keys.

Offline records stay on the device until a connection exists. Protect browser profiles. Eviction or device loss can destroy the only copy. There is no mesh or SMS relay. Shared stock requires a reachable server. Offline routes and maps can become unsafe as conditions change. Confirm changes with local teams. Human review of estimates, physical inventory, road conditions and deliveries remains necessary. See the [release limits](FINAL_VERIFICATION.md).
