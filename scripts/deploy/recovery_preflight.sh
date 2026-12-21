#!/usr/bin/env bash

validate_recovery_schema() {
  local recovery_cols log_cols log_sql indexes

  recovery_cols="$(
    d1_query "PRAGMA table_info(tasks);" |
    jq -er '[.result[0].results[].name |
      select(. == "attempt_count" or . == "max_attempts" or
             . == "lease_owner" or . == "lease_token" or
             . == "lease_until" or . == "heartbeat_at" or
             . == "next_retry_at")] | sort | join(",")'
  )" || return 1

  [[ "$recovery_cols" == "attempt_count,heartbeat_at,lease_owner,lease_token,lease_until,max_attempts,next_retry_at" ]] || {
    echo "Preflight failed: Recovery task columns are incomplete." >&2
    return 1
  }

  log_cols="$(
    d1_query "PRAGMA table_info(task_recovery_logs);" |
    jq -er '[.result[0].results[].name] | sort | join(",")'
  )" || return 1

  [[ "$log_cols" == "attempt_count,created_at,event,id,lease_owner,task_id" ]] || {
    echo "Preflight failed: recovery log columns do not match migration 0004." >&2
    return 1
  }

  log_sql="$(
    d1_query "SELECT sql FROM sqlite_master WHERE type='table' AND name='task_recovery_logs';" |
    jq -er '.result[0].results[0].sql // empty'
  )" || return 1

  for event in lease_expired retry_scheduled retry_exhausted task_requeued lease_released; do
    grep -Eiq "'${event}'" <<< "$log_sql" || {
      echo "Preflight failed: recovery log event constraint is incomplete." >&2
      return 1
    }
  done

  indexes="$(
    d1_query "SELECT name FROM sqlite_master WHERE type='index';" |
    jq -er '[.result[0].results[].name] | join(",")'
  )" || return 1

  for required in idx_tasks_lease idx_tasks_retry idx_recovery_logs_task; do
    [[ ",$indexes," == *",$required,"* ]] || {
      echo "Preflight failed: required Recovery index $required is missing." >&2
      return 1
    }
  done

  echo "Recovery schema, constraints, and indexes verified."
}
