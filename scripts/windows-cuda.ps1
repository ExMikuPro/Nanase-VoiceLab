#Requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$uv = (Get-Command uv.exe -ErrorAction Stop).Source

Push-Location $root
try {
    & $uv run --locked --python 3.12 python -m scripts.windows_service --port $Port
    if ($LASTEXITCODE -ne 0) { throw "VoiceLab exited with code $LASTEXITCODE." }
} finally {
    Pop-Location
}
