# Build the lab installer on Windows (README_INSTALLATION §7): build\installer\MAS-Lab-Setup-<version>.exe
# Needs (on the build PC only): Python 3.11 or 3.12, Node.js 20+, Git. The lab PCs need none of them.
# Run from the repository folder in PowerShell:   powershell -ExecutionPolicy Bypass -File scripts\package.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Step($name, [scriptblock]$cmd) {
  Write-Host "== $name"
  & $cmd
  if ($LASTEXITCODE -ne 0) { throw "$name failed (exit $LASTEXITCODE)" }
}

if (-not (Test-Path .venv\Scripts\python.exe)) { Step "python venv" { py -3 -m venv .venv } }
$py = Resolve-Path .venv\Scripts\python.exe
Step "python packages" { & $py -m pip install -q -e . "pyinstaller>=6.10" }
Step "observer dashboard" { Push-Location prototype\frontend; npm ci --silent; npm run --silent build; Pop-Location }
Step "mas-node" { & $py -m PyInstaller --noconfirm --log-level WARN --distpath build\package --workpath build\pyinstaller packaging\mas-node.spec }
Step "smoke test" { & build\package\mas-node\mas-node.exe --version }
Step "desktop app" { Push-Location apps\desktop; npm ci --silent; npm run --silent dist:win; Pop-Location }
Get-ChildItem build\installer\*.exe | Format-Table Name, Length
Write-Host "Copy build\installer\MAS-Lab-Setup-*.exe to every lab PC (USB stick or network share)."
