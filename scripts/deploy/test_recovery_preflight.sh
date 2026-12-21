#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/recovery_preflight.sh"

MODE="valid"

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
      case "$MODE" in
        missing_event)
          sql="CREATE TABLE task_recovery_logs (id TEXT, event TEXT CHECK (event IN ('lease_expired')))"
          ;;
        extra_event)
          sql="CREATE TABLE task_recovery_logs (id TEXT, event TEXT CHECK (event IN ('lease_expired','retry_scheduled','retry_exhausted','task_requeued','lease_released','unexpected_event')))"
          ;;
        malformed_event_check)
          sql="CREATE TABLE task_recovery_logs (id TEXT, event TEXT CHECK (event IN ('lease_expired' OR 'retry_scheduled')))"
          ;;
      esac
      jq -cn --arg sql "$sql" \
        '{success:true,result:[{success:true,results:[{sql:$sql}]}]}'
      ;;
    "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index'"*)
      local rows
      rows='[
        {"name":"idx_tasks_lease","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_lease ON tasks (status, lease_until)"},
        {"name":"idx_tasks_retry","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_retry ON tasks (status, next_retry_at)"},
        {"name":"idx_recovery_logs_task","tbl_name":"task_recovery_logs","sql":"CREATE INDEX idx_recovery_logs_task ON task_recovery_logs (task_id, created_at DESC)"}
      ]'
      case "$MODE" in
        missing_index)
          rows='[
            {"name":"idx_tasks_lease","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_lease ON tasks (status, lease_until)"},
            {"name":"idx_tasks_retry","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_retry ON tasks (status, next_retry_at)"}
          ]'
          ;;
        wrong_index_definition)
          rows='[
            {"name":"idx_tasks_lease","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_lease ON tasks (created_at)"},
            {"name":"idx_tasks_retry","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_retry ON tasks (status, next_retry_at)"},
            {"name":"idx_recovery_logs_task","tbl_name":"task_recovery_logs","sql":"CREATE INDEX idx_recovery_logs_task ON task_recovery_logs (task_id, created_at DESC)"}
          ]'
          ;;
        wrong_index_table)
          rows='[
            {"name":"idx_tasks_lease","tbl_name":"task_recovery_logs","sql":"CREATE INDEX idx_tasks_lease ON tasks (status, lease_until)"},
            {"name":"idx_tasks_retry","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_retry ON tasks (status, next_retry_at)"},
            {"name":"idx_recovery_logs_task","tbl_name":"task_recovery_logs","sql":"CREATE INDEX idx_recovery_logs_task ON task_recovery_logs (task_id, created_at DESC)"}
          ]'
          ;;
      esac
      jq -cn --argjson rows "$rows" \
        '{success:true,result:[{success:true,results:$rows}]}'
      ;;
    *)
      echo "Unexpected mock query: $1" >&2
      return 1
      ;;
  esac
}

run_valid_case() {
  MODE="valid"
  validate_recovery_schema
  echo "PASS: valid Recovery schema accepted"
}

run_invalid_case() {
  MODE="$1"
  if validate_recovery_schema; then
    echo "FAIL: invalid schema '$MODE' was accepted" >&2
    exit 1
  fi
  echo "PASS: invalid schema '$MODE' rejected"
}

run_valid_case

for mode in \
  missing_task_column \
  missing_log_column \
  missing_event \
  extra_event \
  malformed_event_check \
  missing_index \
  wrong_index_definition \
  wrong_index_table
do
  run_invalid_case "$mode"
done

echo "All Recovery preflight tests passed."
