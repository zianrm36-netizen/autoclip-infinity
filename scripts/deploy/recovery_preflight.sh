#!/usr/bin/env bash

validate_recovery_schema() {
  local recovery_cols log_cols task_info_json log_info_json task_sql log_sql indexes_json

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

  task_info_json="$(
    d1_query "PRAGMA table_info(tasks);" | jq -ce '.result[0].results'
  )" || return 1

  log_info_json="$(
    d1_query "PRAGMA table_info(task_recovery_logs);" | jq -ce '.result[0].results'
  )" || return 1

  task_sql="$(
    d1_query "SELECT sql FROM sqlite_master WHERE type='table' AND name='tasks';" |
      jq -er '.result[0].results[0].sql // empty'
  )" || return 1
  validate_task_action_constraint "$task_sql" || return 1

  log_sql="$(
    d1_query "SELECT sql FROM sqlite_master WHERE type='table' AND name='task_recovery_logs';" |
      jq -er '.result[0].results[0].sql // empty'
  )" || return 1

  indexes_json="$(
    d1_query "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' AND name IN ('idx_tasks_lease','idx_tasks_retry','idx_recovery_logs_task');" |
      jq -ce '.result[0].results'
  )" || return 1

  python3 - "$task_info_json" "$log_info_json" "$task_sql" "$log_sql" "$indexes_json" <<'PY'
import json
import re
import sys

task_info_json, log_info_json, task_sql, log_sql, indexes_json = sys.argv[1:]
expected_events = {
    "lease_expired",
    "retry_scheduled",
    "retry_exhausted",
    "task_requeued",
    "lease_released",
}

try:
    task_info = {row["name"]: row for row in json.loads(task_info_json)}
    log_info = {row["name"]: row for row in json.loads(log_info_json)}
except (json.JSONDecodeError, KeyError, TypeError):
    raise SystemExit("Preflight failed: could not parse Recovery column metadata.")

def check_column(table, metadata, name, expected_type, notnull, default, pk):
    row = metadata.get(name)
    if row is None:
        raise SystemExit(f"Preflight failed: {table}.{name} is missing.")

    actual_default = row.get("dflt_value")
    actual = (
        str(row.get("type") or "").upper(),
        int(row.get("notnull") or 0),
        None if actual_default is None else str(actual_default).strip().strip("'"),
        int(row.get("pk") or 0),
    )
    expected = (expected_type, notnull, default, pk)
    if actual != expected:
        raise SystemExit(
            f"Preflight failed: {table}.{name} metadata mismatch "
            f"(expected {expected}, got {actual})."
        )

for name, default in (("attempt_count", "0"), ("max_attempts", "3")):
    check_column("tasks", task_info, name, "INTEGER", 1, default, 0)

for name in ("lease_owner", "lease_token", "lease_until", "heartbeat_at", "next_retry_at"):
    check_column("tasks", task_info, name, "TEXT", 0, None, 0)

check_column("task_recovery_logs", log_info, "id", "TEXT", 0, None, 1)
check_column("task_recovery_logs", log_info, "task_id", "TEXT", 1, None, 0)
check_column("task_recovery_logs", log_info, "event", "TEXT", 1, None, 0)
check_column("task_recovery_logs", log_info, "attempt_count", "INTEGER", 1, "0", 0)
check_column("task_recovery_logs", log_info, "lease_owner", "TEXT", 0, None, 0)
check_column("task_recovery_logs", log_info, "created_at", "TEXT", 1, None, 0)

for column, operator, value in (
    ("attempt_count", ">=", "0"),
    ("max_attempts", ">", "0"),
):
    pattern = rf"CHECK\s*\(\s*{column}\s*{re.escape(operator)}\s*{value}\s*\)"
    if len(re.findall(pattern, task_sql, flags=re.IGNORECASE)) != 1:
        raise SystemExit(
            f"Preflight failed: tasks.{column} CHECK constraint is missing or ambiguous."
        )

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

print("Recovery column metadata, CHECK constraints, event constraint, and indexes verified.")
PY
  local status=$?
  [[ "$status" -eq 0 ]] || return "$status"

  echo "Recovery schema, constraints, and indexes verified."
}


validate_task_action_constraint() {
  python3 - "$1" <<'PYTHON'
import re
import sys

sql = sys.argv[1]
checks = re.findall(
    r"CHECK\s*\(\s*action\s+IN\s*\(([^)]*)\)\s*\)",
    sql,
    flags=re.IGNORECASE,
)

legacy_actions = {"submit", "status", "fetch", "list", "process"}
agent_actions = legacy_actions | {"agent_diagnostics", "repo_status", "run_tests"}

if len(checks) != 1:
    raise SystemExit("Preflight failed: tasks action CHECK constraint is missing or ambiguous.")

values = checks[0]
if not re.fullmatch(r"\s*'[a-z_]+'\s*(?:,\s*'[a-z_]+'\s*)*", values):
    raise SystemExit("Preflight failed: tasks action CHECK constraint is malformed.")

actions = re.findall(r"'([a-z_]+)'", values)
actual = set(actions)
if len(actions) != len(actual) or actual not in (legacy_actions, agent_actions):
    raise SystemExit("Preflight failed: tasks action CHECK constraint does not exactly match a supported schema.")

print("Task action constraint verified.")
PYTHON
}



validate_migration_ledger_schema() {
  local ledger_sql="$1"

  python3 - "$ledger_sql" <<'PYTHON'
import re
import sys

sql = re.sub(r"\s+", " ", sys.argv[1].strip()).lower()

expected = re.compile(
    r'^create table (?:if not exists )?d1_migrations\s*\(\s*'
    r'id integer primary key(?: autoincrement)?\s*,\s*'
    r'name text unique\s*,\s*'
    r'applied_at timestamp default current_timestamp not null\s*\)$'
)

if not expected.fullmatch(sql):
    raise SystemExit(
        "Preflight failed: d1_migrations schema is malformed; "
        "expected id primary key, unique name, and applied_at timestamp."
    )

print("Migration ledger structure verified.")
PYTHON
}

validate_legacy_schema() {
  local task_sql task_info task_count task_base
  local diag_sql diag_cols indexes recovery_cols recovery_table
  local ledger_exists ledger_names ledger_sql required

  task_sql="$(d1_query "SELECT sql FROM sqlite_master WHERE type='table' AND name='tasks';" |
    jq -er '.result[0].results[0].sql // empty')" || return 1
  validate_task_action_constraint "$task_sql" || return 1

  task_info="$(d1_query "PRAGMA table_info(tasks);")" || return 1
  task_count="$(printf '%s' "$task_info" | jq -er '.result[0].results | length')" || return 1
  task_base="$(printf '%s' "$task_info" | jq -er '[.result[0].results[].name | select(. != "attempt_count" and . != "max_attempts" and . != "lease_owner" and . != "lease_token" and . != "lease_until" and . != "heartbeat_at" and . != "next_retry_at")] | sort | join(",")')" || return 1
  [[ "$task_base" == "action,created_at,error_text,id,payload_json,result_json,status,updated_at" ]] || {
    echo "Preflight failed: tasks base columns do not match expected schema." >&2
    return 1
  }

  diag_sql="$(d1_query "SELECT sql FROM sqlite_master WHERE type='table' AND name='diagnostic_reports';" |
    jq -er '.result[0].results[0].sql // empty')" || return 1
  [[ -n "$diag_sql" ]] || {
    echo "Preflight failed: diagnostic_reports table is missing." >&2
    return 1
  }

  diag_cols="$(d1_query "PRAGMA table_info(diagnostic_reports);" |
    jq -er '[.result[0].results[].name] | sort | join(",")')" || return 1
  [[ "$diag_cols" == "created_at,expires_at,id,report_json,token_hash" ]] || {
    echo "Preflight failed: diagnostic_reports columns do not match." >&2
    return 1
  }

  indexes_json="$(d1_query "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' AND name IN ('idx_tasks_created','idx_tasks_status_created','idx_diagnostic_reports_expiry');" |
    jq -ce '.result[0].results')" || return 1

  python3 - "$indexes_json" <<'PYTHON'
import json
import re
import sys

expected = {
    "idx_tasks_created": (
        "tasks",
        "create index idx_tasks_created on tasks (created_at desc)",
    ),
    "idx_tasks_status_created": (
        "tasks",
        "create index idx_tasks_status_created on tasks (status, created_at)",
    ),
    "idx_diagnostic_reports_expiry": (
        "diagnostic_reports",
        "create index idx_diagnostic_reports_expiry on diagnostic_reports (expires_at)",
    ),
}

try:
    rows = json.loads(sys.argv[1])
except (json.JSONDecodeError, TypeError):
    raise SystemExit("Preflight failed: could not parse legacy index metadata.")

actual = {row.get("name"): row for row in rows}

for name, (table, definition) in expected.items():
    row = actual.get(name)
    if not row:
        raise SystemExit(f"Preflight failed: required index {name} is missing.")
    if row.get("tbl_name") != table:
        raise SystemExit(f"Preflight failed: index {name} targets the wrong table.")
    sql = re.sub(r"\s+", " ", (row.get("sql") or "").strip()).lower()
    if sql != definition:
        raise SystemExit(f"Preflight failed: index {name} definition does not match legacy migrations.")

print("Legacy index definitions verified.")
PYTHON
  [[ "$?" -eq 0 ]] || return 1

  recovery_cols="$(d1_query "PRAGMA table_info(tasks);" |
    jq -er '[.result[0].results[].name | select(. == "attempt_count" or . == "max_attempts" or . == "lease_owner" or . == "lease_token" or . == "lease_until" or . == "heartbeat_at" or . == "next_retry_at")] | sort | join(",")')" || return 1
  recovery_table="$(d1_query "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table' AND name='task_recovery_logs';" |
    jq -er '.result[0].results[0].n')" || return 1

  ledger_exists="$(d1_query "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table' AND name='d1_migrations';" |
    jq -er '.result[0].results[0].n')" || return 1
  ledger_names=""
  if [[ "$ledger_exists" == "1" ]]; then
    ledger_sql="$(d1_query "SELECT sql FROM sqlite_master WHERE type='table' AND name='d1_migrations';" |
      jq -er '.result[0].results[0].sql // empty')" || return 1
    [[ -n "$ledger_sql" ]] || {
      echo "Preflight failed: migration ledger definition is missing." >&2
      return 1
    }
    validate_migration_ledger_schema "$ledger_sql" || return 1

    ledger_names="$(d1_query "SELECT name FROM d1_migrations;" |
      jq -er '[.result[0].results[].name] | join(",")')" || return 1
    for required in 0001_create_tasks.sql 0002_allow_process_action.sql 0003_create_diagnostic_reports.sql; do
      [[ ",$ledger_names," == *",$required,"* ]] || {
        echo "Preflight failed: existing migration ledger is incomplete." >&2
        return 1
      }
    done
  fi

  if [[ -z "$recovery_cols" && "$recovery_table" == "0" ]]; then
    [[ "$task_count" == "8" ]] || {
      echo "Preflight failed: legacy tasks schema has unexpected columns." >&2
      return 1
    }
    [[ ",$ledger_names," != *,0004_add_task_recovery.sql,* ]] || {
      echo "Preflight failed: ledger says 0004 applied but Recovery schema is missing." >&2
      return 1
    }
    echo "Recovery schema absent; migration 0004 may proceed."
  elif [[ "$recovery_cols" == "attempt_count,heartbeat_at,lease_owner,lease_token,lease_until,max_attempts,next_retry_at" && "$recovery_table" == "1" ]]; then
    [[ "$task_count" == "15" ]] || {
      echo "Preflight failed: complete Recovery schema has unexpected tasks columns." >&2
      return 1
    }
    [[ ",$ledger_names," == *,0004_add_task_recovery.sql,* ]] || {
      echo "Preflight failed: Recovery schema exists but ledger does not record 0004." >&2
      return 1
    }
    validate_recovery_schema || return 1
    echo "Recovery schema and migration ledger are consistent."
  else
    echo "Preflight failed: partial or inconsistent Recovery schema." >&2
    return 1
  fi

  echo "Legacy schema preflight passed."
}
