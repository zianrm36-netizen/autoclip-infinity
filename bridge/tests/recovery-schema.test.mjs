import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";

const root = new URL("../", import.meta.url);

async function createDatabase() {
  const db = new DatabaseSync(":memory:");

  for (const file of [
    "0001_create_tasks.sql",
    "0002_allow_process_action.sql",
    "0003_create_diagnostic_reports.sql",
    "0004_add_task_recovery.sql",
    "0005_unique_process_job_id.sql",
  ]) {
    db.exec(await readFile(new URL(`../migrations/${file}`, import.meta.url), "utf8"));
  }

  return db;
}

test("recovery migration preserves existing task schema and adds recovery fields", async (t) => {
  const db = await createDatabase();
  t.after(() => db.close());

  const columns = db.prepare("PRAGMA table_info(tasks)").all();
  const names = new Set(columns.map((column) => column.name));

  for (const name of [
    "attempt_count",
    "max_attempts",
    "lease_owner",
    "lease_token",
    "lease_until",
    "heartbeat_at",
    "next_retry_at",
  ]) {
    assert.ok(names.has(name), `missing column: ${name}`);
  }

  for (const name of [
    "id", "action", "payload_json", "status",
    "result_json", "error_text", "created_at", "updated_at",
  ]) {
    assert.ok(names.has(name), `existing column lost: ${name}`);
  }
});

test("new tasks receive safe retry defaults", async (t) => {
  const db = await createDatabase();
  t.after(() => db.close());

  db.prepare(`
    INSERT INTO tasks (
      id, action, payload_json, created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?)
  `).run("test-task", "submit", "{}", "2026-01-01", "2026-01-01");

  const task = db.prepare(
    "SELECT attempt_count, max_attempts, lease_owner, lease_token FROM tasks WHERE id = ?"
  ).get("test-task");

  assert.equal(task.attempt_count, 0);
  assert.equal(task.max_attempts, 3);
  assert.equal(task.lease_owner, null);
  assert.equal(task.lease_token, null);
});

test("recovery logs accept supported events", async (t) => {
  const db = await createDatabase();
  t.after(() => db.close());

  const events = [
    "lease_expired",
    "retry_scheduled",
    "retry_exhausted",
    "task_requeued",
    "lease_released",
  ];

  for (const [index, event] of events.entries()) {
    db.prepare(`
      INSERT INTO task_recovery_logs (
        id, task_id, event, attempt_count, created_at
      ) VALUES (?, ?, ?, ?, ?)
    `).run(`log-${index}`, "task-1", event, index, "2026-01-01");
  }

  assert.equal(
    db.prepare("SELECT COUNT(*) AS count FROM task_recovery_logs").get().count,
    events.length
  );
});

test("recovery schema rejects invalid retry limits and unknown events", async (t) => {
  const db = await createDatabase();
  t.after(() => db.close());

  assert.throws(() => {
    db.prepare(`
      INSERT INTO tasks (
        id, action, payload_json, max_attempts, created_at, updated_at
      ) VALUES (?, ?, ?, ?, ?, ?)
    `).run("bad-task", "submit", "{}", 0, "now", "now");
  });

  assert.throws(() => {
    db.prepare(`
      INSERT INTO task_recovery_logs (
        id, task_id, event, created_at
      ) VALUES (?, ?, ?, ?)
    `).run("bad-log", "task-1", "unknown_event", "now");
  });
});

test("process job IDs are unique without blocking unrelated tasks", async (t) => {
  const db = await createDatabase();
  t.after(() => db.close());

  const insert = db.prepare(`
    INSERT INTO tasks (id, action, payload_json, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?)
  `);
  const now = "2026-01-01T00:00:00.000Z";

  insert.run("process-1", "process", JSON.stringify({ job_id: "job-shared" }), now, now);
  assert.throws(() => {
    insert.run("process-2", "process", JSON.stringify({ job_id: "job-shared" }), now, now);
  }, /UNIQUE constraint failed/);

  // A matching job_id on a non-process action is outside the partial index.
  insert.run("status-1", "status", JSON.stringify({ job_id: "job-shared" }), now, now);

  // Tasks without an explicit job_id retain their task-ID fallback behavior.
  insert.run("process-no-job-1", "process", "{}", now, now);
  insert.run("process-no-job-2", "process", "{}", now, now);

  assert.equal(
    db.prepare("SELECT COUNT(*) AS count FROM tasks").get().count,
    4
  );
});
