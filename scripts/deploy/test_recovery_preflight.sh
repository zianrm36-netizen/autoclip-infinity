#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/recovery_preflight.sh"

MODE="${1:-valid}"

d1_query() {
  case "$1" in
    "PRAGMA table_info(tasks);"*)
      local names='["id","action","payload_json","status","result_json","error_text","created_at","updated_at","attempt_count","max_attempts","lease_owner","lease_token","lease_until","heartbeat_at","next_retry_at"]'
      if [[ "$MODE" == "missing_task_column" ]]; then
        names='["id","action","payload_json","status","result_json","error_text","created_at","updated_at","attempt_count","max_attempts","lease_owner","lease_token","lease_until","heartbeat_at"]'
      fi
      jq -cn --argjson names "$names" \
        '{success:true,result:[{success:true,results:[$names[] | {name:.}]}]}'
      ;;
    "PRAGMA table_info(task_recovery_logs);"*)
      local names='["id","task_id","event","attempt_count","lease_owner","created_at"]'
      if [[ "$MODE" == "missing_log_column" ]]; then
        names='["id","task_id","event","attempt_count","created_at"]'
      fi
      jq -cn --argjson names "$names" \
        '{success:true,result:[{success:true,results:[$names[] | {name:.}]}]}'
      ;;
    "SELECT sql FROM sqlite_master WHERE type='table' AND name='task_recovery_logs';"*)
      local sql="CREATE TABLE task_recovery_logs (id TEXT PRIMARY KEY, task_id TEXT NOT NULL, event TEXT NOT NULL CHECK (event IN ('lease_expired','retry_scheduled','retry_exhausted','task_requeued','lease_released')), attempt_count INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, created_at TEXT NOT NULL)"
      if [[ "$MODE" == "missing_event" ]]; then
        sql="CREATE TABLE task_recovery_logs (id TEXT, event TEXT CHECK (event IN ('lease_expired')))"
      fi
      jq -cn --arg sql "$sql" \
        '{success:true,result:[{success:true,results:[{sql:$sql}]}]}'
      ;;
    "SELECT name FROM sqlite_master WHERE type='index';"*)
      local names='["idx_tasks_lease","idx_tasks_retry","idx_recovery_logs_task"]'
      if [[ "$MODE" == "missing_index" ]]; then
        names='["idx_tasks_lease","idx_tasks_retry"]'
      fi
      jq -cn --argjson names "$names" \
        '{success:true,result:[{success:true,results:[$names[] | {name:.}]}]}'
      ;;
    *)
      echo "Unexpected mock query: $1" >&2
      return 1
      ;;
  esac
}

if [[ "$MODE" == "valid" ]]; then
  validate_recovery_schema
  echo "PASS: valid Recovery schema accepted"
else
  if validate_recovery_schema; then
    echo "FAIL: invalid schema '$MODE' was accepted" >&2
    exit 1
  fi
  echo "PASS: invalid schema '$MODE' rejected"
fi
