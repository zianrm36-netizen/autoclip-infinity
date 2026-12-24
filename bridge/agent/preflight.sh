#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

fail() { printf 'PREFLIGHT FAILED: %s\n' "$1" >&2; exit 1; }

command -v python3 >/dev/null 2>&1 || fail "python3 is not installed"
command -v git >/dev/null 2>&1 || fail "git is not installed"
command -v node >/dev/null 2>&1 || fail "Node.js is not installed"

python3 - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit("PREFLIGHT FAILED: Python 3.10+ is required")
print("Python:", sys.version.split()[0])
PY

node - <<'JS'
const [major, minor] = process.versions.node.split(".").map(Number);
if (major < 22 || (major === 22 && minor < 5)) {
  console.error("PREFLIGHT FAILED: Node.js 22.5+ is required for node:sqlite");
  process.exit(1);
}
try {
  require("node:sqlite");
} catch (error) {
  console.error("PREFLIGHT FAILED: node:sqlite is unavailable:", error.message);
  process.exit(1);
}
console.log("Node.js:", process.versions.node);
JS

git rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "run from a valid Git clone"
test -f bridge/src/worker.js || fail "Bridge Worker source is missing"
test -f bridge/migrations/0005_allow_ubuntu_agent_actions.sql || fail "staged D1 migration is missing"
test -f bridge/agent/agent.py || fail "Ubuntu agent source is missing"

printf '\n[1/4] Compile Python modules\n'
python3 -m compileall -q router scripts bridge/agent

printf '\n[2/4] Run complete Python regression suite\n'
python3 -m unittest discover -s router/tests -t . -b
python3 -m unittest discover -s scripts/harp_v3 -t . -b
python3 -m unittest discover -s scripts/pipeline -t . -b
python3 -m unittest -b scripts/test_autoclip_cli.py
python3 -m unittest scripts.harp.test_analyzer -b
python3 -m unittest scripts.test_bridge_agent bridge.agent.test_agent -v

printf '\n[3/4] Bridge Worker syntax and integration tests\n'
node --check bridge/src/worker.js
node --test bridge/tests/*.test.mjs
bash scripts/deploy/test_recovery_preflight.sh
bash scripts/deploy/test_deploy_order.sh

printf '\n[4/4] Repository and staging checks\n'
printf 'Branch: '
git branch --show-current
if [[ -n "$(git status --porcelain)" ]]; then
  printf 'WARNING: working tree has local changes; preflight did not modify them.\n'
else
  printf 'Working tree: clean\n'
fi

printf '\nPREFLIGHT PASSED. Live connection still requires approved Worker deployment and D1 migration.\n'
