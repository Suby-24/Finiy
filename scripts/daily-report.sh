#!/usr/bin/env bash
# Publish the daily report without the server. Prints tickers and percentages only, no amounts.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  source "$ROOT/.env"
  set +a
fi
unset FINIY_DEMO FINIY_DATA_DIR GEMINI_API_KEY
cd "$ROOT/backend"
exec "$ROOT/.venv/bin/python" -m app.report_cli
