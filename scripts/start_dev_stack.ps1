# Local development only. No delete, reset, policy change or forced port cleanup.
[CmdletBinding()]
param(
    [ValidateSet("clean","demo")][string]$Mode = "clean",
    [string]$DataDir = (Join-Path $env:LOCALAPPDATA "ResiliNet\dev"),
    [string]$VenvDir = (Join-Path $env:LOCALAPPDATA "ResiliNet\venv-313"),
    [string]$PythonExe,
    [ValidateRange(1,65535)][int]$BackendPort = 8000,
    [ValidateRange(1,65535)][int]$FrontendPort = 5173,
    [switch]$StartFrontend,
    [switch]$InstallFrontend,
    [switch]$CheckOnly,
    [switch]$SmokeTest
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root "frontend"
$owned = [System.Collections.Generic.List[System.Diagnostics.Process]]::new()
$prior = @{}
foreach ($name in @("UV_PROJECT_ENVIRONMENT","UV_LINK_MODE","RESILINET_DB_PATH","RESILINET_SIGNING_KEY_DIR",
        "RESILINET_DEMO_TOKEN","RESILINET_FIELD_PASSWORD","VITE_PROXY_API","VITE_DISASTER_ID")) {
    $prior[$name] = [Environment]::GetEnvironmentVariable($name)
}

function Invoke-StackPython([string[]]$Arguments) {
    & $python @Arguments
    if ($LASTEXITCODE) { throw "Python failed. Check the preceding error and the Windows startup guide." }
}
function Start-StackChild([string]$Executable, [string]$Arguments, [string]$Directory) {
    $child = Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $Directory -WindowStyle Hidden -PassThru
    $owned.Add($child)
    return $child
}
function Assert-FreeStackPort([int]$Port) {
    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if ($listeners | Where-Object { $_.Port -eq $Port }) {
        throw "Port $Port is occupied. Choose another -BackendPort or -FrontendPort."
    }
}

Push-Location -LiteralPath $root
try {
    if ($env:RESILINET_ENVIRONMENT -and $env:RESILINET_ENVIRONMENT -ne "development") { throw "Development only." }
    if ($SmokeTest -and $CheckOnly) { throw "Choose one of -SmokeTest and -CheckOnly." }
    if (-not $CheckOnly) {
        Assert-FreeStackPort $BackendPort
        if ($StartFrontend) {
            if ($BackendPort -eq $FrontendPort) { throw "Choose distinct ports." }
            Assert-FreeStackPort $FrontendPort
        }
    }
    if ($StartFrontend -or $InstallFrontend) {
        $node = (Get-Command node.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
        if ($InstallFrontend -or -not (Test-Path -LiteralPath (Join-Path $frontend "node_modules\vite\bin\vite.js"))) {
            Push-Location -LiteralPath $frontend
            try {
                & npm.cmd ci --no-fund
                if ($LASTEXITCODE) { throw "npm ci failed." }
            } finally { Pop-Location }
        }
    }
    if ($PythonExe) {
        $python = (Resolve-Path -LiteralPath $PythonExe).Path
    } else {
        $env:UV_PROJECT_ENVIRONMENT = $VenvDir
        $env:UV_LINK_MODE = "copy"
        & uv sync --locked --group browser
        if ($LASTEXITCODE) { throw "Install uv and a supported Python 3.13 build, or use -PythonExe with installed dependencies." }
        $python = (Resolve-Path -LiteralPath (Join-Path $VenvDir "Scripts\python.exe")).Path
    }
    $folder = Join-Path $DataDir $Mode
    $env:RESILINET_DB_PATH = Join-Path $folder "stack.sqlite3"
    $env:RESILINET_SIGNING_KEY_DIR = Join-Path $folder "keys"
    if ($env:RESILINET_SIGNING_ACTIVE_KEY_ID) { throw "Clear the signing-key override before using this isolated stack." }
    Invoke-StackPython @("-c","import sys,sqlite3; print(sys.version.split()[0], sqlite3.sqlite_version); sys.exit(0 if sys.version_info[:2]==(3,13) else 'Python 3.13 required')")
    if ($Mode -eq "demo") {
        $env:VITE_DISASTER_ID = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001"
        if ($env:RESILINET_DEMO_TOKEN -cnotmatch '^[a-zA-Z0-9]{32,256}$' -or
            $env:RESILINET_FIELD_PASSWORD -cnotmatch '^[a-zA-Z0-9]{32,256}$' -or
            $env:RESILINET_DEMO_TOKEN -ceq $env:RESILINET_FIELD_PASSWORD) {
            throw "Set distinct RESILINET_DEMO_TOKEN and RESILINET_FIELD_PASSWORD as documented."
        }
    }
    Invoke-StackPython @("-m","alembic","upgrade","head")
    Invoke-StackPython @("-m","alembic","current","--check-heads")
    if ($Mode -eq "demo") {
        Invoke-StackPython @("-m","backend.exercise","--ensure")
    }
    $env:RESILINET_DEMO_TOKEN = $null
    $env:RESILINET_FIELD_PASSWORD = $null
    if ($CheckOnly) { Write-Host "Setup checked ($Mode)."; return }
    $api = "http://127.0.0.1:$BackendPort"
    $server = Start-StackChild $python "-m uvicorn backend.main:app --host 127.0.0.1 --port $BackendPort --no-access-log" $root
    $null = Start-StackChild $python "-m backend.worker --adapter backend.engine_adapter:analyze" $root
    $null = Start-StackChild $python "-m backend.receipt_worker" $root
    if ($StartFrontend) {
        $env:VITE_PROXY_API = $api
        if (-not $env:VITE_DISASTER_ID) { Write-Warning "No VITE_DISASTER_ID. The clean frontend uses the prototype until configured." }
        $null = Start-StackChild $node "node_modules/vite/bin/vite.js --host 127.0.0.1 --port $FrontendPort --strictPort" $frontend
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    do {
        if ($owned | Where-Object { $_.HasExited }) { throw "A stack process exited during startup." }
        try {
            $health = Invoke-RestMethod -Uri "$api/api/health/dependencies" -TimeoutSec 3
            $ok = $health.ready -and $health.worker -eq "ready" -and $health.receipt_worker -eq "ready"
            if ($Mode -eq "demo") { $ok = $ok -and $health.signing -eq "ready" }
            if ($ok -and $StartFrontend) {
                $web = "http://127.0.0.1:$FrontendPort"
                $ok = (Invoke-RestMethod "$web/api/health/live" -TimeoutSec 3).status -eq "alive"
                $ok = $ok -and (Invoke-WebRequest "$web/" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200
            }
            if ($ok) { break }
        } catch { $ok = $false }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $ok) { throw "Startup readiness deadline exceeded." }
    Write-Host "Ready ($Mode) $api, both worker heartbeats present, signing $($health.signing)"
    if ($StartFrontend) { Write-Host "Frontend and API proxy ready $web" }
    if ($SmokeTest) { return }
    Write-Host "Press Ctrl+C in this terminal to stop this stack."
    while (-not $server.HasExited) {
        if ($owned | Where-Object { $_.HasExited }) { throw "A stack process stopped." }
        Start-Sleep -Seconds 1
    }
    if ($server.ExitCode) { throw "Backend stopped unexpectedly." }
} finally {
    $owned.Reverse()
    foreach ($proc in $owned) {
        if (-not $proc.HasExited) {
            try { $proc.Kill(); $null = $proc.WaitForExit(5000) } catch { Write-Warning "Check child PID $($proc.Id)" }
        }
        $proc.Dispose()
    }
    foreach ($name in $prior.Keys) { [Environment]::SetEnvironmentVariable($name, $prior[$name]) }
    Pop-Location
}
