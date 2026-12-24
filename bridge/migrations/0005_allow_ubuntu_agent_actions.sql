-- Extend the task action allowlist for the optional Ubuntu development agent.
-- Rebuild preserves existing tasks and lease/retry state.
CREATE TABLE tasks_new (
  id TEXT PRIMARY KEY,
  action TEXT NOT NULL CHECK (
    action IN (
      'submit', 'status', 'fetch', 'list', 'process',
      'agent_diagnostics', 'repo_status', 'run_tests'
    )
  ),
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
  result_json TEXT,
  error_text TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
  max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
  lease_owner TEXT,
  lease_token TEXT,
  lease_until TEXT,
  heartbeat_at TEXT,
  next_retry_at TEXT
);

INSERT INTO tasks_new (
  id, action, payload_json, status, result_json, error_text,
  created_at, updated_at, attempt_count, max_attempts,
  lease_owner, lease_token, lease_until, heartbeat_at, next_retry_at
)
SELECT
  id, action, payload_json, status, result_json, error_text,
  created_at, updated_at, attempt_count, max_attempts,
  lease_owner, lease_token, lease_until, heartbeat_at, next_retry_at
FROM tasks;

DROP TABLE tasks;
ALTER TABLE tasks_new RENAME TO tasks;

CREATE INDEX IF NOT EXISTS idx_tasks_status_created
ON tasks (status, created_at);

CREATE INDEX IF NOT EXISTS idx_tasks_created
ON tasks (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_tasks_lease
ON tasks (status, lease_until);

CREATE INDEX IF NOT EXISTS idx_tasks_retry
ON tasks (status, next_retry_at);
