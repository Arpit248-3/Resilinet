# Copies the configured local demonstration password to the Windows clipboard without printing it.
[CmdletBinding()]
param(
    [ValidateSet("demo", "field")][string]$Account = "demo",
    [string]$EnvConfigPath = (Join-Path $env:LOCALAPPDATA "ResiliNet\live-phase7\env.json")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $EnvConfigPath)) {
    throw "Demonstration config file not found at $EnvConfigPath."
}

$cfg = Get-Content -LiteralPath $EnvConfigPath -Raw | ConvertFrom-Json
$secret = $cfg.$Account
if ([string]::IsNullOrWhiteSpace($secret)) {
    throw "Account '$Account' password is missing in $EnvConfigPath."
}

Set-Clipboard -Value $secret
$secret = $null
Write-Output "Password for account '$Account' copied to Windows clipboard (not printed). Paste it into the sign-in form and save in your browser password manager."
