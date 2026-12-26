import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";

const root = new URL("../", import.meta.url);
const source = await readFile(new URL("src/worker.js", root), "utf8");
const worker = (await import(
  "data:text/javascript;base64," + Buffer.from(source).toString("base64")
)).default;

class Statement {
  constructor(db, sql, values = []) {
    this.db = db;
    this.sql = sql;
    this.values = values;
  }
  bind(...values) { return new Statement(this.db, this.sql, values); }
  first() { return this.db.prepare(this.sql).get(...this.values) ?? null; }
  all() { return { results: this.db.prepare(this.sql).all(...this.values) }; }
  run() { return this.db.prepare(this.sql).run(...this.values); }
}

async function setup(t) {
  const sqlite = new DatabaseSync(":memory:");
  t.after(() => sqlite.close());

  for (const file of [
    "0001_create_tasks.sql",
    "0002_allow_process_action.sql",
    "0003_create_diagnostic_reports.sql",
    "0004_add_task_recovery.sql",
    "0005_unique_process_job_id.sql",
  ]) {
    sqlite.exec(await readFile(new URL(`../migrations/${file}`, import.meta.url), "utf8"));
  }

  const env = {
    DB: {
      prepare: (sql) => new Statement(sqlite, sql),
      async batch(statements) {
        sqlite.exec("BEGIN IMMEDIATE");
        try {
          const results = statements.map((statement) => statement.run());
          sqlite.exec("COMMIT");
          return results;
        } catch (error) {
          sqlite.exec("ROLLBACK");
          throw error;
        }
      },
    },
    BRIDGE_SHARED_SECRET: "test-secret",
  };

  async function call(path, body) {
    const response = await worker.fetch(new Request(`https://test.local${path}`, {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body ?? {}),
    }), env);
    return { status: response.status, body: await response.json() };
  }

  return { sqlite, call };
}

async function claimAll(call, expectedIds, attempt, label) {
  const responses = await Promise.all(expectedIds.map((_, index) =>
    call("/v1/agent/poll", {
      agent_id: `${label}-agent-${index}`,
      actions: ["process"],
    })
  ));

  for (const response of responses) assert.equal(response.status, 200);
  const tasks = responses.map((response) => response.body.task).filter(Boolean);
  assert.equal(tasks.length, expectedIds.length, "all due tasks must be reclaimed");
  assert.equal(new Set(tasks.map((task) => task.id)).size, expectedIds.length);
  assert.equal(new Set(tasks.map((task) => task.lease_token)).size, expectedIds.length);
  assert.deepEqual(tasks.map((task) => task.id).sort(), [...expectedIds].sort());
  for (const task of tasks) assert.equal(task.attempt_count, attempt);
  return tasks;
}

async function recoverExpiredBatch(call, expectedCount, label) {
  // Recovery is deliberately bounded. Repeated polls drain the expired set
  // without making retryable tasks immediately claimable.
  for (let index = 0; index < Math.ceil(expectedCount / 25) + 1; index += 1) {
    const response = await call("/v1/agent/poll", {
      agent_id: `${label}-recovery-${index}`,
      actions: ["process"],
    });
    assert.equal(response.status, 200);
    assert.equal(response.body.task, null);
  }
}

test("stress: 96 tasks survive two full lease-expiry recovery rounds and complete exactly once", async (t) => {
  const { sqlite, call } = await setup(t);
  const total = 96;
  const taskIds = [];

  for (let index = 0; index < total; index += 1) {
    const created = await call("/v1/tasks", {
      action: "process",
      payload: { video: `recovery-load-${index}.mp4`, job_id: `recovery-load-job-${index}` },
    });
    assert.equal(created.status, 201);
    taskIds.push(created.body.task.id);
  }

  // Attempt 1: all tasks are claimed concurrently.
  const firstClaims = await claimAll(call, taskIds, 1, "round-one");
  sqlite.prepare("UPDATE tasks SET lease_until = ?").run(
    new Date(Date.now() - 60_000).toISOString()
  );

  await recoverExpiredBatch(call, total, "round-one");
  let rows = sqlite.prepare(
    "SELECT id, status, attempt_count, lease_owner, lease_token FROM tasks ORDER BY id"
  ).all();
  assert.equal(rows.length, total);
  for (const row of rows) {
    assert.equal(row.status, "queued");
    assert.equal(row.attempt_count, 1);
    assert.equal(row.lease_owner, null);
    assert.equal(row.lease_token, null);
  }

  // Make the scheduled retry due, then reclaim all tasks for attempt 2.
  sqlite.prepare("UPDATE tasks SET next_retry_at = ?").run(
    new Date(Date.now() - 1_000).toISOString()
  );
  const secondClaims = await claimAll(call, taskIds, 2, "round-two");
  assert.equal(new Set(secondClaims.map((task) => task.lease_token)).size, total);

  // A second expiry cycle exercises repeated recovery and retry accounting.
  sqlite.prepare("UPDATE tasks SET lease_until = ?").run(
    new Date(Date.now() - 60_000).toISOString()
  );
  await recoverExpiredBatch(call, total, "round-two");

  rows = sqlite.prepare(
    "SELECT id, status, attempt_count, lease_owner, lease_token FROM tasks ORDER BY id"
  ).all();
  for (const row of rows) {
    assert.equal(row.status, "queued");
    assert.equal(row.attempt_count, 2);
    assert.equal(row.lease_owner, null);
    assert.equal(row.lease_token, null);
  }

  const recoveryCounts = sqlite.prepare(
    "SELECT event, COUNT(*) AS total FROM task_recovery_logs GROUP BY event ORDER BY event"
  ).all().map((row) => ({ event: row.event, total: row.total }));
  assert.deepEqual(recoveryCounts, [
    { event: "lease_expired", total: total * 2 },
    { event: "retry_scheduled", total: total * 2 },
  ]);

  // Attempt 3 is the final allowed attempt. Every task must finish once.
  sqlite.prepare("UPDATE tasks SET next_retry_at = ?").run(
    new Date(Date.now() - 1_000).toISOString()
  );
  const thirdClaims = await claimAll(call, taskIds, 3, "round-three");
  const completions = await Promise.all(thirdClaims.map((task) =>
    call(`/v1/agent/tasks/${task.id}/result`, {
      status: "succeeded",
      result: { simulated: true, attempt: 3 },
      lease_token: task.lease_token,
    })
  ));
  for (const response of completions) {
    assert.equal(response.status, 200);
    assert.equal(response.body.task.status, "succeeded");
  }

  const finalRows = sqlite.prepare(
    "SELECT id, status, attempt_count, lease_token FROM tasks ORDER BY id"
  ).all();
  assert.equal(finalRows.length, total);
  for (const row of finalRows) {
    assert.equal(row.status, "succeeded");
    assert.equal(row.attempt_count, 3);
    assert.equal(row.lease_token, null);
  }

  const finalLogs = sqlite.prepare(
    "SELECT event, COUNT(*) AS total FROM task_recovery_logs GROUP BY event ORDER BY event"
  ).all().map((row) => ({ event: row.event, total: row.total }));
  assert.deepEqual(finalLogs, [
    { event: "lease_expired", total: total * 2 },
    { event: "retry_scheduled", total: total * 2 },
  ]);

  // Old leases from attempts 1 and 2 must remain fenced off after completion.
  const staleReports = await Promise.all([...firstClaims, ...secondClaims].map((task) =>
    call(`/v1/agent/tasks/${task.id}/result`, {
      status: "succeeded",
      result: { stale: true },
      lease_token: task.lease_token,
    })
  ));
  for (const response of staleReports) {
    assert.equal(response.status, 409);
    assert.equal(response.body.error, "lease_invalid_or_expired");
  }

  assert.equal(
    sqlite.prepare("SELECT COUNT(*) AS total FROM tasks WHERE status = 'succeeded'").get().total,
    total,
  );
});
