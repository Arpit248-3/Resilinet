# Handoff

Himanshu owns the API, storage, authorization, synchronization, execution, audit, integration and backend tests. Arpit owns the React PWA, offline queue, simulations, NLP, evidence, priority, silence, recommendation and routing algorithms. Both review [contracts](INTEGRATION_CONTRACTS.md).

No teammate refs were available at discovery. Fetch before integrating. If a separate root appears, compare trees and reconcile deliberately without replacing either history. Never push a partial stage. Keep the adjacent project note and future teammate files intact. See [status](IMPLEMENTATION_STATUS.md), [plan](IMPLEMENTATION_PLAN.md) and [test evidence](TEST_MATRIX.md).

## First local run on Windows

Run in PowerShell at the repository root. The example creates a fresh development path outside the OneDrive checkout. Keep the chosen path if restarting. The .env.example file documents environment values. Settings read the process environment. Never commit local tokens or databases.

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
$headers = @{Authorization = "Bearer $env:RESILINET_DEMO_TOKEN"}
Remove-Item Env:RESILINET_DEMO_TOKEN
uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log --timeout-keep-alive 5
```

Seeding creates a synthetic operator with disaster ID cd5601cb-79ba-4cc4-91c0-7dcaeeee0001. Repeating with the same secret is safe. A changed token fails and leaves the original credential intact. Keep a protected copy of the token if needed across sessions. The example keeps it in the shell's headers variable. Never print headers in logs or use a demo credential for live users. Use a separate authenticated client with the [v1 body](INTEGRATION_CONTRACTS.md). Liveness and readiness probes require no credential.

Use GET /api/health/live for process checks and GET /api/health/ready for traffic decisions. The default response is degraded with ready true on a migrated disk. Injectable probes must be fast local indicators. There is no live engine heartbeat. A timeout may leave a synchronous transaction finishing in its worker thread. Retry with the identical original ID and content. Do the same after disconnect or 503, with bounded backoff. Keep 409 conflicts for review.

## Worker and review

The API enqueues work even without intelligence. Run a separate process on the same host using the same RESILINET_DB_PATH. A trusted adapter is required. The following placeholder must be replaced with a real installed module and callable.

```powershell
uv run --locked python -m backend.worker --adapter your_module:analyze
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

Check exit codes after each command. Discard any incomplete destination after interruption. Compare expected IDs, counts and job states at snapshot time in a restricted environment. The automated drill compares all report, job, user and audit rows with a live reader pinning WAL pages. Keep the original untouched. For an actual cutover, stop writers, reconcile any later events, verify the replacement's migration level, then switch every process together. Do not process live and restored copies simultaneously.

A same-disk rehearsal protects against neither disk loss nor an infrastructure failure. Encrypt snapshots, transfer verified copies to independent durable storage, restrict access and schedule restore drills. Configure retention and recovery objectives with operators. Use a persistent local volume with reliable flush semantics. Temporary storage, network shares and sync folders are unsuitable. A process restart test cannot simulate power loss.

## Deployment work still required

Provision production identity, credential lifecycle, TLS, explicit deployment CORS origins, ingress size/time limits, rate limiting, storage encryption, access control, monitoring and off-host recovery. Disable raw proxy/access logging of request bodies, query strings and credentials. Keep signing private keys outside database and application logs. Signing, route decisions, frontend synchronization and the real algorithm integrations remain open.
