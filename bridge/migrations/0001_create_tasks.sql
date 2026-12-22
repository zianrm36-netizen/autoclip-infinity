CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  action TEXT NOT NULL CHECK (action IN ('submit', 'status', 'fetch', 'list')),
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
  result_json TEXT,
  error_text TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_status_created
ON tasks (status, created_at);

CREATE INDEX IF NOT EXISTS idx_tasks_created
ON tasks (created_at DESC);
