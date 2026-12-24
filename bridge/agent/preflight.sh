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

printf '\n[1/3] Python syntax and agent unit tests\n'
python3 -m py_compile bridge/agent/agent.py bridge/agent/test_agent.py
python3 -m unittest bridge.agent.test_agent -v

printf '\n[2/3] Bridge Worker tests\n'
node --test bridge/tests/*.test.mjs

printf '\n[3/3] Repository and staging checks\n'
printf 'Branch: '
git branch --show-current
if [[ -n "$(git status --porcelain)" ]]; then
  printf 'WARNING: working tree has local changes; preflight did not modify them.\n'
else
  printf 'Working tree: clean\n'
fi

printf '\nPREFLIGHT PASSED. Live connection still requires approved Worker deployment and D1 migration.\n'
