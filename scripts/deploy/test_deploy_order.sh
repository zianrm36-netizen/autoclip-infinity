#!/usr/bin/env bash
set -euo pipefail

WORKFLOW=".github/workflows/deploy-autoclip-bridge.yml"

line_of() {
  local line
  line="$(grep -nF -- "$1" "$WORKFLOW" | head -n1 | cut -d: -f1)"
  [[ -n "$line" ]] || {
    echo "FAIL: missing marker: $1" >&2
    exit 1
  }
  printf '%s' "$line"
}

source_line="$(line_of 'source ../scripts/deploy/recovery_preflight.sh')"
preflight="$(line_of 'validate_legacy_schema')"
maintenance_on="$(line_of '--var MAINTENANCE_MODE:true')"
ingress="$(line_of 'Maintenance ingress: PASS')"
bookmark="$(line_of 'Capture D1 recovery bookmark after maintenance')"
upload="$(line_of 'Upload D1 recovery checkpoint')"
baseline="$(line_of 'Establishing verified legacy migration baseline.')"
migration="$(line_of 'd1 migrations apply autoclip-bridge-db')"
schema="$(line_of 'validate_recovery_schema')"
ledger="$(line_of 'Recovery and Ubuntu agent schema migrations: PASS')"
maintenance_off="$(line_of '--var MAINTENANCE_MODE:false')"
restore="$(line_of 'Post-deploy smoke test failed; restoring maintenance mode.')"
smoke="$(line_of 'Post-deploy smoke test: PASS')"

(( source_line < preflight ))
(( preflight < maintenance_on ))
(( maintenance_on < ingress ))
(( ingress < bookmark ))
(( bookmark < upload ))
(( upload < baseline ))
(( baseline < migration ))
(( migration < schema ))
(( schema < ledger ))
(( ledger < maintenance_off ))
(( maintenance_off < restore ))
(( restore < smoke ))

grep -Fq 'health_code" == "200" && "$maintenance_code" == "503"' "$WORKFLOW"
grep -Fq 'api_code" != "401"' "$WORKFLOW"
grep -Fq 'bookmark:$bookmark' "$WORKFLOW"
grep -Fq "name='0005_allow_ubuntu_agent_actions.sql'" "$WORKFLOW"
grep -Fq 'if-no-files-found: error' "$WORKFLOW"

echo "PASS: preflight precedes maintenance."
echo "PASS: maintenance ingress is verified before checkpoint."
echo "PASS: checkpoint is uploaded before D1 writes."
echo "PASS: migration and ledger verification precede reopening."
echo "PASS: failed smoke test restores maintenance."
