import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";

const root = new URL("../", import.meta.url);
const source = await readFile(new URL("src/worker.js", root), "utf8");
const worker = (await import(
  "data:text/javascript;base64," + Buffer.from(source).toString("base64")
)).default;

class FaultStatement {
  constructor(db, sql, values = []) {
    this.db = db;
    this.sql = sql;
    this.values = values;
  }

  bind(...values) {
    return new FaultStatement(this.db, this.sql, values);
  }

  first() {
    return this.db.sqlite.prepare(this.sql).get(...this.values) ?? null;
  }

  all() {
    if (this.db.failNextRecoveryRead &&
        this.sql.includes("SELECT id, attempt_count, max_attempts, lease_owner, lease_token")) {
      this.db.failNextRecoveryRead = false;
      throw new Error("injected database read outage");
    }
    return { results: this.db.sqlite.prepare(this.sql).all(...this.values) };
  }

  run() {
    return this.db.sqlite.prepare(this.sql).run(...this.values);
  }
}

class FaultDatabase {
  constructor(sqlite) {
    this.sqlite = sqlite;
    this.failNextBatchAfter = null;
    this.failNextRecoveryRead = false;
  }

  prepare(sql) {
    return new FaultStatement(this, sql);
  }

  async batch(statements) {
    this.sqlite.exec("BEGIN IMMEDIATE");
    try {
      const results = [];
      for (let index = 0; index < statements.length; index += 1) {
        if (this.failNextBatchAfter === index) {
          this.failNextBatchAfter = null;
          throw new Error("injected database batch failure");
        }
        results.push(statements[index].run());
      }
      this.sqlite.exec("COMMIT");
      return results;
    } catch (error) {
      this.sqlite.exec("ROLLBACK");
      throw error;
    }
  }
}

async function setup(t) {
  const sqlite = new DatabaseSync(":memory:");
  t.after(() => sqlite.close());
  const db = new FaultDatabase(sqlite);

  for (const file of [
    "0001_create_tasks.sql",
    "0002_allow_process_action.sql",
    "0003_create_diagnostic_reports.sql",
    "0004_add_task_recovery.sql",
    "0005_unique_process_job_id.sql",
  ]) {
    sqlite.exec(await readFile(new URL(`../migrations/${file}`, import.meta.url), "utf8"));
  }

  const env = { DB: db, BRIDGE_SHARED_SECRET: "test-secret" };

  async function call(path, body, method = "POST") {
    const response = await worker.fetch(new Request(`https://test.local${path}`, {
      method,
      headers: {
        Authorization: "Bearer test-secret",
        ...(method === "GET" ? {} : { "Content-Type": "application/json" }),
      },
      ...(method === "GET" ? {} : { body: JSON.stringify(body ?? {}) }),
    }), env);
    return { status: response.status, body: await response.json() };
  }

  return { sqlite, db, call };
}

async function createAndClaim(call, agentId) {
  const created = await call("/v1/tasks", {
    action: "list",
    payload: { source: "fault-injection-fixture" },
  });
  assert.equal(created.status, 201);

  const claimed = await call("/v1/agent/poll", { agent_id: agentId });
  assert.equal(claimed.status, 200);
  assert.ok(claimed.body.task?.lease_token);
  return { task: claimed.body.task };
}

function expireLease(sqlite, taskId) {
  sqlite.prepare("UPDATE tasks SET lease_until = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), taskId);
}

test("chaos: partial recovery batch failure rolls back logs and task mutation", async (t) => {
  const { sqlite, db, call } = await setup(t);
  const { task } = await createAndClaim(call, "disconnecting-agent");
  expireLease(sqlite, task.id);

  // Fail after the first recovery-log statement has executed, inside the transaction.
  db.failNextBatchAfter = 1;
  await assert.rejects(
    call("/v1/agent/poll", { agent_id: "recovery-agent" }),
    /injected database batch failure/,
  );

  let row = sqlite.prepare(
    "SELECT status, lease_token FROM tasks WHERE id = ?"
  ).get(task.id);
  assert.equal(row.status, "running");
  assert.equal(row.lease_token, task.lease_token);
  assert.equal(sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ?"
  ).get(task.id).total, 0);

  // A clean retry must recover once, with both audit events committed atomically.
  const recovered = await call("/v1/agent/poll", { agent_id: "recovery-agent" });
  assert.equal(recovered.status, 200);
  assert.equal(recovered.body.task, null);
  row = sqlite.prepare(
    "SELECT status, lease_token, next_retry_at FROM tasks WHERE id = ?"
  ).get(task.id);
  assert.equal(row.status, "queued");
  assert.equal(row.lease_token, null);
  assert.ok(Date.parse(row.next_retry_at) > Date.now());
  assert.equal(sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ?"
  ).get(task.id).total, 2);
});

test("chaos: database read outage and repeated agent disconnect recover without stale completion", async (t) => {
  const { sqlite, db, call } = await setup(t);
  const { task: firstAttempt } = await createAndClaim(call, "agent-one");
  expireLease(sqlite, firstAttempt.id);

  db.failNextRecoveryRead = true;
  await assert.rejects(
    call("/v1/agent/poll", { agent_id: "recovery-one" }),
    /injected database read outage/,
  );
  let row = sqlite.prepare(
    "SELECT status, lease_token FROM tasks WHERE id = ?"
  ).get(firstAttempt.id);
  assert.equal(row.status, "running");
  assert.equal(row.lease_token, firstAttempt.lease_token);

  await call("/v1/agent/poll", { agent_id: "recovery-one" });
  sqlite.prepare("UPDATE tasks SET next_retry_at = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), firstAttempt.id);

  const secondClaim = await call("/v1/agent/poll", { agent_id: "agent-two" });
  const secondAttempt = secondClaim.body.task;
  assert.equal(secondAttempt.id, firstAttempt.id);
  assert.equal(secondAttempt.attempt_count, 2);
  assert.notEqual(secondAttempt.lease_token, firstAttempt.lease_token);

  expireLease(sqlite, secondAttempt.id);
  await call("/v1/agent/poll", { agent_id: "recovery-two" });

  const staleFirst = await call(`/v1/agent/tasks/${firstAttempt.id}/result`, {
    status: "succeeded",
    result: { stale: "first attempt" },
    lease_token: firstAttempt.lease_token,
  });
  const staleSecond = await call(`/v1/agent/tasks/${secondAttempt.id}/result`, {
    status: "succeeded",
    result: { stale: "second attempt" },
    lease_token: secondAttempt.lease_token,
  });
  assert.equal(staleFirst.status, 409);
  assert.equal(staleSecond.status, 409);

  row = sqlite.prepare(
    "SELECT status, attempt_count, lease_token FROM tasks WHERE id = ?"
  ).get(firstAttempt.id);
  assert.equal(row.status, "queued");
  assert.equal(row.attempt_count, 2);
  assert.equal(row.lease_token, null);

  const events = sqlite.prepare(
    "SELECT event, COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ? GROUP BY event"
  ).all(firstAttempt.id);
  const counts = Object.fromEntries(events.map((item) => [item.event, item.total]));
  assert.equal(counts.lease_expired, 2);
  assert.equal(counts.retry_scheduled, 2);
});
