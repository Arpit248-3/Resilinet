<#
.SYNOPSIS
    Safe Windows PowerShell 5.1 startup helper for ResiliNet backend, workers, and optional frontend.
.DESCRIPTION
    Configures OneDrive-safe uv environment paths, initializes isolated local data directories without
    deleting existing databases, applies Alembic migrations, seeds a new database if needed, provisions
    persistent development Ed25519 signing keys when missing, and launches workers + FastAPI + optional Vite UI.
#>
[CmdletBinding()]
param(
    [string]$DataDir = $(Join-Path $env:LOCALAPPDATA "ResiliNet\dev"),
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$StartFrontend,
    [switch]$CheckOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw "Required tool 'uv' not found on PATH."
    }

    $env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA "ResiliNet\venv-313"
    $env:UV_LINK_MODE = "copy"

    $DbDir = Join-Path $DataDir "db"
    $KeyDir = Join-Path $DataDir "keys"
    New-Item -ItemType Directory -Force -Path $DbDir | Out-Null
    New-Item -ItemType Directory -Force -Path $KeyDir | Out-Null

    if (-not $env:RESILINET_DB_PATH) {
        $env:RESILINET_DB_PATH = Join-Path $DbDir "resilinet.sqlite3"
    }
    if (-not $env:RESILINET_SIGNING_KEY_DIR) {
        $env:RESILINET_SIGNING_KEY_DIR = $KeyDir
    }
    if (-not $env:RESILINET_CORS_ORIGINS) {
        $env:RESILINET_CORS_ORIGINS = "[`"http://localhost:$FrontendPort`",`"http://127.0.0.1:$FrontendPort`"]"
    }

    $DbExists = Test-Path $env:RESILINET_DB_PATH
    Write-Host "ResiliNet Windows dev setup:"
    Write-Host "  RepoRoot   : $RepoRoot"
    Write-Host "  VenvPath   : $env:UV_PROJECT_ENVIRONMENT"
    Write-Host "  Database   : $env:RESILINET_DB_PATH (exists=$DbExists)"
    Write-Host "  SigningDir : $env:RESILINET_SIGNING_KEY_DIR"

    Write-Host "Checking Python environment and applying Alembic migrations..."
    uv run --locked alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head failed ($LASTEXITCODE)" }

    if (-not $DbExists -and -not $env:RESILINET_DEMO_TOKEN) {
        $bytes = New-Object byte[] 24
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($bytes)
        $rng.Dispose()
        $env:RESILINET_DEMO_TOKEN = "demo" + ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
        Write-Host "  Generated ephemeral RESILINET_DEMO_TOKEN for fresh local demo DB (not written to disk or printed)."
    }

    if ($env:RESILINET_DEMO_TOKEN) {
        uv run --locked python -m backend.maintenance seed
        if ($LASTEXITCODE -ne 0) { throw "maintenance seed failed ($LASTEXITCODE)" }
    } elseif ($DbExists) {
        Write-Host "  Existing database preserved; skipping seed because RESILINET_DEMO_TOKEN is not set."
    }

    $hasKey = uv run --locked python -c "from sqlalchemy import select; from backend.config import Settings; from backend.maintenance import DEMO_DISASTER; from backend.persistence.db import database; from backend.persistence.v8 import signing_key_metadata; s = Settings(); e = database(s); c = e.connect(); print('1' if c.scalar(select(signing_key_metadata.c.key_id).filter_by(disaster_id=DEMO_DISASTER, status='active')) else '0'); c.close()"
    if ($LASTEXITCODE -ne 0) { throw "Failed checking signing key registry ($LASTEXITCODE)" }
    if ($hasKey.Trim() -eq "0") {
        uv run --locked python -m backend.maintenance provision-key cd5601cb-79ba-4cc4-91c0-7dcaeeee0001 --issuer-id resilinet-dev --reason local_dev_setup
        if ($LASTEXITCODE -ne 0) { throw "provision-key failed ($LASTEXITCODE)" }
    }

    if ($CheckOnly) {
        Write-Host "CheckOnly complete: migrations, database, and key provisioning verified."
        exit 0
    }

    $procs = @()
    try {
        Write-Host "Starting intelligence worker and receipt signing worker..."
        $procs += Start-Process -FilePath "uv" -ArgumentList @("run", "--locked", "python", "-m", "backend.worker", "--adapter", "backend.engine_adapter:analyze") -WorkingDirectory $RepoRoot -PassThru -NoNewWindow
        $procs += Start-Process -FilePath "uv" -ArgumentList @("run", "--locked", "python", "-m", "backend.receipt_worker") -WorkingDirectory $RepoRoot -PassThru -NoNewWindow

        if ($StartFrontend) {
            if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
                throw "StartFrontend requested, but 'npm' was not found on PATH."
            }
            Write-Host "Starting Vite frontend on http://127.0.0.1:$FrontendPort ..."
            $procs += Start-Process -FilePath "npm" -ArgumentList @("--prefix", "frontend", "run", "dev", "--", "--host", "127.0.0.1", "--port", "$FrontendPort") -WorkingDirectory $RepoRoot -PassThru -NoNewWindow
        }

        Write-Host "Starting FastAPI server on http://127.0.0.1:$BackendPort (Ctrl+C stops workers & server)..."
        uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port $BackendPort
    }
    finally {
        foreach ($p in $procs) {
            if ($p -and -not $p.HasExited) {
                Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }
}
finally {
    Pop-Location
}
