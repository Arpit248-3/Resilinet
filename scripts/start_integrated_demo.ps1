# Safe, non-destructive Windows startup helper for the integrated ResiliNet demonstration (ports 8000 + 4180).
# Preserves existing live SQLite data, signing keys, and the fallback preview on port 4173.
[CmdletBinding()]
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 4180,
    [string]$EnvConfigPath = (Join-Path $env:LOCALAPPDATA "ResiliNet\live-phase7\env.json"),
    [string]$PythonExe = (Join-Path $env:LOCALAPPDATA "ResiliNet\venv-integration\Scripts\python.exe"),
    [switch]$CheckOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$frontendDir = Join-Path $repoRoot "frontend"
$disasterId = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001"

function Test-PortListening([int]$Port) {
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return [bool]$conns
}

if (-not (Test-Path -LiteralPath $EnvConfigPath)) {
    throw "Missing demonstration configuration at $EnvConfigPath. Do not run on an uninitialized database."
}
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Missing Python virtual environment at $PythonExe."
}

$cfg = Get-Content -LiteralPath $EnvConfigPath -Raw | ConvertFrom-Json
foreach ($reqProp in @("db", "keys", "jwt", "demo", "field")) {
    if (-not $cfg.PSObject.Properties[$reqProp] -or [string]::IsNullOrWhiteSpace($cfg.$reqProp)) {
        throw "Configuration key '$reqProp' missing in $EnvConfigPath (secrets omitted)."
    }
}
if (-not (Test-Path -LiteralPath $cfg.db)) {
    throw "SQLite database not found at $($cfg.db). Restore from backup before starting."
}
if (-not (Test-Path -LiteralPath $cfg.keys)) {
    throw "Signing key directory not found at $($cfg.keys)."
}

$env:RESILINET_DB_PATH = $cfg.db
$env:RESILINET_SIGNING_KEY_DIR = $cfg.keys
$env:RESILINET_JWT_KEY = $cfg.jwt
$env:RESILINET_CORS_ORIGINS = "[`"http://127.0.0.1:$FrontendPort`",`"http://localhost:$FrontendPort`"]"

Push-Location -LiteralPath $repoRoot
try {
    & $PythonExe -m alembic current
    if ($LASTEXITCODE -ne 0) {
        throw "Alembic migration verification failed. Stop running services and migrate safely before launch."
    }

    if ($CheckOnly) {
        Write-Output "CheckOnly passed: configuration, database, signing keys, and Alembic schema verified."
        return
    }

    if (-not (Test-PortListening $BackendPort)) {
        Write-Output "Starting FastAPI backend on http://127.0.0.1:$BackendPort ..."
        Start-Process -FilePath $PythonExe -ArgumentList @(
            "-m", "uvicorn", "backend.exercise:build", "--factory",
            "--host", "127.0.0.1", "--port", "$BackendPort", "--no-access-log"
        ) -WorkingDirectory $repoRoot -WindowStyle Minimized | Out-Null

        Write-Output "Starting Python intelligence worker (sos-en-v2) and Ed25519 receipt worker ..."
        Start-Process -FilePath $PythonExe -ArgumentList @(
            "-m", "backend.worker", "--adapter", "backend.engine_adapter:analyze"
        ) -WorkingDirectory $repoRoot -WindowStyle Minimized | Out-Null
        Start-Process -FilePath $PythonExe -ArgumentList @(
            "-m", "backend.receipt_worker"
        ) -WorkingDirectory $repoRoot -WindowStyle Minimized | Out-Null
        Start-Sleep -Seconds 3
    } else {
        Write-Output "Reusing running backend listener on port $BackendPort."
    }

    if (-not (Test-PortListening $FrontendPort)) {
        if (-not (Test-Path -LiteralPath (Join-Path $frontendDir "dist\index.html"))) {
            Push-Location -LiteralPath $frontendDir
            try {
                $env:VITE_DISASTER_ID = $disasterId
                & npm.cmd run build
                if ($LASTEXITCODE -ne 0) { throw "Connected frontend build failed." }
            } finally { Pop-Location }
        }
        Write-Output "Starting integrated frontend preview on http://127.0.0.1:$FrontendPort ..."
        $env:VITE_PROXY_API = "http://127.0.0.1:$BackendPort"
        Start-Process -FilePath "npm.cmd" -ArgumentList @(
            "run", "preview", "--", "--host", "127.0.0.1", "--port", "$FrontendPort", "--strictPort"
        ) -WorkingDirectory $frontendDir -WindowStyle Minimized | Out-Null
        Start-Sleep -Seconds 2
    } else {
        Write-Output "Reusing running frontend preview on port $FrontendPort."
    }

    $adb = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
    if (Test-Path -LiteralPath $adb) {
        $devLines = & $adb devices 2>$null | Where-Object { $_ -match "\tdevice$" }
        if ($devLines) {
            & $adb reverse "tcp:$FrontendPort" "tcp:$FrontendPort" | Out-Null
            if (Test-PortListening 4173) {
                & $adb reverse "tcp:4173" "tcp:4173" | Out-Null
            }
            Write-Output "ADB reverse forwarding configured for connected Android device."
        } else {
            Write-Output "ADB ready; connect Motorola Edge 60 Pro over USB with debugging enabled to forward port $FrontendPort."
        }
    }

    $health = (Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$BackendPort/api/health/ready" -TimeoutSec 5).Content
    Write-Output "Backend health: $health"
    Write-Output "Coordinator Overview:   http://127.0.0.1:$FrontendPort/#operations"
    Write-Output "Citizen Offline PWA:    http://127.0.0.1:$FrontendPort/#citizen"
    Write-Output "Simulation Laboratory:  http://127.0.0.1:$FrontendPort/#simulation"
    if (Test-PortListening 4173) {
        Write-Output "Fallback Demo (4173):   http://127.0.0.1:4173/#command (preserved)"
    }
} finally {
    Pop-Location
}
