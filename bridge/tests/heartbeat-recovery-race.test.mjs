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

async function setup(t, beforeBatch) {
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
        if (beforeBatch) await beforeBatch();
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
  async function call(path, body, method = "POST") {
    const headers = { Authorization: "Bearer test-secret" };
    if (method !== "GET") headers["Content-Type"] = "application/json";
    const response = await worker.fetch(new Request(`https://test.local${path}`, {
      method, headers,
      ...(method === "GET" ? {} : { body: JSON.stringify(body ?? {}) }),
    }), env);
    return { status: response.status, body: await response.json() };
  }
  return { sqlite, call };
}

test("heartbeat that wins after expiry scan prevents stale recovery and duplicate audit events", async (t) => {
  let renew;
  let heartbeatResult;
  const { sqlite, call } = await setup(t, async () => {
    heartbeatResult = await renew();
  });

  const created = await call("/v1/tasks", {
    action: "process",
    payload: { video: "race-fixture.mp4", job_id: "heartbeat-race-001" },
  });
  assert.equal(created.status, 201);

  const firstClaim = await call("/v1/agent/poll", { agent_id: "lease-owner" });
  const task = firstClaim.body.task;
  assert.ok(task?.lease_token);

  // Make the lease expired so poll() selects it for recovery.
  sqlite.prepare("UPDATE tasks SET lease_until = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), task.id);

  // Simulate the legitimate heartbeat committing after the recovery candidate
  // SELECT but before the recovery D1 batch executes.
  renew = () => call(`/v1/agent/tasks/${task.id}/heartbeat`, {
    lease_token: task.lease_token,
  });

  const poll = await call("/v1/agent/poll", { agent_id: "recovery-contender" });
  assert.equal(poll.status, 200);
  assert.equal(poll.body.task, null);
  assert.equal(heartbeatResult.status, 200);

  const row = sqlite.prepare(
    "SELECT status, lease_owner, lease_token, lease_until, attempt_count FROM tasks WHERE id = ?"
  ).get(task.id);
  assert.equal(row.status, "running");
  assert.equal(row.lease_owner, "lease-owner");
  assert.equal(row.lease_token, task.lease_token);
  assert.equal(row.attempt_count, 1);
  assert.ok(Date.parse(row.lease_until) > Date.now());

  const logs = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ?"
  ).get(task.id);
  assert.equal(logs.total, 0);
});
