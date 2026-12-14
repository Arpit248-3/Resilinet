# Handoff

Himanshu owns the API, storage, authorization, synchronization, execution, audit, integration and backend tests. Arpit owns the React PWA, offline queue, simulations, NLP, evidence, priority, silence, recommendation and routing algorithms. Both review [contracts](INTEGRATION_CONTRACTS.md).

No teammate refs were available at discovery. Fetch before integrating. After `origin/main` (`645ae1c`) appeared as a separate root with Arpit's prototype PWA, `contracts/openapi.yaml`, `intelligence/` and `decision_engine/`, both trees were compared without replacing either history; see [INTEGRATION_CONTRACTS.md](INTEGRATION_CONTRACTS.md) for the exact route and schema differences to reconcile on merge. Never push a partial stage. Keep the adjacent project note and future teammate files intact. See [status](IMPLEMENTATION_STATUS.md), [plan](IMPLEMENTATION_PLAN.md) and [test evidence](TEST_MATRIX.md).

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

The API enqueues work even without intelligence. Run a separate process on the same host using the same RESILINET_DB_PATH. A trusted adapter is required. The following placeholder must be replaced with a real installed module and callable.

```powershell
uv run --locked python -m backend.worker --adapter backend.engine_adapter:analyze
uv run --locked python -m backend.maintenance review cd5601cb-79ba-4cc4-91c0-7dcaeeee0001
```

The worker polls until stopped or accepts --once. Never run tests.support:fixture_analysis outside isolated tests. Review lists job IDs, attempts, timestamps and fixed error codes only. The operator needs OS-level database access. Distinguish superseded work from failures requiring investigation. Preserve failed rows. A future audited reprocessing action must check current grouping and issue a new applicable input. Do not manually reset fences. Supervise the process and set adapter timeouts below the lease before integration.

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

For offline PWA operation, **offline storage is not offline communication**: an SOS saved locally in IndexedDB cannot reach responders until a functioning communication channel connects to the server. Browser storage eviction (quota pressure, OS cleanup, private/incognito sessions) or physical device loss destroys unsynchronized reports and guest capability secrets; production clients should request `navigator.storage.persist()`, clearly advise citizens of local-only status, and pair with alternative communication channels (mesh/SMS/radio relay) when IP connectivity fails. Similarly, for offline warehouses, **disconnected devices cannot allocate shared warehouse stock without server connectivity**: authoritative reservations, lot adjustments, and execution approvals require server validation under `BEGIN IMMEDIATE`; production support for disconnected depots (preassigned quotas, partitioned stock ownership, and post-reconnect reconciliation protocols) is deferred and must not be assumed present in the MVP. For offline field responders and routing, **stale route snapshots and simulation runs are not live field telemetry**: route validation verifies known graph, mode, mass, and hazard versions without claiming physical road safety or guaranteeing live alert delivery while a volunteer is offline (`map_tiles_status = "unavailable_degraded"` when tile packs are absent; synthetic scenarios require matching `simulation_mode`/`scenario_id`). For delivery receipts and audit integrity: **server-attested Ed25519 receipts (`server_attested`) prove server record integrity and recognized issuer key validity, NOT physical delivery** unless corroborated by independent field evidence; application triggers and audit tables cannot prevent database-administrator tampering, stolen key files, or participant collusion without external KMS/HSM custody and external audit anchoring. Arpit's `intelligence/` and `decision_engine/` modules plus transactional inventory, hazard/routing, and delivery/trust subsystems are integrated (`0008`, `70` OpenAPI paths); Arpit `origin/main` PWA route reconciliation, optional simulation dependencies (`pyyaml`, `jsonschema` for `decision_engine/tests/test_simulation.py`), and production TLS/HSM infrastructure remain open.
