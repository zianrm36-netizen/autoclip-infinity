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
  async function call(path, body, method = "POST") {
    const response = await worker.fetch(new Request(`https://test.local${path}`, {
      method,
      headers: {
        Authorization: "Bearer test-secret",
        "Content-Type": "application/json",
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    }), env);
    return { status: response.status, body: await response.json() };
  }
  return { sqlite, call };
}

test("stress: 64 simultaneous agents claim 64 queued tasks exactly once", async (t) => {
  const { sqlite, call } = await setup(t);
  const taskIds = [];

  for (let index = 0; index < 64; index += 1) {
    const created = await call("/v1/tasks", {
      action: "process",
      payload: { video: `parallel-${index}.mp4`, job_id: `parallel-job-${index}` },
    });
    assert.equal(created.status, 201);
    taskIds.push(created.body.task.id);
  }

  const polls = await Promise.all(
    Array.from({ length: 64 }, (_, index) =>
      call("/v1/agent/poll", {
        agent_id: `stress-agent-${index}`,
        actions: ["process"],
      })
    )
  );

  for (const poll of polls) assert.equal(poll.status, 200);
  const claimed = polls.map((poll) => poll.body.task).filter(Boolean);
  assert.equal(claimed.length, 64);

  const claimedIds = claimed.map((task) => task.id);
  const leaseTokens = claimed.map((task) => task.lease_token);
  const owners = claimed.map((task) => task.lease_owner);

  assert.equal(new Set(claimedIds).size, 64, "each task must be claimed once");
  assert.equal(new Set(leaseTokens).size, 64, "each lease token must be unique");
  assert.equal(new Set(owners).size, 64, "each claim must have a distinct owner");
  assert.deepEqual([...claimedIds].sort(), [...taskIds].sort());

  const rows = sqlite.prepare(
    "SELECT id, status, lease_owner, lease_token, attempt_count FROM tasks ORDER BY id"
  ).all();
  assert.equal(rows.length, 64);
  for (const row of rows) {
    assert.equal(row.status, "running");
    assert.ok(row.lease_owner.startsWith("stress-agent-"));
    assert.ok(row.lease_token);
    assert.equal(row.attempt_count, 1);
  }

  const extraPoll = await call("/v1/agent/poll", {
    agent_id: "overflow-agent",
    actions: ["process"],
  });
  assert.equal(extraPoll.status, 200);
  assert.equal(extraPoll.body.task, null);
});

test("stress: simultaneous transient failures requeue independently without duplicate recovery events", async (t) => {
  const { sqlite, call } = await setup(t);
  const claims = [];

  for (let index = 0; index < 32; index += 1) {
    const created = await call("/v1/tasks", {
      action: "process",
      payload: { video: `transient-${index}.mp4`, job_id: `transient-job-${index}` },
    });
    assert.equal(created.status, 201);
    const claim = await call("/v1/agent/poll", {
      agent_id: `failure-agent-${index}`,
      actions: ["process"],
    });
    assert.equal(claim.status, 200);
    assert.ok(claim.body.task);
    claims.push(claim.body.task);
  }

  const failures = await Promise.all(claims.map((task) =>
    call(`/v1/agent/tasks/${task.id}/result`, {
      status: "failed",
      retryable: true,
      error: "simulated transient provider failure",
      lease_token: task.lease_token,
    })
  ));

  for (const failure of failures) {
    assert.equal(failure.status, 200);
    assert.equal(failure.body.task.status, "queued");
    assert.equal(failure.body.retry_scheduled, true);
  }

  const rows = sqlite.prepare(
    "SELECT id, status, lease_owner, lease_token, lease_until, attempt_count, next_retry_at FROM tasks"
  ).all();
  assert.equal(rows.length, 32);
  for (const row of rows) {
    assert.equal(row.status, "queued");
    assert.equal(row.lease_owner, null);
    assert.equal(row.lease_token, null);
    assert.equal(row.lease_until, null);
    assert.equal(row.attempt_count, 1);
    assert.ok(Date.parse(row.next_retry_at) > Date.now());
  }

  const events = sqlite.prepare(
    "SELECT event, COUNT(*) AS total FROM task_recovery_logs GROUP BY event"
  ).all().map((row) => ({ event: row.event, total: row.total }));
  assert.deepEqual(events, [{ event: "retry_scheduled", total: 32 }]);

  const duplicateReports = await Promise.all(claims.map((task) =>
    call(`/v1/agent/tasks/${task.id}/result`, {
      status: "failed",
      retryable: true,
      error: "duplicate stale report",
      lease_token: task.lease_token,
    })
  ));
  for (const response of duplicateReports) {
    assert.equal(response.status, 409);
    assert.equal(response.body.error, "lease_invalid_or_expired");
  }

  const finalEventCount = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs"
  ).get().total;
  assert.equal(finalEventCount, 32, "stale reports must not duplicate recovery events");
});
