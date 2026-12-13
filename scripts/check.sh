#!/usr/bin/env bash
# Local CI: lint, format, types, tests. Merge only when this passes (README_DEVELOPMENT_GUIDE §4).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-.venv/bin/python}

echo "== ruff check";   "$PY" -m ruff check mas tests prototype/observer prototype/tests
echo "== ruff format";  "$PY" -m ruff format --check mas tests prototype/observer prototype/tests
echo "== mypy";         "$PY" -m mypy mas
echo "== mypy observer"; (cd prototype && "../$PY" -m mypy observer --ignore-missing-imports)
echo "== pytest";       "$PY" -m pytest "$@"
echo "== schema export"; "$PY" -m mas.contracts export-schema --out build/json-schema >/dev/null
echo "== config check"; "$PY" -m mas.config check configs/experiments/dev-smoke.yaml >/dev/null
if [ -d apps/desktop/node_modules ]; then
  echo "== desktop app"; (cd apps/desktop && npm run --silent check >/dev/null)
else
  echo "== desktop app: skipped (run npm install in apps/desktop)"
fi
if [ -d prototype/frontend/node_modules ]; then
  echo "== observer dashboard"; (cd prototype/frontend && npm run --silent check >/dev/null)
else
  echo "== observer dashboard: skipped (run npm install in prototype/frontend)"
fi
echo "All checks passed."
