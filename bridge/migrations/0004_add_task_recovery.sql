ALTER TABLE tasks ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0);
ALTER TABLE tasks ADD COLUMN max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0);
ALTER TABLE tasks ADD COLUMN lease_owner TEXT;
ALTER TABLE tasks ADD COLUMN lease_token TEXT;
ALTER TABLE tasks ADD COLUMN lease_until TEXT;
ALTER TABLE tasks ADD COLUMN heartbeat_at TEXT;
ALTER TABLE tasks ADD COLUMN next_retry_at TEXT;

CREATE INDEX IF NOT EXISTS idx_tasks_lease
ON tasks (status, lease_until);

CREATE INDEX IF NOT EXISTS idx_tasks_retry
ON tasks (status, next_retry_at);

CREATE TABLE IF NOT EXISTS task_recovery_logs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    event TEXT NOT NULL CHECK (
        event IN (
            'lease_expired',
            'retry_scheduled',
            'retry_exhausted',
            'task_requeued',
            'lease_released'
        )
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    lease_owner TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_recovery_logs_task
ON task_recovery_logs (task_id, created_at DESC);
