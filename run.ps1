# Start the timetable app on Windows (no Docker needed).
# First run creates a virtual environment and installs the libraries.
# Usage:  .\run.ps1            (only this computer: http://localhost:8000)
#         .\run.ps1 -Lan       (other computers on the college network can open it)
param([switch]$Lan, [int]$Port = 8000)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python environment (first run only)..."
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { py -3.12 -m venv .venv 2>$null; if (-not $?) { py -3 -m venv .venv } } else { python -m venv .venv }
    .\.venv\Scripts\python -m pip install --upgrade pip
    .\.venv\Scripts\python -m pip install -r requirements.txt
}

$hostAddr = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
Write-Host ""
Write-Host "Timetable app starting on http://localhost:$Port"
if ($Lan) {
    $ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike "127.*" -and $_.PrefixOrigin -ne "WellKnown" } | Select-Object -First 1).IPAddress
    Write-Host "Other computers on the network: http://${ip}:$Port"
}
Write-Host "First login: see data\FIRST_ADMIN_PASSWORD.txt   (Ctrl+C to stop)"
Write-Host ""
.\.venv\Scripts\python -m uvicorn app.main:app --host $hostAddr --port $Port --workers 1
