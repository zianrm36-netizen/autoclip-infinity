#!/usr/bin/env bash

validate_recovery_schema() {
  local recovery_cols log_cols log_sql indexes_json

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

  indexes_json="$(
    d1_query "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' AND name IN ('idx_tasks_lease','idx_tasks_retry','idx_recovery_logs_task');" |
      jq -ce '.result[0].results'
  )" || return 1

  python3 - "$log_sql" "$indexes_json" <<'PY'
import json
import re
import sys

log_sql, indexes_json = sys.argv[1], sys.argv[2]
expected_events = {
    "lease_expired",
    "retry_scheduled",
    "retry_exhausted",
    "task_requeued",
    "lease_released",
}

checks = re.findall(
    r"CHECK\s*\(\s*event\s+IN\s*\(([^)]*)\)\s*\)",
    log_sql,
    flags=re.IGNORECASE,
)

if len(checks) != 1:
    raise SystemExit(
        "Preflight failed: recovery event CHECK constraint is missing or ambiguous."
    )

event_list = checks[0]
if not re.fullmatch(
    r"\s*'[a-z_]+'\s*(?:,\s*'[a-z_]+'\s*)*",
    event_list,
):
    raise SystemExit(
        "Preflight failed: recovery event CHECK constraint is malformed."
    )

events = re.findall(r"'([a-z_]+)'", event_list)
if len(events) != len(expected_events) or set(events) != expected_events:
    raise SystemExit(
        "Preflight failed: recovery event CHECK constraint does not exactly match migration 0004."
    )

expected_indexes = {
    "idx_tasks_lease": (
        "tasks",
        "create index idx_tasks_lease on tasks (status, lease_until)",
    ),
    "idx_tasks_retry": (
        "tasks",
        "create index idx_tasks_retry on tasks (status, next_retry_at)",
    ),
    "idx_recovery_logs_task": (
        "task_recovery_logs",
        "create index idx_recovery_logs_task on task_recovery_logs (task_id, created_at desc)",
    ),
}

try:
    rows = json.loads(indexes_json)
except json.JSONDecodeError:
    raise SystemExit("Preflight failed: could not parse Recovery index metadata.")

actual = {row.get("name"): row for row in rows}

for name, (expected_table, expected_sql) in expected_indexes.items():
    row = actual.get(name)

    if not row:
        raise SystemExit(
            f"Preflight failed: required Recovery index {name} is missing."
        )

    if row.get("tbl_name") != expected_table:
        raise SystemExit(
            f"Preflight failed: Recovery index {name} targets the wrong table."
        )

    sql = re.sub(r"\s+", " ", (row.get("sql") or "").strip()).lower()

    if sql != expected_sql:
        raise SystemExit(
            f"Preflight failed: Recovery index {name} definition does not match migration 0004."
        )

print("Recovery event constraint and index definitions verified.")
PY
  local status=$?
  [[ "$status" -eq 0 ]] || return "$status"

  echo "Recovery schema, constraints, and indexes verified."
}
