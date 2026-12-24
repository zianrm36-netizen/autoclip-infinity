#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/recovery_preflight.sh"

MODE="valid"
LEGACY_MODE=""

d1_query() {
  if [[ -n "$LEGACY_MODE" ]]; then
    case "$1" in
      "SELECT sql FROM sqlite_master WHERE type='table' AND name='tasks';"*)
        local sql="CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process')))"
        if [[ "$LEGACY_MODE" == "recovery" ]]; then
          sql="CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process')), attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0), max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0))"
        fi
        [[ "$LEGACY_MODE" == "bad_action" ]] && sql="CREATE TABLE tasks (action TEXT)"
        jq -cn --arg sql "$sql" \
          '{success:true,result:[{success:true,results:[{sql:$sql}]}]}'
        return
        ;;
      "PRAGMA table_info(tasks);"*)
        local names='["id","action","payload_json","status","result_json","error_text","created_at","updated_at"]'
        case "$LEGACY_MODE" in
          recovery|partial_recovery)
            names='["id","action","payload_json","status","result_json","error_text","created_at","updated_at","attempt_count","max_attempts","lease_owner","lease_token","lease_until","heartbeat_at","next_retry_at"]'
            ;;
        esac
        jq -cn --argjson names "$names" --arg mode "$MODE" \
          '{success:true,result:[{success:true,results:[$names[] | {name:., type:(if . == "attempt_count" or . == "max_attempts" then "INTEGER" else "TEXT" end), notnull:(if . == "attempt_count" or . == "max_attempts" or . == "task_id" or . == "event" or . == "created_at" then 1 else 0 end), dflt_value:(if . == "attempt_count" then "0" elif . == "max_attempts" then "3" else null end), pk:(if . == "id" then 1 else 0 end)} | if ($mode == "bad_task_type" and .name == "attempt_count") then .type = "TEXT" elif ($mode == "bad_attempt_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_attempt" and .name == "attempt_count") then .notnull = 0 elif ($mode == "missing_log_pk" and .name == "id") then .pk = 0 elif ($mode == "bad_log_type" and .name == "event") then .type = "INTEGER" elif ($mode == "bad_log_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_log_field" and .name == "task_id") then .notnull = 0 else . end]}]}'
        return
        ;;
      "SELECT sql FROM sqlite_master WHERE type='table' AND name='diagnostic_reports';"*)
        local sql="CREATE TABLE diagnostic_reports (id TEXT, token_hash TEXT, report_json TEXT, created_at TEXT, expires_at TEXT)"
        [[ "$LEGACY_MODE" == "missing_diag" ]] && sql=""
        if [[ -n "$sql" ]]; then
          jq -cn --arg sql "$sql" \
            '{success:true,result:[{success:true,results:[{sql:$sql}]}]}'
        else
          jq -cn '{success:true,result:[{success:true,results:[]}]}'
        fi
        return
        ;;
      "PRAGMA table_info(diagnostic_reports);"*)
        local names='["id","token_hash","report_json","created_at","expires_at"]'
        jq -cn --argjson names "$names" --arg mode "$MODE" \
          '{success:true,result:[{success:true,results:[$names[] | {name:., type:(if . == "attempt_count" or . == "max_attempts" then "INTEGER" else "TEXT" end), notnull:(if . == "attempt_count" or . == "max_attempts" or . == "task_id" or . == "event" or . == "created_at" then 1 else 0 end), dflt_value:(if . == "attempt_count" then "0" elif . == "max_attempts" then "3" else null end), pk:(if . == "id" then 1 else 0 end)} | if ($mode == "bad_task_type" and .name == "attempt_count") then .type = "TEXT" elif ($mode == "bad_attempt_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_attempt" and .name == "attempt_count") then .notnull = 0 elif ($mode == "missing_log_pk" and .name == "id") then .pk = 0 elif ($mode == "bad_log_type" and .name == "event") then .type = "INTEGER" elif ($mode == "bad_log_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_log_field" and .name == "task_id") then .notnull = 0 else . end]}]}'
        return
        ;;
      "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index'"*)
        local rows
        if [[ "$1" == *"idx_tasks_lease"* ]]; then
          rows='[
            {"name":"idx_tasks_lease","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_lease ON tasks (status, lease_until)"},
            {"name":"idx_tasks_retry","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_retry ON tasks (status, next_retry_at)"},
            {"name":"idx_recovery_logs_task","tbl_name":"task_recovery_logs","sql":"CREATE INDEX idx_recovery_logs_task ON task_recovery_logs (task_id, created_at DESC)"}
          ]'
        else
          rows='[
            {"name":"idx_tasks_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_created ON tasks (created_at DESC)"},
            {"name":"idx_tasks_status_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_status_created ON tasks (status, created_at)"},
            {"name":"idx_diagnostic_reports_expiry","tbl_name":"diagnostic_reports","sql":"CREATE INDEX idx_diagnostic_reports_expiry ON diagnostic_reports (expires_at)"}
          ]'
          case "$LEGACY_MODE" in
            missing_legacy_index)
              rows='[
                {"name":"idx_tasks_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_created ON tasks (created_at DESC)"},
                {"name":"idx_tasks_status_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_status_created ON tasks (status, created_at)"}
              ]'
              ;;
            wrong_legacy_index_definition)
              rows='[
                {"name":"idx_tasks_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_created ON tasks (id)"},
                {"name":"idx_tasks_status_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_status_created ON tasks (status, created_at)"},
                {"name":"idx_diagnostic_reports_expiry","tbl_name":"diagnostic_reports","sql":"CREATE INDEX idx_diagnostic_reports_expiry ON diagnostic_reports (expires_at)"}
              ]'
              ;;
            wrong_legacy_index_table)
              rows='[
                {"name":"idx_tasks_created","tbl_name":"diagnostic_reports","sql":"CREATE INDEX idx_tasks_created ON tasks (created_at DESC)"},
                {"name":"idx_tasks_status_created","tbl_name":"tasks","sql":"CREATE INDEX idx_tasks_status_created ON tasks (status, created_at)"},
                {"name":"idx_diagnostic_reports_expiry","tbl_name":"diagnostic_reports","sql":"CREATE INDEX idx_diagnostic_reports_expiry ON diagnostic_reports (expires_at)"}
              ]'
              ;;
          esac
        fi
        jq -cn --argjson rows "$rows" \
          '{success:true,result:[{success:true,results:$rows}]}'
        return
        ;;
      "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table' AND name='task_recovery_logs';"*)
        local n=0
        [[ "$LEGACY_MODE" == "recovery" ]] && n=1
        jq -cn --argjson n "$n" \
          '{success:true,result:[{success:true,results:[{n:$n}]}]}'
        return
        ;;
      "SELECT sql FROM sqlite_master WHERE type='table' AND name='d1_migrations';"*)
        local sql="CREATE TABLE d1_migrations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)"
        case "$LEGACY_MODE" in
          bad_ledger_schema) sql="CREATE TABLE d1_migrations (id INTEGER, name TEXT UNIQUE, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)" ;;
          bad_ledger_unique) sql="CREATE TABLE d1_migrations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)" ;;
          bad_ledger_pk) sql="CREATE TABLE d1_migrations (id TEXT PRIMARY KEY, name TEXT UNIQUE, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)" ;;
          bad_ledger_applied_at) sql="CREATE TABLE d1_migrations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, applied_at TEXT)" ;;
        esac
        jq -cn --arg sql "$sql" '{success:true,result:[{success:true,results:[{sql:$sql}]}]}'
        return
        ;;
      "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table' AND name='d1_migrations';"*)
        jq -cn '{success:true,result:[{success:true,results:[{n:1}]}]}'
        return
        ;;
      "SELECT name FROM d1_migrations;"*)
        local names='["0001_create_tasks.sql","0002_allow_process_action.sql","0003_create_diagnostic_reports.sql"]'
        case "$LEGACY_MODE" in
          recovery)
            names='["0001_create_tasks.sql","0002_allow_process_action.sql","0003_create_diagnostic_reports.sql","0004_add_task_recovery.sql"]'
            ;;
          bad_ledger)
            names='["0001_create_tasks.sql","0002_allow_process_action.sql"]'
            ;;
        esac
        jq -cn --argjson names "$names" --arg mode "$MODE" \
          '{success:true,result:[{success:true,results:[$names[] | {name:., type:(if . == "attempt_count" or . == "max_attempts" then "INTEGER" else "TEXT" end), notnull:(if . == "attempt_count" or . == "max_attempts" or . == "task_id" or . == "event" or . == "created_at" then 1 else 0 end), dflt_value:(if . == "attempt_count" then "0" elif . == "max_attempts" then "3" else null end), pk:(if . == "id" then 1 else 0 end)} | if ($mode == "bad_task_type" and .name == "attempt_count") then .type = "TEXT" elif ($mode == "bad_attempt_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_attempt" and .name == "attempt_count") then .notnull = 0 elif ($mode == "missing_log_pk" and .name == "id") then .pk = 0 elif ($mode == "bad_log_type" and .name == "event") then .type = "INTEGER" elif ($mode == "bad_log_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_log_field" and .name == "task_id") then .notnull = 0 else . end]}]}'
        return
        ;;
    esac
  fi

  case "$1" in
    "SELECT sql FROM sqlite_master WHERE type='table' AND name='tasks';"*)
      local sql="CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process','agent_diagnostics','repo_status','run_tests')), attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0), max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0))"
      [[ "$MODE" == "bad_attempt_check" ]] && sql="CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process','agent_diagnostics','repo_status','run_tests')), attempt_count INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0))"
      [[ "$MODE" == "bad_max_check" ]] && sql="CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process','agent_diagnostics','repo_status','run_tests')), attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0), max_attempts INTEGER NOT NULL DEFAULT 3)"
      jq -cn --arg sql "$sql" '{success:true,result:[{success:true,results:[{sql:$sql}]}]}'
      ;;
    "PRAGMA table_info(tasks);"*)
      local names='["id","action","payload_json","status","result_json","error_text","created_at","updated_at","attempt_count","max_attempts","lease_owner","lease_token","lease_until","heartbeat_at","next_retry_at"]'
      if [[ "$MODE" == "missing_task_column" ]]; then
        names='["id","action","payload_json","status","result_json","error_text","created_at","updated_at","attempt_count","max_attempts","lease_owner","lease_token","lease_until","heartbeat_at"]'
      fi
      jq -cn --argjson names "$names" --arg mode "$MODE" \
        '{success:true,result:[{success:true,results:[$names[] | {name:., type:(if . == "attempt_count" or . == "max_attempts" then "INTEGER" else "TEXT" end), notnull:(if . == "attempt_count" or . == "max_attempts" or . == "task_id" or . == "event" or . == "created_at" then 1 else 0 end), dflt_value:(if . == "attempt_count" then "0" elif . == "max_attempts" then "3" else null end), pk:(if . == "id" then 1 else 0 end)} | if ($mode == "bad_task_type" and .name == "attempt_count") then .type = "TEXT" elif ($mode == "bad_attempt_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_attempt" and .name == "attempt_count") then .notnull = 0 elif ($mode == "missing_log_pk" and .name == "id") then .pk = 0 elif ($mode == "bad_log_type" and .name == "event") then .type = "INTEGER" elif ($mode == "nullable_log_field" and .name == "task_id") then .notnull = 0 else . end]}]}'
      ;;
    "PRAGMA table_info(task_recovery_logs);"*)
      local names='["id","task_id","event","attempt_count","lease_owner","created_at"]'
      if [[ "$MODE" == "missing_log_column" ]]; then
        names='["id","task_id","event","attempt_count","created_at"]'
      fi
      jq -cn --argjson names "$names" --arg mode "$MODE" \
        '{success:true,result:[{success:true,results:[$names[] | {name:., type:(if . == "attempt_count" or . == "max_attempts" then "INTEGER" else "TEXT" end), notnull:(if . == "attempt_count" or . == "max_attempts" or . == "task_id" or . == "event" or . == "created_at" then 1 else 0 end), dflt_value:(if . == "attempt_count" then "0" elif . == "max_attempts" then "3" else null end), pk:(if . == "id" then 1 else 0 end)} | if ($mode == "bad_task_type" and .name == "attempt_count") then .type = "TEXT" elif ($mode == "bad_attempt_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_attempt" and .name == "attempt_count") then .notnull = 0 elif ($mode == "missing_log_pk" and .name == "id") then .pk = 0 elif ($mode == "bad_log_type" and .name == "event") then .type = "INTEGER" elif ($mode == "bad_log_default" and .name == "attempt_count") then .dflt_value = "1" elif ($mode == "nullable_log_field" and .name == "task_id") then .notnull = 0 else . end]}]}'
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
      local rows='[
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

run_action_case() {
  local label="$1" sql="$2"
  validate_task_action_constraint "$sql"
  echo "PASS: action constraint $label"
}

run_action_invalid_case() {
  local label="$1" sql="$2"
  if validate_task_action_constraint "$sql" >/dev/null 2>&1; then
    echo "FAIL: invalid action constraint '$label' was accepted" >&2
    exit 1
  fi
  echo "PASS: invalid action constraint '$label' rejected"
}

run_legacy_case() {
  LEGACY_MODE="$1"
  validate_legacy_schema
  echo "PASS: legacy preflight '$LEGACY_MODE'"
  LEGACY_MODE=""
}

run_legacy_invalid_case() {
  LEGACY_MODE="$1"
  if validate_legacy_schema >/dev/null 2>&1; then
    echo "FAIL: invalid legacy preflight '$LEGACY_MODE' accepted" >&2
    exit 1
  fi
  echo "PASS: invalid legacy preflight '$LEGACY_MODE' rejected"
  LEGACY_MODE=""
}

run_action_case valid_legacy "CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process')))"
run_action_case valid_agent "CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process','agent_diagnostics','repo_status','run_tests')))"
run_action_invalid_case missing_process "CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list')))"
run_action_invalid_case unknown_agent_action "CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process','agent_diagnostics','repo_status','run_tests','shell')))"
run_action_invalid_case extra_action "CREATE TABLE tasks (action TEXT CHECK (action IN ('submit','status','fetch','list','process','delete')))"
run_action_invalid_case malformed "CREATE TABLE tasks (action TEXT CHECK (action IN ('submit' OR 'process')))"
run_action_invalid_case missing_check "CREATE TABLE tasks (action TEXT NOT NULL)"

run_valid_case
for mode in \
  missing_task_column \
  missing_log_column \
  missing_event \
  extra_event \
  malformed_event_check \
  bad_task_type \
  bad_attempt_default \
  nullable_attempt \
  bad_attempt_check \
  bad_max_check \
  missing_log_pk \
  bad_log_type \
  bad_log_default \
  nullable_log_field \
  missing_index \
  wrong_index_definition \
  wrong_index_table
do
  run_invalid_case "$mode"
done

run_legacy_case legacy
run_legacy_case recovery
run_legacy_invalid_case bad_action
run_legacy_invalid_case missing_diag
run_legacy_invalid_case missing_legacy_index
run_legacy_invalid_case wrong_legacy_index_definition
run_legacy_invalid_case wrong_legacy_index_table
run_legacy_invalid_case bad_ledger
run_legacy_invalid_case bad_ledger_schema
run_legacy_invalid_case bad_ledger_unique
run_legacy_invalid_case bad_ledger_pk
run_legacy_invalid_case bad_ledger_applied_at
run_legacy_invalid_case partial_recovery

echo "All recovery and legacy preflight tests passed."
