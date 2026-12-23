-- A process job_id names a persistent Drive OUTPUT directory. Keep it unique
-- across all process tasks, including failed tasks, to prevent output collisions.
-- Tasks without an explicit job_id continue to use their own task ID in Cloud Runner.
CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_process_job_id_unique
ON tasks (json_extract(payload_json, '$.job_id'))
WHERE action = 'process'
  AND json_valid(payload_json)
  AND json_type(payload_json, '$.job_id') = 'text';
