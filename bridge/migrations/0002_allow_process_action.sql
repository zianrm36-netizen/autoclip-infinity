CREATE TABLE tasks_new (
  id TEXT PRIMARY KEY,
  action TEXT NOT NULL CHECK (
    action IN ('submit', 'status', 'fetch', 'list', 'process')
  ),
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
  result_json TEXT,
  error_text TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO tasks_new (
  id, action, payload_json, status,
  result_json, error_text, created_at, updated_at
)
SELECT
  id, action, payload_json, status,
  result_json, error_text, created_at, updated_at
FROM tasks;

DROP TABLE tasks;
ALTER TABLE tasks_new RENAME TO tasks;

CREATE INDEX IF NOT EXISTS idx_tasks_status_created
ON tasks (status, created_at);

CREATE INDEX IF NOT EXISTS idx_tasks_created
ON tasks (created_at DESC);
