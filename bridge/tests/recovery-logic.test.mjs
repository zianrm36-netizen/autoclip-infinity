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

async function setup(t, options = {}) {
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
        if (options.beforeBatch) await options.beforeBatch();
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

    const response = await worker.fetch(new Request(
      `https://test.local${path}`,
      {
        method,
        headers,
        ...(method === "GET" ? {} : { body: JSON.stringify(body ?? {}) }),
      }
    ), env);
    return { status: response.status, body: await response.json() };
  }

  return { sqlite, call };
}

test("process job IDs remain unique after task completion", async (t) => {
  const { sqlite, call } = await setup(t);
  const first = await call("/v1/tasks", {
    action: "process",
    payload: { video: "source.mp4", job_id: "stable-job-001" },
  });
  assert.equal(first.status, 201);

  sqlite.prepare(
    "UPDATE tasks SET status = 'succeeded' WHERE id = ?"
  ).run(first.body.task.id);

  const duplicate = await call("/v1/tasks", {
    action: "process",
    payload: { video: "another-source.mp4", job_id: "stable-job-001" },
  });
  assert.equal(duplicate.status, 409);
  assert.equal(duplicate.body.error, "duplicate_process_job_id");
  assert.equal(
    sqlite.prepare("SELECT COUNT(*) AS total FROM tasks WHERE action = 'process'").get().total,
    1,
  );
});

test("process tasks without an explicit job ID remain independently enqueueable", async (t) => {
  const { sqlite, call } = await setup(t);
  const payload = { video: "source.mp4" };
  const first = await call("/v1/tasks", { action: "process", payload });
  const second = await call("/v1/tasks", { action: "process", payload });
  assert.equal(first.status, 201);
  assert.equal(second.status, 201);
  assert.notEqual(first.body.task.id, second.body.task.id);
  assert.equal(
    sqlite.prepare("SELECT COUNT(*) AS total FROM tasks WHERE action = 'process'").get().total,
    2,
  );
});

test("legacy running task without a lease is recovered instead of stuck forever", async (t) => {
  const { sqlite, call } = await setup(t);
  const created = await call("/v1/tasks", { action: "list", payload: {} });
  assert.equal(created.status, 201);
  const id = created.body.task.id;

  sqlite.prepare(`
    UPDATE tasks SET status = 'running', attempt_count = 0,
      lease_owner = NULL, lease_token = NULL, lease_until = NULL,
      heartbeat_at = NULL WHERE id = ?
  `).run(id);

  const poll = await call("/v1/agent/poll", { agent_id: "recovery-agent" });
  assert.equal(poll.status, 200);
  assert.equal(poll.body.task, null);

  const row = sqlite.prepare(
    "SELECT status, lease_token, lease_until, next_retry_at FROM tasks WHERE id = ?"
  ).get(id);
  assert.equal(row.status, "queued");
  assert.equal(row.lease_token, null);
  assert.equal(row.lease_until, null);
  assert.ok(Date.parse(row.next_retry_at) > Date.now());

  const events = sqlite.prepare(
    "SELECT event FROM task_recovery_logs WHERE task_id = ?"
  ).all(id).map((item) => item.event);
  assert.ok(events.includes("lease_expired"));
  assert.ok(events.includes("retry_scheduled"));
});

test("claim requires a valid agent identity and returns a fencing token", async (t) => {
  const { call } = await setup(t);

  const created = await call("/v1/tasks", {
    action: "list",
    payload: {},
  });
  assert.equal(created.status, 201);

  const claimed = await call("/v1/agent/poll", {
    agent_id: "agent-A",
  });

  assert.equal(claimed.status, 200);
  assert.equal(claimed.body.task.lease_owner, "agent-A");
  assert.match(claimed.body.task.lease_token, /^[0-9a-f-]{36}$/i);
  assert.equal(claimed.body.task.attempt_count, 1);
  assert.ok(Date.parse(claimed.body.task.lease_until) > Date.now());
});

test("heartbeat rejects an invalid fencing token", async (t) => {
  const { call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });
  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const id = claimed.body.task?.id;

  assert.ok(id, "task must be claimed first");

  const heartbeat = await call(
    `/v1/agent/tasks/${id}/heartbeat`,
    { lease_token: "invalid-token" }
  );

  assert.equal(heartbeat.status, 409);
});

test("result rejects a missing fencing token", async (t) => {
  const { call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });
  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const id = claimed.body.task?.id;

  assert.ok(id, "task must be claimed first");

  const result = await call(
    `/v1/agent/tasks/${id}/result`,
    { status: "succeeded", result: { test: true } }
  );

  assert.equal(result.status, 409);
});


test("ordinary task GET does not expose lease metadata", async (t) => {
  const { call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });
  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const id = claimed.body.task?.id;
  assert.ok(id);

  const response = await call(`/v1/tasks/${id}`, undefined, "GET");

  assert.equal(response.status, 200);
  assert.equal("lease_token" in response.body.task, false);
  assert.equal("lease_owner" in response.body.task, false);
  assert.equal("lease_until" in response.body.task, false);
  assert.equal("heartbeat_at" in response.body.task, false);
});

test("heartbeat accepts the current fencing token", async (t) => {
  const { call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });
  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const task = claimed.body.task;
  assert.ok(task?.lease_token);

  const heartbeat = await call(
    `/v1/agent/tasks/${task.id}/heartbeat`,
    { lease_token: task.lease_token }
  );

  assert.equal(heartbeat.status, 200);
  assert.ok(Date.parse(heartbeat.body.task.lease_until) > Date.now());
});


test("stale fencing token cannot complete a task", async (t) => {
  const { sqlite, call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });
  const first = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const task = first.body.task;
  assert.ok(task?.lease_token);

  const expired = new Date(Date.now() - 1000).toISOString();
  sqlite.prepare(
    "UPDATE tasks SET lease_until = ? WHERE id = ?"
  ).run(expired, task.id);

  const result = await call(`/v1/agent/tasks/${task.id}/result`, {
    status: "succeeded",
    result: { test: true },
    lease_token: task.lease_token,
  });

  assert.equal(result.status, 409);

  const row = sqlite.prepare(
    "SELECT status FROM tasks WHERE id = ?"
  ).get(task.id);
  assert.equal(row.status, "running");
});

test("expired lease cannot be renewed by its former owner", async (t) => {
  const { sqlite, call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });
  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const task = claimed.body.task;
  assert.ok(task?.lease_token);

  const expired = new Date(Date.now() - 1000).toISOString();
  sqlite.prepare(
    "UPDATE tasks SET lease_until = ? WHERE id = ?"
  ).run(expired, task.id);

  const heartbeat = await call(`/v1/agent/tasks/${task.id}/heartbeat`, {
    lease_token: task.lease_token,
  });

  assert.equal(heartbeat.status, 409);
});

test("expired lease is requeued with backoff and recovery logs", async (t) => {
  const { sqlite, call } = await setup(t);
  await call("/v1/tasks", { action: "list", payload: {} });

  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const task = claimed.body.task;
  assert.ok(task?.lease_token);

  sqlite.prepare(`
    UPDATE tasks SET lease_until = ?
    WHERE id = ?
  `).run(new Date(Date.now() - 1000).toISOString(), task.id);

  const poll = await call("/v1/agent/poll", { agent_id: "agent-B" });
  assert.equal(poll.status, 200);
  assert.equal(poll.body.task, null);

  const row = sqlite.prepare(
    "SELECT * FROM tasks WHERE id = ?"
  ).get(task.id);

  assert.equal(row.status, "queued");
  assert.equal(row.lease_token, null);
  assert.ok(Date.parse(row.next_retry_at) > Date.now());

  const events = sqlite.prepare(`
    SELECT event FROM task_recovery_logs
    WHERE task_id = ? ORDER BY created_at
  `).all(task.id).map((item) => item.event);

  assert.ok(events.includes("lease_expired"));
  assert.ok(events.includes("retry_scheduled"));

  const stale = await call(`/v1/agent/tasks/${task.id}/result`, {
    status: "succeeded",
    lease_token: task.lease_token,
    result: { test: true },
  });
  assert.equal(stale.status, 409);
});

test("expired lease at max attempts becomes failed", async (t) => {
  const { sqlite, call } = await setup(t);
  await call("/v1/tasks", { action: "list", payload: {} });

  const claimed = await call("/v1/agent/poll", { agent_id: "agent-A" });
  const task = claimed.body.task;
  assert.ok(task?.id);

  sqlite.prepare(`
    UPDATE tasks
    SET max_attempts = attempt_count, lease_until = ?
    WHERE id = ?
  `).run(new Date(Date.now() - 1000).toISOString(), task.id);

  const poll = await call("/v1/agent/poll", { agent_id: "agent-B" });
  assert.equal(poll.status, 200);
  assert.equal(poll.body.task, null);

  const row = sqlite.prepare(
    "SELECT status, lease_token FROM tasks WHERE id = ?"
  ).get(task.id);

  assert.equal(row.status, "failed");
  assert.equal(row.lease_token, null);

  const exhausted = sqlite.prepare(`
    SELECT COUNT(*) AS total FROM task_recovery_logs
    WHERE task_id = ? AND event = 'retry_exhausted'
  `).get(task.id);

  assert.equal(exhausted.total, 1);
});


test("retry lifecycle respects backoff and increments attempts exactly once", async (t) => {
  const { sqlite, call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });

  const firstClaim = await call("/v1/agent/poll", {
    agent_id: "agent-first",
  });

  const task = firstClaim.body.task;
  assert.ok(task?.id);
  assert.equal(task.attempt_count, 1);

  sqlite.prepare(`
    UPDATE tasks
    SET lease_until = ?
    WHERE id = ?
  `).run(new Date(Date.now() - 1000).toISOString(), task.id);

  const recoveryPoll = await call("/v1/agent/poll", {
    agent_id: "agent-recovery",
  });

  assert.equal(recoveryPoll.status, 200);
  assert.equal(recoveryPoll.body.task, null);

  let row = sqlite.prepare(
    "SELECT * FROM tasks WHERE id = ?"
  ).get(task.id);

  assert.equal(row.status, "queued");
  assert.equal(row.attempt_count, 1);
  assert.ok(Date.parse(row.next_retry_at) > Date.now());

  const earlyPoll = await call("/v1/agent/poll", {
    agent_id: "agent-early",
  });

  assert.equal(earlyPoll.status, 200);
  assert.equal(earlyPoll.body.task, null);

  sqlite.prepare(`
    UPDATE tasks
    SET next_retry_at = ?
    WHERE id = ?
  `).run(new Date(Date.now() - 1000).toISOString(), task.id);

  const retryPoll = await call("/v1/agent/poll", {
    agent_id: "agent-retry",
  });

  assert.equal(retryPoll.status, 200);
  assert.equal(retryPoll.body.task.id, task.id);
  assert.equal(retryPoll.body.task.attempt_count, 2);
  assert.equal(retryPoll.body.task.lease_owner, "agent-retry");

  row = sqlite.prepare(
    "SELECT * FROM tasks WHERE id = ?"
  ).get(task.id);

  assert.equal(row.status, "running");
  assert.equal(row.attempt_count, 2);
  assert.equal(row.next_retry_at, null);

  const logs = sqlite.prepare(`
    SELECT event, COUNT(*) AS total
    FROM task_recovery_logs
    WHERE task_id = ?
    GROUP BY event
  `).all(task.id);

  const counts = Object.fromEntries(
    logs.map((item) => [item.event, item.total])
  );

  assert.equal(counts.lease_expired, 1);
  assert.equal(counts.retry_scheduled, 1);
});


test("concurrent recovery attempts only record and apply one lease expiry", async (t) => {
  let arrivals = 0;
  let releaseBarrier;
  const barrier = new Promise((resolve) => { releaseBarrier = resolve; });
  const { sqlite, call } = await setup(t, {
    beforeBatch: async () => {
      arrivals += 1;
      if (arrivals === 2) releaseBarrier();
      await barrier;
    },
  });

  await call("/v1/tasks", { action: "list", payload: {} });
  const claimed = await call("/v1/agent/poll", { agent_id: "recovery-race-owner" });
  const task = claimed.body.task;
  assert.ok(task?.lease_token);

  sqlite.prepare("UPDATE tasks SET lease_until = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), task.id);

  const responses = await Promise.all([
    call("/v1/agent/poll", { agent_id: "recovery-race-A" }),
    call("/v1/agent/poll", { agent_id: "recovery-race-B" }),
  ]);

  assert.deepEqual(responses.map((response) => response.status), [200, 200]);
  assert.deepEqual(responses.map((response) => response.body.task), [null, null]);

  const row = sqlite.prepare(
    "SELECT status, attempt_count, lease_token, next_retry_at FROM tasks WHERE id = ?"
  ).get(task.id);
  assert.equal(row.status, "queued");
  assert.equal(row.attempt_count, 1);
  assert.equal(row.lease_token, null);
  assert.ok(Date.parse(row.next_retry_at) > Date.now());

  const events = sqlite.prepare(
    "SELECT event, COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ? GROUP BY event"
  ).all(task.id);
  const counts = Object.fromEntries(events.map((item) => [item.event, item.total]));
  assert.equal(counts.lease_expired, 1);
  assert.equal(counts.retry_scheduled, 1);
});

test("concurrent agents cannot claim the same task", async (t) => {
  const { sqlite, call } = await setup(t);

  await call("/v1/tasks", { action: "list", payload: {} });

  const agentIds = Array.from(
    { length: 12 },
    (_, index) => `race-agent-${index + 1}`
  );

  const responses = await Promise.all(
    agentIds.map((agent_id) =>
      call("/v1/agent/poll", { agent_id })
    )
  );

  for (const response of responses) {
    assert.equal(response.status, 200);
  }

  const claims = responses
    .map((response) => response.body.task)
    .filter(Boolean);

  assert.equal(claims.length, 1);

  const claimed = claims[0];
  assert.ok(claimed.lease_token);
  assert.ok(agentIds.includes(claimed.lease_owner));
  assert.equal(claimed.attempt_count, 1);

  const rows = sqlite.prepare(
    "SELECT status, attempt_count, lease_owner, lease_token FROM tasks WHERE id = ?"
  ).all(claimed.id);

  assert.equal(rows.length, 1);
  assert.equal(rows[0].status, "running");
  assert.equal(rows[0].attempt_count, 1);
  assert.equal(rows[0].lease_owner, claimed.lease_owner);
  assert.equal(rows[0].lease_token, claimed.lease_token);
});


test("stress: bounded recovery batches restore 48 expired leases and all tasks are uniquely reclaimable", async (t) => {
  const { sqlite, call } = await setup(t);
  const totalTasks = 48;
  const taskIds = [];

  for (let index = 0; index < totalTasks; index += 1) {
    const created = await call("/v1/tasks", {
      action: "list",
      payload: { stress_fixture: index },
    });
    assert.equal(created.status, 201);
    taskIds.push(created.body.task.id);
  }

  const firstClaims = [];
  for (let index = 0; index < totalTasks; index += 1) {
    const claimed = await call("/v1/agent/poll", {
      agent_id: `stress-original-${index}`,
    });
    assert.equal(claimed.status, 200);
    assert.ok(claimed.body.task);
    firstClaims.push(claimed.body.task);
  }

  assert.equal(new Set(firstClaims.map((task) => task.id)).size, totalTasks);
  assert.deepEqual(new Set(firstClaims.map((task) => task.id)), new Set(taskIds));

  sqlite.prepare(`
    UPDATE tasks
    SET lease_until = ?
    WHERE status = 'running'
  `).run(new Date(Date.now() - 1000).toISOString());

  // Recovery scans at most 25 expired rows per poll. Two full batches plus
  // one final partial batch must restore every lease without claiming work.
  for (let batch = 0; batch < 2; batch += 1) {
    const recoveryPoll = await call("/v1/agent/poll", {
      agent_id: `stress-recovery-${batch}`,
    });
    assert.equal(recoveryPoll.status, 200);
    assert.equal(recoveryPoll.body.task, null);
    const remaining = sqlite.prepare(
      "SELECT COUNT(*) AS total FROM tasks WHERE status = 'running' AND lease_until <= ?"
    ).get(new Date().toISOString()).total;
    assert.equal(remaining, Math.max(0, totalTasks - ((batch + 1) * 25)));
  }

  const finalRecoveryPoll = await call("/v1/agent/poll", {
    agent_id: "stress-recovery-final",
  });
  assert.equal(finalRecoveryPoll.status, 200);
  assert.equal(finalRecoveryPoll.body.task, null);

  const recovered = sqlite.prepare(`
    SELECT status, COUNT(*) AS total,
      SUM(CASE WHEN attempt_count = 1 THEN 1 ELSE 0 END) AS unchanged_attempts
    FROM tasks GROUP BY status
  `).get();
  assert.equal(recovered.status, "queued");
  assert.equal(recovered.total, totalTasks);
  assert.equal(recovered.unchanged_attempts, totalTasks);

  const recoveryCounts = sqlite.prepare(`
    SELECT event, COUNT(*) AS total
    FROM task_recovery_logs
    GROUP BY event
  `).all();
  const eventCounts = Object.fromEntries(recoveryCounts.map((row) => [row.event, row.total]));
  assert.equal(eventCounts.lease_expired, totalTasks);
  assert.equal(eventCounts.retry_scheduled, totalTasks);

  sqlite.prepare("UPDATE tasks SET next_retry_at = ? WHERE status = 'queued'")
    .run(new Date(Date.now() - 1000).toISOString());

  const agentIds = Array.from(
    { length: totalTasks },
    (_, index) => `stress-reclaim-agent-${index}`
  );
  const reclaimResponses = await Promise.all(
    agentIds.map((agent_id) => call("/v1/agent/poll", { agent_id }))
  );
  assert.ok(reclaimResponses.every((response) => response.status === 200));

  const claims = reclaimResponses.map((response) => response.body.task).filter(Boolean);
  assert.equal(claims.length, totalTasks);
  assert.equal(new Set(claims.map((task) => task.id)).size, totalTasks);
  assert.equal(new Set(claims.map((task) => task.lease_token)).size, totalTasks);
  assert.ok(claims.every((task) => task.attempt_count === 2));
  assert.ok(claims.every((task) => agentIds.includes(task.lease_owner)));

  const finalState = sqlite.prepare(`
    SELECT COUNT(*) AS total,
      SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running,
      SUM(CASE WHEN attempt_count = 2 THEN 1 ELSE 0 END) AS retried,
      COUNT(DISTINCT lease_token) AS unique_tokens
    FROM tasks
  `).get();
  assert.equal(finalState.total, totalTasks);
  assert.equal(finalState.running, totalTasks);
  assert.equal(finalState.retried, totalTasks);
  assert.equal(finalState.unique_tokens, totalTasks);
});


test("stale owner cannot complete a task after lease expiry and reassignment", async (t) => {
  const { sqlite, call } = await setup(t);
  const created = await call("/v1/tasks", {
    action: "list",
    payload: { fixture: "stale-owner-after-reassignment" },
  });
  assert.equal(created.status, 201);
  const taskId = created.body.task.id;

  const first = await call("/v1/agent/poll", { agent_id: "original-owner" });
  const oldLease = first.body.task;
  assert.equal(oldLease.id, taskId);

  sqlite.prepare("UPDATE tasks SET lease_until = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), taskId);

  const recovery = await call("/v1/agent/poll", { agent_id: "recovery-agent" });
  assert.equal(recovery.status, 200);
  assert.equal(recovery.body.task, null);

  sqlite.prepare("UPDATE tasks SET next_retry_at = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), taskId);

  const reassigned = await call("/v1/agent/poll", { agent_id: "new-owner" });
  const newLease = reassigned.body.task;
  assert.equal(newLease.id, taskId);
  assert.equal(newLease.attempt_count, 2);
  assert.notEqual(newLease.lease_token, oldLease.lease_token);

  const staleResult = await call(`/v1/agent/tasks/${taskId}/result`, {
    status: "succeeded",
    result: { stale_owner: true },
    lease_token: oldLease.lease_token,
  });
  assert.equal(staleResult.status, 409);

  const stillOwned = sqlite.prepare(
    "SELECT status, lease_owner, lease_token, attempt_count FROM tasks WHERE id = ?"
  ).get(taskId);
  assert.equal(stillOwned.status, "running");
  assert.equal(stillOwned.lease_owner, "new-owner");
  assert.equal(stillOwned.lease_token, newLease.lease_token);
  assert.equal(stillOwned.attempt_count, 2);

  const validResult = await call(`/v1/agent/tasks/${taskId}/result`, {
    status: "succeeded",
    result: { accepted_owner: true },
    lease_token: newLease.lease_token,
  });
  assert.equal(validResult.status, 200);
  assert.equal(sqlite.prepare(
    "SELECT status FROM tasks WHERE id = ?"
  ).get(taskId).status, "succeeded");
});
