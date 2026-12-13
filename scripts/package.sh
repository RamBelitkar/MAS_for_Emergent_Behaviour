#!/usr/bin/env bash
# Build the lab installer on Linux (README_INSTALLATION §7): build/installer/MAS-Lab-<version>.AppImage
# For the Windows .exe run scripts\package.ps1 on a Windows PC (PyInstaller cannot cross-build).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-.venv/bin/python}
[ -x "$PY" ] || { python3 -m venv .venv; PY=.venv/bin/python; }
echo "== python packages";   "$PY" -m pip install -q -e . "pyinstaller>=6.10"
echo "== observer dashboard"; (cd prototype/frontend && npm ci --silent && npm run --silent build >/dev/null)
echo "== mas-node";           "$PY" -m PyInstaller --noconfirm --log-level WARN --distpath build/package \
                                --workpath build/pyinstaller packaging/mas-node.spec
echo "== smoke test";         build/package/mas-node/mas-node --version
echo "== desktop app";        (cd apps/desktop && npm ci --silent && npm run --silent dist:linux)
ls -l build/installer/*.AppImage
