#!/usr/bin/env bash
# Start the local backend (127.0.0.1:8000) and UI (127.0.0.1:5173) together. Ctrl+C stops both.
#   scripts/dev.sh          real local data in data/private; the backend reads API keys from .env
#   scripts/dev.sh --demo   synthetic demo data in a temporary folder (deleted on exit); .env is not read
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
DEMO_DIR=""

case "${1:-}" in
  "") ;;
  --demo) DEMO_DIR="$(mktemp -d "${TMPDIR:-/tmp}/finiy-demo.XXXXXX")" ;;
  *) echo "Usage: scripts/dev.sh [--demo]" >&2; exit 2 ;;
esac

cleanup() {
  trap - EXIT INT TERM
  kill $(jobs -p) 2>/dev/null || true
  wait 2>/dev/null || true
  if [[ -n "$DEMO_DIR" ]]; then rm -rf "$DEMO_DIR"; fi
}
trap cleanup EXIT INT TERM

if [[ -n "$DEMO_DIR" ]]; then
  export FINIY_DEMO=1 FINIY_DATA_DIR="$DEMO_DIR"
  (cd "$ROOT/backend" && "$PY" -m app.demo "$DEMO_DIR")
  echo "Demo mode: synthetic data only. data/private is not used."
else
  unset FINIY_DEMO FINIY_DATA_DIR
fi

(
  # Load .env for the backend only: the UI process does not need the keys.
  if [[ -z "$DEMO_DIR" ]]; then
    if [[ -f "$ROOT/.env" ]]; then
      set -a
      source "$ROOT/.env"
      set +a
      unset FINIY_DEMO FINIY_DATA_DIR
    else
      echo "No .env file: chat and price/news refresh need API keys." >&2
    fi
  fi
  cd "$ROOT/backend" && "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
) &
(cd "$ROOT/frontend" && npm run dev) &
echo "Open http://127.0.0.1:5173  (Ctrl+C to stop)"
wait
