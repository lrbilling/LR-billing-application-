#!/usr/bin/env bash
set -euo pipefail

# Thin macOS/Linux wrapper for daily backend/scripts/backup_neon_to_local.py
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV_PY="$BACKEND_DIR/.venv/bin/python"

if [ -x "$VENV_PY" ]; then
  exec "$VENV_PY" "$SCRIPT_DIR/backup_neon_to_local.py" "$@"
else
  exec python3 "$SCRIPT_DIR/backup_neon_to_local.py" "$@"
fi
