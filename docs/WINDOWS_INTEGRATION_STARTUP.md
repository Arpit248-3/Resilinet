# ResiliNet on Windows

Use a trusted checkout of `feat/backend-final`. The development launcher binds loopback only. Keep the terminal open. Python 3.13.18, SQLite 3.55.0, uv 0.13.15, Node 24.14.0 and Windows PowerShell 5.1 were used here. Install Python 3.13 with `uv python install 3.13` if needed. Confirm `uv --version`, `node --version` and `npm.cmd --version` work. The backend enforces a WAL-fixed SQLite build in `backend/persistence/db.py`. Update the Python distribution if that check fails. Do not relax execution policy.

## Choose the data set

The launcher uses `%LOCALAPPDATA%\ResiliNet\dev\<mode>\stack.sqlite3` and the sibling `keys` directory. `-DataDir` changes the parent of the mode folders. Use an absolute, local, unsynced directory, even with a OneDrive checkout. Shell values for database path and key directory are temporarily replaced with these mode-specific paths. The launcher rejects production and active-key overrides. Use one stack per database. Stop it before migrations. Back up an existing database and keys separately before upgrading. Revision 0010 is forward-only. Legacy responders with multiple accepted missions must be reconciled before upgrade.

From the repository root, set the script path once. It can then run from other working directories.

```powershell
$stack = (Resolve-Path -LiteralPath .\scripts\start_dev_stack.ps1).Path
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
& $stack -Mode clean -CheckOnly
```

The launcher runs `uv sync --locked --group browser`, `python -m alembic upgrade head` and `python -m alembic current --check-heads`. `-CheckOnly` performs setup and exits. Use `-VenvDir` for a different external environment, or `-PythonExe` for a prepared interpreter with the same locked dependencies. No activation script is needed.

### Synthetic exercise with the connected frontend

Set two distinct random passwords before the first run. Retrieve them through your private credential manager on subsequent runs. Keep the generated values available in the same session, out of Git, logs, command history and screenshots. Use `demo` for the coordinator and `field` for the volunteer. The following example generates values in memory for a new database only.

```powershell
$env:RESILINET_DEMO_TOKEN = uv run --locked --group browser python -c "import secrets; print(secrets.token_hex(32))"
$env:RESILINET_FIELD_PASSWORD = uv run --locked --group browser python -c "import secrets; print(secrets.token_hex(32))"
& $stack -Mode demo -StartFrontend -InstallFrontend -SmokeTest
& $stack -Mode demo -StartFrontend
```

The initial seed runs `backend.exercise --ensure` once. It creates three synthetic reports, a silent-zone exercise, water inventory, a graph, users and a local Ed25519 key. Repeated runs check both passwords, scope and key pair. If setup was interrupted or a key is missing, restore a verified backup or choose a fresh `-DataDir`. There is no automatic reset. The launcher uses `VITE_DISASTER_ID=cd5601cb-79ba-4cc4-91c0-7dcaeeee0001` and sets `VITE_PROXY_API` to the selected backend address. Open [Operations](http://127.0.0.1:5173/#operations). The coordinator can expand **Willow Bend exercise** and load the last saved drill in that tab.

### Empty database

Clean mode seeds no users, disaster or key. An empty installation reports degraded signing until provisioned. To initialize a new scope once, supply `RESILINET_BOOTSTRAP_PASSWORD` securely, choose a UUID and run these commands in the repository.

```powershell
$env:RESILINET_DB_PATH = Join-Path $env:LOCALAPPDATA 'ResiliNet\dev\clean\stack.sqlite3'
$env:RESILINET_SIGNING_KEY_DIR = Join-Path $env:LOCALAPPDATA 'ResiliNet\dev\clean\keys'
$env:VITE_DISASTER_ID = [guid]::NewGuid().ToString()
uv run --locked --group browser python -m backend.maintenance bootstrap $env:VITE_DISASTER_ID admin
uv run --locked --group browser python -m backend.maintenance provision-key $env:VITE_DISASTER_ID
& $stack -Mode clean -StartFrontend
```

Keep the same disaster UUID when restarting. Provision the required role grants before field use. Without a configured UUID the clean frontend loads the prototype. `.env.example` is a reference for shell variables. The launcher does not parse dotenv files. A development JWT secret is generated per process if absent. Set a private independent `RESILINET_JWT_KEY` of 64 random lowercase hex characters for session continuity.

## Startup, checks and shutdown

The default ports are 8000 and 5173. Use `-BackendPort 18184 -FrontendPort 15184` together to change them. A conflict stops startup without terminating the listener. `-StartFrontend` uses Node directly and runs `npm.cmd ci` if Vite is missing. Pass `-InstallFrontend` after a lockfile change. `-SmokeTest` starts the requested processes, checks core readiness, both worker heartbeats, demo signing and optionally Vite and its proxy, then stops the children. Press Ctrl+C during normal operation. The script stops only process handles it started. Avoid closing the console forcibly. Check [dependencies](http://127.0.0.1:8000/api/health/dependencies) if startup fails.

For visible diagnostics the equivalent manual commands run in separate terminals with matching environment values. Set the two storage paths and Vite variables explicitly first.

```powershell
uv run --locked --group browser python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
uv run --locked --group browser python -m backend.worker --adapter backend.engine_adapter:analyze
uv run --locked --group browser python -m backend.receipt_worker
Set-Location frontend
$env:VITE_PROXY_API = 'http://127.0.0.1:8000'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

## Regression commands

Use a fresh shell with the external uv environment above. Stop development servers first. The frontend suite expects ports 4173 and 4174. Install both pinned browser builds if their Playwright versions differ.

```powershell
uv sync --locked --group browser
uv run --locked --group browser python -m playwright install chromium
uv run --locked --group browser python -m pytest -q intelligence/tests decision_engine/tests backend/tests tests
Push-Location frontend
npm.cmd ci
.\node_modules\.bin\playwright.cmd install chromium
Remove-Item Env:VITE_DISASTER_ID -ErrorAction SilentlyContinue
npm.cmd test
$env:VITE_DISASTER_ID = 'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'
npm.cmd run build
Pop-Location
uv run --locked --group browser python -m pytest -q browser_tests
```

See [milestone evidence](backend/PHASE_8B_STATUS.md) and [API contracts](backend/PHASE_8B_ENDPOINTS.md).
