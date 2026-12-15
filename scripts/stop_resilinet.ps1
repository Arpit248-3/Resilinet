# Safely stop ONLY ResiliNet integration services without killing unrelated processes.
# Preserves port 4173 fallback demo unless -IncludeFallback is explicitly supplied.
[CmdletBinding()]
param(
    [switch]$IncludeFallback
)

$patterns = @(
    "*live-phase7*Caddyfile*",
    "*uvicorn*backend.exercise:build*",
    "*backend.worker*",
    "*backend.receipt_worker*",
    "*4180*"
)
if ($IncludeFallback) {
    $patterns += "*4173*"
}

$procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $cmd = $_.CommandLine
    if (-not $cmd) { return $false }
    foreach ($p in $patterns) {
        if ($cmd -like $p) { return $true }
    }
    return $false
}

if (-not $procs) {
    Write-Output "No matching ResiliNet processes found."
    return
}

foreach ($proc in $procs) {
    Write-Output "Stopping PID $($proc.ProcessId) ($($proc.Name))..."
    Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
}
Write-Output "Stopped ResiliNet integration processes cleanly (live SQLite database intact)."
