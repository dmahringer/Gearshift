# Builds dist\Gearshift (the app) and dist\Gearshift-<version>-Windows-x64-Setup.exe.
# Needs Python with  pip install -e .[windows-build]  and Inno Setup 6.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
$python = if ($env:GEARSHIFT_PYTHON) { $env:GEARSHIFT_PYTHON } else { ".venv\Scripts\python.exe" }

function Run($exe) {
    & $exe @args
    if ($LASTEXITCODE -ne 0) { throw "$exe failed with exit code $LASTEXITCODE" }
}

Run $python packaging\windows\make_icon.py
Run $python -m PyInstaller --noconfirm --workpath build\windows\pyinstaller packaging\windows\Gearshift.spec

$version = & $python -c "from gearshift import __version__; print(__version__)"
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 is missing: winget install JRSoftware.InnoSetup" }
Run $iscc /Qp "/DAppVersion=$version" packaging\windows\installer.iss
Write-Host "Installer: dist\Gearshift-$version-Windows-x64-Setup.exe"
