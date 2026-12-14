# Windows Development & Integration Startup Guide

This guide documents verified local startup on Windows 11 / PowerShell 5.1, avoiding OneDrive symlink failures in `.venv`.

## 1. Prerequisites

- Python `3.13.x` via `uv` (`pyproject.toml` + `uv.lock`)
- Node.js + `npm` (for frontend build / Playwright checks)
- Windows PowerShell `5.1+` (use `;` separators rather than `&&`)

## 2. OneDrive-Safe Python Environment Variables

When the repository sits inside OneDrive (`C:\Users\...\OneDrive\Desktop\resilinet`), configure `uv` to store its virtual environment outside OneDrive in `%LOCALAPPDATA%` using file copies:

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
uv sync --locked --dev
```

## 3. Automated Startup Helper (`scripts/start_dev_stack.ps1`)

The helper performs:
1. Non-destructive setup of `%LOCALAPPDATA%\ResiliNet\dev\db\resilinet.sqlite3` and `%LOCALAPPDATA%\ResiliNet\dev\keys` (preserves any existing DB/keys).
2. `uv run --locked alembic upgrade head` (`HEAD = 0009`).
3. Fresh-DB ephemeral `RESILINET_DEMO_TOKEN` generation in memory + `python -m backend.maintenance seed` (never printed or written to repo files).
4. Ed25519 signing key provisioning via `python -m backend.maintenance provision-key` if no active key is registered yet.
5. Background startup of `backend.worker` (`--adapter backend.engine_adapter:analyze`), `backend.receipt_worker`, Uvicorn (`127.0.0.1:8000`), and optional Vite dev server (`127.0.0.1:5173`).

### Preflight Check Only

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_dev_stack.ps1 -CheckOnly
```

### Start Full Stack (Backend + Both Workers + Frontend)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_dev_stack.ps1 -StartFrontend
```

### Override Database or Signing Key Paths

```powershell
$env:RESILINET_DB_PATH = "C:\path\to\custom.sqlite3"
$env:RESILINET_SIGNING_KEY_DIR = "C:\path\to\signing_keys"
powershell -ExecutionPolicy Bypass -File scripts\start_dev_stack.ps1
```

## 4. Verification Endpoints Once Running

- Liveness: `GET http://127.0.0.1:8000/api/health/live`
- Readiness: `GET http://127.0.0.1:8000/api/health/ready`
- Prototype compatibility health: `GET http://127.0.0.1:8000/api/v1/health`
- OpenAPI specification: `GET http://127.0.0.1:8000/openapi.json` (`110` paths)
