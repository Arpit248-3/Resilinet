# Safe non-destructive wireless HTTPS launcher for ResiliNet (ports 8000 + 4180 + Caddy 8443).
# Preserves existing live SQLite data, signing keys, and the fallback preview on port 4173.
[CmdletBinding()]
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 4180,
    [int]$HttpsPort = 8443,
    [string]$EnvConfigPath = (Join-Path $env:LOCALAPPDATA "ResiliNet\live-phase7\env.json"),
    [string]$PythonExe = (Join-Path $env:LOCALAPPDATA "ResiliNet\venv-integration\Scripts\python.exe"),
    [switch]$Rebuild,
    [switch]$InstallWindowsCert,
    [switch]$CheckOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$frontendDir = Join-Path $repoRoot "frontend"
$distDir = Join-Path $frontendDir "dist"
$stateDir = Join-Path $env:LOCALAPPDATA "ResiliNet\live-phase7"
$tlsDir = Join-Path $stateDir "tls"
$disasterId = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001"

function Find-CaddyExe {
    $cmd = Get-Command caddy -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $wingetMatch = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter "caddy.exe" -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty FullName
    if ($wingetMatch) { return $wingetMatch }
    throw "Caddy reverse proxy executable not found. Run 'winget install CaddyServer.Caddy' first."
}

function Get-PrimaryLanIp {
    $ips = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object {
            $_.IPAddress -notlike "127.*" -and
            $_.IPAddress -notlike "169.254.*" -and
            $_.InterfaceAlias -notmatch "WSL|Hyper-V|vEthernet|Loopback|VirtualBox|VMware"
        })
    $wifiFirst = $ips | Sort-Object -Property @{
        Expression = {
            if ($_.InterfaceAlias -match "Local Area Connection\*") { 0 }
            elseif ($_.InterfaceAlias -match "Wi-Fi") { 1 }
            elseif ($_.InterfaceAlias -match "Ethernet") { 2 }
            else { 3 }
        }
    } | Select-Object -First 1
    if ($wifiFirst) { return $wifiFirst.IPAddress }
    return "127.0.0.1"
}

$caddyExe = Find-CaddyExe

# Step 1: Ensure backend, workers, DB, and :4180 fallback are running safely via start_integrated_demo.ps1
$demoArgs = @{
    BackendPort = $BackendPort
    FrontendPort = $FrontendPort
    EnvConfigPath = $EnvConfigPath
    PythonExe = $PythonExe
}
if ($CheckOnly) { $demoArgs.CheckOnly = $true }
& (Join-Path $PSScriptRoot "start_integrated_demo.ps1") @demoArgs

if ($Rebuild -or -not (Test-Path -LiteralPath (Join-Path $distDir "index.html"))) {
    Write-Output "Building connected frontend production bundle (VITE_DISASTER_ID=$disasterId)..."
    Push-Location -LiteralPath $frontendDir
    try {
        $env:VITE_DISASTER_ID = $disasterId
        Remove-Item Env:VITE_EXERCISE -ErrorAction SilentlyContinue
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend production build failed." }
    } finally {
        Pop-Location
    }
}

# Step 2: Discover current active LAN IP, Wi-Fi SSID & profile
$lanIp = Get-PrimaryLanIp
$allIps = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object -ExpandProperty IPAddress)

$wifiSsid = ""
$netCategory = ""
try {
    $wlanLine = (netsh wlan show interfaces 2>$null | Select-String "^\s*SSID\s*:\s*(.+)$" | Select-Object -First 1)
    if ($wlanLine) { $wifiSsid = $wlanLine.Matches[0].Groups[1].Value.Trim() }
    $prof = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($prof) { $netCategory = [string]$prof.NetworkCategory }
} catch {
    # Non-fatal if wireless interface metadata is unavailable
}

# Step 3: Ensure ResiliNet Local Demo CA + SAN leaf certificate + Caddyfile
$tlsArgs = @(
    (Join-Path $PSScriptRoot "tls_ca.py"),
    "--tls-dir", $tlsDir,
    "--state-dir", $stateDir,
    "--repo-root", $repoRoot,
    "--dist-dir", $distDir,
    "--backend-port", "$BackendPort",
    "--https-port", "$HttpsPort",
    "--lan-ip", $lanIp,
    "--wifi-ssid", $wifiSsid,
    "--network-category", $netCategory
)
foreach ($ip in $allIps) {
    $tlsArgs += @("--extra-ip", $ip)
}
$tlsResult = (& $PythonExe @tlsArgs) | ConvertFrom-Json

if ($InstallWindowsCert) {
    Write-Output "Requesting Windows CurrentUser Root store import for $($tlsResult.ca_crt)..."
    & certutil.exe -user -addstore Root $tlsResult.ca_crt
}

if ($CheckOnly) {
    Write-Output "CheckOnly passed: Caddyfile & TLS SAN certificate ready for $($tlsResult.https_origin)."
    return
}

# Step 4: Start or reload Caddy HTTPS proxy on port 8443 without touching 4173 or SQLite
$existingCaddy = Get-CimInstance Win32_Process -Filter "Name='caddy.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*live-phase7*Caddyfile*" }
if ($existingCaddy) {
    foreach ($proc in $existingCaddy) {
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 400
}

Write-Output "Starting trusted wireless HTTPS reverse proxy on $($tlsResult.https_origin) ..."
Start-Process -FilePath $caddyExe -ArgumentList @(
    "run", "--config", $tlsResult.caddyfile, "--adapter", "caddyfile"
) -WorkingDirectory $stateDir -WindowStyle Minimized | Out-Null
Start-Sleep -Seconds 2

# Step 5: Verify actual TLS handshake + health + CA safety through Caddy using our local Root CA
$verifyPy = @"
import json, ssl, urllib.request
ctx = ssl.create_default_context(cafile=r'$($tlsResult.ca_crt)')
with urllib.request.urlopen('https://$lanIp`:$HttpsPort/api/health/ready', context=ctx, timeout=5) as r:
    body = json.loads(r.read())
with urllib.request.urlopen('https://$lanIp`:$HttpsPort/wireless-info.json', context=ctx, timeout=5) as w:
    info = json.loads(w.read())
with urllib.request.urlopen('https://$lanIp`:$HttpsPort/resilinet-ca.crt', context=ctx, timeout=5) as c:
    ca_bytes = c.read()
assert b'BEGIN CERTIFICATE' in ca_bytes and b'PRIVATE KEY' not in ca_bytes
with urllib.request.urlopen('https://$lanIp`:$HttpsPort/resilinet-ca.key', context=ctx, timeout=5) as k:
    assert b'PRIVATE KEY' not in k.read()
print('HTTPS_READY:', body.get('ready'), body.get('status'), 'ORIGIN:', info.get('https_origin'), 'CA_BYTES:', len(ca_bytes))
"@
$verifyPy | & $PythonExe -
if ($LASTEXITCODE -ne 0) {
    throw "Wireless HTTPS verification failed on https://$lanIp`:$HttpsPort."
}

Write-Output ""
Write-Output "=== ResiliNet Wireless HTTPS & Stakeholder URLs ==="
Write-Output "Primary Wireless Origin:      $($tlsResult.https_origin)"
Write-Output "Stakeholder Portal & Links:   $($tlsResult.https_origin)/#portal"
Write-Output "Citizen Offline PWA:          $($tlsResult.https_origin)/#citizen"
Write-Output "Community Volunteer Desk:     $($tlsResult.https_origin)/#volunteer"
Write-Output "Field Responder Missions:     $($tlsResult.https_origin)/#missions"
Write-Output "Public Receipt Verifier:      $($tlsResult.https_origin)/#verify"
Write-Output "Coordinator Command Center:   $($tlsResult.https_origin)/#operations"
Write-Output "Public Root CA Download:      $($tlsResult.https_origin)/resilinet-ca.crt"
Write-Output "USB Preview (Preserved):      http://127.0.0.1:$FrontendPort/#operations"
Write-Output "Fallback Demo (Preserved):    http://127.0.0.1:4173/#command"
if ($tlsResult.wireless_info.client_isolation_risk) {
    Write-Warning "Detected shared/public Wi-Fi ('$wifiSsid' / $netCategory). Campus APs often block peer-to-peer Wi-Fi access. Switch phone & laptop to a private Mobile Hotspot if phone cannot reach $($tlsResult.https_origin)."
}
