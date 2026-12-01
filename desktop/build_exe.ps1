# Builds the Windows program (dist\PDA-Timetable\PDA-Timetable.exe) and, if Inno Setup is
# installed, the installer (installer\Output\PDA-Timetable-Setup-<version>.exe).
# Run from the timetable-app folder:  powershell -ExecutionPolicy Bypass -File desktop\build_exe.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Create the virtual environment first (see README)." }

& $py -m pip install --quiet -r requirements.txt pyinstaller pywebview
& $py -m PyInstaller --noconfirm --clean --windowed `
  --name "PDA-Timetable" `
  --icon "static\brand\pda.ico" `
  --add-data "static;static" `
  --paths "." `
  --collect-all ortools `
  --collect-submodules uvicorn `
  --collect-data reportlab `
  --collect-all webview `
  --hidden-import app.main `
  --version-file "desktop\version_info.txt" `
  "desktop\launcher.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "Program built: dist\PDA-Timetable\PDA-Timetable.exe"

$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
  & $iscc "installer\pda-timetable.iss"
  if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
  Write-Host "Installer built in installer\Output"
} else {
  Write-Host "Inno Setup 6 not found - install it (winget install JRSoftware.InnoSetup) to build the Setup.exe"
}
