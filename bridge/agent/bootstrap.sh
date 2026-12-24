#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

command -v python3 >/dev/null 2>&1 || {
  echo "python3 is required. Install Python 3.10+ and python3-venv first." >&2
  exit 1
}

python3 - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit("Python 3.10+ is required.")
PY

if [[ ! -d .venv ]]; then
  python3 -m venv .venv || {
    echo "Could not create .venv. On Ubuntu, install python3-venv and retry." >&2
    exit 1
  }
fi

.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo
echo "Bootstrap complete."
echo "Next:"
echo "  source .venv/bin/activate"
echo "  bash bridge/agent/preflight.sh"
echo
echo "Node.js 22.5+ is required for the complete Bridge test preflight."
echo "This script does not configure secrets, contact the live Bridge, deploy, or migrate D1."
