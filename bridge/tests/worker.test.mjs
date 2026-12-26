import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";

const root = new URL("../", import.meta.url);
const workerSource = await readFile(
  new URL("src/worker.js", root), "utf8"
);
const workerUrl =
  "data:text/javascript;base64," +
  Buffer.from(workerSource).toString("base64");
const worker = (await import(workerUrl)).default;

class D1Statement {
  constructor(db, sql, values = []) {
    this.db = db;
    this.sql = sql;
    this.values = values;
  }

  bind(...values) {
    return new D1Statement(this.db, this.sql, values);
  }

  first() {
    return this.db.prepare(this.sql).get(...this.values) ?? null;
  }

  all() {
    return { results: this.db.prepare(this.sql).all(...this.values) };
  }

  run() {
    return this.db.prepare(this.sql).run(...this.values);
  }
}

class D1Memory {
  constructor(db) {
    this.db = db;
  }

  prepare(sql) {
    return new D1Statement(this.db, sql);
  }

  async batch(statements) {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const results = statements.map((statement) => statement.run());
      this.db.exec("COMMIT");
      return results;
    } catch (error) {
      this.db.exec("ROLLBACK");
      throw error;
    }
  }
}

async function setup() {
  const sqlite = new DatabaseSync(":memory:");
  const db = new D1Memory(sqlite);

  for (const file of [
    "0001_create_tasks.sql",
    "0002_allow_process_action.sql",
    "0003_create_diagnostic_reports.sql",
    "0004_add_task_recovery.sql",
    "0005_unique_process_job_id.sql",
  ]) {
    const sql = await readFile(
      new URL(`migrations/${file}`, root), "utf8"
    );
    sqlite.exec(sql);
  }

  return {
    sqlite,
    env: { DB: db, BRIDGE_SHARED_SECRET: "test-secret" },
  };
}

function request(path, method = "GET", body, authorized = true) {
  return new Request(`https://test.local${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(authorized
        ? { Authorization: "Bearer test-secret" }
        : { Authorization: "Bearer invalid-secret" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}

test("health endpoint works without authentication", async () => {
  const response = await worker.fetch(
    request("/health", "GET", undefined, false), {}
  );
  const body = await response.json();

  assert.equal(response.status, 200);
  assert.equal(body.ok, true);
  assert.equal(body.service, "autoclip-bridge");
});

test("protected routes reject invalid credentials", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const response = await worker.fetch(
    request("/v1/tasks", "GET", undefined, false), env
  );

  assert.equal(response.status, 401);
});

test("explicit retryable failure requeues task with bounded backoff", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "transient-network-error.mp4" },
    }), env
  );
  const createdBody = await created.json();
  const claimedResponse = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "retry-test", actions: ["process"] }), env
  );
  const claimed = await claimedResponse.json();

  const failed = await worker.fetch(
    request(`/v1/agent/tasks/${createdBody.task.id}/result`, "POST", {
      status: "failed",
      retryable: true,
      error: "temporary provider timeout",
      lease_token: claimed.task.lease_token,
    }), env
  );
  const body = await failed.json();
  assert.equal(failed.status, 200);
  assert.equal(body.task.status, "queued");
  assert.equal(body.retry_scheduled, true);
  assert.equal(typeof body.task.next_retry_at, "string");

  const row = sqlite.prepare(
    "SELECT status, attempt_count, max_attempts, next_retry_at, lease_token FROM tasks WHERE id = ?"
  ).get(createdBody.task.id);
  assert.equal(row.status, "queued");
  assert.equal(row.attempt_count, 1);
  assert.equal(row.max_attempts, 3);
  assert.ok(Date.parse(row.next_retry_at) > Date.now());
  assert.equal(row.lease_token, null);

  const log = sqlite.prepare(
    "SELECT event, attempt_count, lease_owner FROM task_recovery_logs WHERE task_id = ?"
  ).get(createdBody.task.id);
  assert.equal(log.event, "retry_scheduled");
  assert.equal(log.attempt_count, 1);
  assert.equal(log.lease_owner, "retry-test");

  const duplicateReport = await worker.fetch(
    request(`/v1/agent/tasks/${createdBody.task.id}/result`, "POST", {
      status: "failed",
      retryable: true,
      error: "duplicate stale report",
      lease_token: claimed.task.lease_token,
    }), env
  );
  assert.equal(duplicateReport.status, 409);
  assert.equal(sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ?"
  ).get(createdBody.task.id).total, 1);
});

test("retryable task cannot be reclaimed before backoff and can be reclaimed after", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "backoff-enforcement.mp4" },
    }), env
  );
  const createdBody = await created.json();
  const firstClaimResponse = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "first-runner", actions: ["process"] }), env
  );
  const firstClaim = await firstClaimResponse.json();

  const failed = await worker.fetch(
    request(`/v1/agent/tasks/${createdBody.task.id}/result`, "POST", {
      status: "failed",
      retryable: true,
      error: "temporary network timeout",
      lease_token: firstClaim.task.lease_token,
    }), env
  );
  assert.equal(failed.status, 200);

  const earlyPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "early-runner", actions: ["process"] }), env
  );
  assert.equal((await earlyPoll.json()).task, null);

  sqlite.prepare("UPDATE tasks SET next_retry_at = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), createdBody.task.id);

  const retryPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "retry-runner", actions: ["process"] }), env
  );
  const retryClaim = await retryPoll.json();
  assert.equal(retryPoll.status, 200);
  assert.equal(retryClaim.task.id, createdBody.task.id);
  assert.equal(retryClaim.task.status, "running");
  assert.equal(retryClaim.task.attempt_count, 2);
  assert.notEqual(retryClaim.task.lease_token, firstClaim.task.lease_token);
});

test("retryable failure becomes terminal when max attempts are exhausted", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "repeated-transient-error.mp4" },
    }), env
  );
  const createdBody = await created.json();
  sqlite.prepare("UPDATE tasks SET max_attempts = 1 WHERE id = ?").run(createdBody.task.id);
  const claimedResponse = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "retry-test", actions: ["process"] }), env
  );
  const claimed = await claimedResponse.json();

  const failed = await worker.fetch(
    request(`/v1/agent/tasks/${createdBody.task.id}/result`, "POST", {
      status: "failed",
      retryable: true,
      error: "temporary provider timeout",
      lease_token: claimed.task.lease_token,
    }), env
  );
  const body = await failed.json();
  assert.equal(failed.status, 200);
  assert.equal(body.task.status, "failed");
  assert.equal(body.retry_scheduled, undefined);

  const log = sqlite.prepare(
    "SELECT event, attempt_count FROM task_recovery_logs WHERE task_id = ?"
  ).get(createdBody.task.id);
  assert.equal(log.event, "retry_exhausted");
  assert.equal(log.attempt_count, 1);
});

test("non-retryable failure remains terminal", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "invalid-media.mp4" },
    }), env
  );
  const createdBody = await created.json();
  const claimedResponse = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "retry-test", actions: ["process"] }), env
  );
  const claimed = await claimedResponse.json();

  const failed = await worker.fetch(
    request(`/v1/agent/tasks/${createdBody.task.id}/result`, "POST", {
      status: "failed",
      retryable: false,
      error: "invalid media input",
      lease_token: claimed.task.lease_token,
    }), env
  );
  const body = await failed.json();
  assert.equal(failed.status, 200);
  assert.equal(body.task.status, "failed");
  assert.equal(sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE task_id = ?"
  ).get(createdBody.task.id).total, 0);
});

test("failure result rejects a non-boolean retryable flag", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "retry-flag-validation.mp4" },
    }), env
  );
  const createdBody = await created.json();
  const claimedResponse = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "retry-test", actions: ["process"] }), env
  );
  const claimed = await claimedResponse.json();

  const failed = await worker.fetch(
    request(`/v1/agent/tasks/${createdBody.task.id}/result`, "POST", {
      status: "failed",
      retryable: "yes",
      error: "invalid retry flag",
      lease_token: claimed.task.lease_token,
    }), env
  );
  const body = await failed.json();
  assert.equal(failed.status, 400);
  assert.equal(body.error, "invalid_retryable_flag");
  assert.equal(sqlite.prepare(
    "SELECT status FROM tasks WHERE id = ?"
  ).get(createdBody.task.id).status, "running");
});

test("task can be created, claimed once, and completed", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const createdResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "submit",
      payload: { video: "test.mp4" },
    }),
    env
  );

  assert.equal(createdResponse.status, 201);
  const created = await createdResponse.json();
  assert.equal(created.task.status, "queued");

  const pollResponse = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "test-agent" }), env
  );
  const claimed = await pollResponse.json();

  assert.equal(pollResponse.status, 200);
  assert.equal(claimed.task.id, created.task.id);
  assert.equal(claimed.task.status, "running");
  assert.deepEqual(claimed.task.payload, { video: "test.mp4" });
  assert.equal(typeof claimed.task.lease_token, "string");

  const secondPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "test-agent" }), env
  );
  const emptyQueue = await secondPoll.json();
  assert.equal(emptyQueue.task, null);

  const resultResponse = await worker.fetch(
    request(`/v1/agent/tasks/${created.task.id}/result`, "POST", {
      status: "succeeded",
      result: { returncode: 0 },
      lease_token: claimed.task.lease_token,
    }),
    env
  );

  assert.equal(resultResponse.status, 200);

  const finalResponse = await worker.fetch(
    request(`/v1/tasks/${created.task.id}`), env
  );
  const finalBody = await finalResponse.json();

  assert.equal(finalBody.task.status, "succeeded");
  for (const field of ["payload", "result", "error", "lease_token"]) {
    assert.equal(Object.hasOwn(finalBody.task, field), false, `${field} must not be exposed`);
  }
});


test("concurrent agent polls cannot claim the same queued task twice", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const createdResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "single-task.mp4" },
    }),
    env
  );
  assert.equal(createdResponse.status, 201);
  const created = await createdResponse.json();

  const responses = await Promise.all(
    Array.from({ length: 16 }, (_, index) =>
      worker.fetch(
        request("/v1/agent/poll", "POST", {
          agent_id: `parallel-agent-${index}`,
          actions: ["process"],
        }),
        env
      )
    )
  );
  const bodies = await Promise.all(responses.map((response) => response.json()));
  for (const response of responses) assert.equal(response.status, 200);

  const claimed = bodies.filter((body) => body.task !== null);
  assert.equal(claimed.length, 1);
  assert.equal(claimed[0].task.id, created.task.id);
  assert.equal(claimed[0].task.status, "running");

  const runningCount = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM tasks WHERE id = ? AND status = 'running'"
  ).get(created.task.id).total;
  assert.equal(runningCount, 1);
});


test("task list exposes only safe task metadata", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const createdResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "submit",
      payload: { secret: "do-not-expose" },
    }),
    env
  );
  assert.equal(createdResponse.status, 201);
  const created = await createdResponse.json();

  sqlite.prepare(
    "UPDATE tasks SET result_json = ?, error_text = ? WHERE id = ?"
  ).run(JSON.stringify({ private_result: true }), "private error", created.task.id);

  const listResponse = await worker.fetch(request("/v1/tasks", "GET"), env);
  const listBody = await listResponse.json();
  assert.equal(listResponse.status, 200);
  assert.equal(listBody.tasks.length, 1);
  assert.equal(listBody.tasks[0].id, created.task.id);
  assert.equal(listBody.tasks[0].status, "queued");
  for (const field of ["payload", "result", "error", "lease_token"]) {
    assert.equal(Object.hasOwn(listBody.tasks[0], field), false, `${field} must not be exposed`);
  }
});


test("task list limit is normalized to a safe integer", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  for (let index = 0; index < 4; index += 1) {
    const response = await worker.fetch(
      request("/v1/tasks", "POST", {
        action: "submit",
        payload: { item: index },
      }),
      env
    );
    assert.equal(response.status, 201);
  }

  for (const [query, expected] of [
    ["1.9", 1],
    ["0", 1],
    ["-4.7", 1],
    ["999.8", 4],
    ["not-a-number", 4],
    ["", 4],
  ]) {
    const response = await worker.fetch(
      request(`/v1/tasks?limit=${encodeURIComponent(query)}`),
      env
    );
    assert.equal(response.status, 200, `limit=${query}`);
    const body = await response.json();
    assert.equal(body.tasks.length, expected, `limit=${query}`);
  }
});

test("oversized task request is rejected without inserting a task", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const response = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "submit",
      payload: { data: "x".repeat(16 * 1024) },
    }),
    env
  );

  const body = await response.json();
  const count = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM tasks"
  ).get().total;

  assert.equal(response.status, 413);
  assert.equal(body.error, "task_payload_too_large");
  assert.equal(count, 0);
});


test("process task submission rejects paths and accepts plain filenames", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  for (const video of ["../secret.mp4", "folder/video.mp4", "folder\\video.mp4", ".", "..", "https://example.com/video.mp4"]) {
    const response = await worker.fetch(
      request("/v1/tasks", "POST", {
        action: "process",
        payload: { video },
      }),
      env
    );
    const body = await response.json();
    assert.equal(response.status, 400, `must reject ${JSON.stringify(video)}`);
    assert.equal(body.error, "invalid_process_payload");
  }

  const valid = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "RESTORASI ADV 150 !! NGECAT NYA GAK SAMPE 5 HARI !! AtenxKatros.mov" },
    }),
    env
  );
  assert.equal(valid.status, 201);

  const count = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM tasks"
  ).get().total;
  assert.equal(count, 1);
});


test("process task job IDs must start with an alphanumeric character", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  for (const job_id of [".", "..", ".hidden", "_leading", "-leading"]) {
    const response = await worker.fetch(
      request("/v1/tasks", "POST", {
        action: "process",
        payload: { video: "invalid-id.mp4", job_id },
      }),
      env
    );
    const body = await response.json();
    assert.equal(response.status, 400, `must reject job_id=${JSON.stringify(job_id)}`);
    assert.equal(body.error, "invalid_process_payload");
  }

  for (const job_id of ["A", "1", "a.b", "a_b", "a-b"]) {
    const response = await worker.fetch(
      request("/v1/tasks", "POST", {
        action: "process",
        payload: { video: "valid-id.mp4", job_id },
      }),
      env
    );
    assert.equal(response.status, 201, `must accept job_id=${job_id}`);
  }
});

test("process tasks reject a job_id already used by another process task", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const first = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "first.mp4", job_id: "stable-job-001" },
    }),
    env
  );
  assert.equal(first.status, 201);
  const firstBody = await first.json();
  sqlite.prepare("UPDATE tasks SET status = 'failed' WHERE id = ?")
    .run(firstBody.task.id);

  const duplicate = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "second.mp4", job_id: "stable-job-001" },
    }),
    env
  );
  const duplicateBody = await duplicate.json();
  assert.equal(duplicate.status, 409);
  assert.equal(duplicateBody.error, "duplicate_process_job_id");

  const count = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM tasks WHERE action = 'process'"
  ).get().total;
  assert.equal(count, 1);
});

test("unique job_id migration fails closed when historical duplicates exist", async (t) => {
  const sqlite = new DatabaseSync(":memory:");
  t.after(() => sqlite.close());

  for (const file of [
    "0001_create_tasks.sql",
    "0002_allow_process_action.sql",
    "0003_create_diagnostic_reports.sql",
    "0004_add_task_recovery.sql",
  ]) {
    const sql = await readFile(new URL(`migrations/${file}`, root), "utf8");
    sqlite.exec(sql);
  }

  sqlite.prepare(
    "INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at) VALUES (?, 'process', ?, 'failed', 1, 1)"
  ).run("legacy-duplicate-1", JSON.stringify({ job_id: "historical-collision" }));
  sqlite.prepare(
    "INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at) VALUES (?, 'process', ?, 'failed', 1, 1)"
  ).run("legacy-duplicate-2", JSON.stringify({ job_id: "historical-collision" }));

  const migration = await readFile(
    new URL("migrations/0005_unique_process_job_id.sql", root), "utf8"
  );
  assert.throws(() => sqlite.exec(migration), /UNIQUE constraint failed/);
});

test("job_id uniqueness is scoped to process tasks", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const legacy = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "submit",
      payload: { job_id: "shared-label", video: "legacy.mp4" },
    }),
    env
  );
  const process = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { job_id: "shared-label", video: "process.mp4" },
    }),
    env
  );

  assert.equal(legacy.status, 201);
  assert.equal(process.status, 201);
});

test("agent action filters isolate process tasks and preserve legacy polling", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const submitResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "submit",
      payload: { video: "legacy-task.mp4" },
    }),
    env
  );
  const processResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "cloud-task.mp4" },
    }),
    env
  );
  assert.equal(submitResponse.status, 201);
  assert.equal(processResponse.status, 201);

  const cloudPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", {
      agent_id: "cloud-runner",
      actions: ["process"],
    }),
    env
  );
  const cloudClaim = await cloudPoll.json();
  assert.equal(cloudPoll.status, 200);
  assert.equal(cloudClaim.task.action, "process");
  assert.equal(cloudClaim.task.payload.video, "cloud-task.mp4");

  const cloudPollAgain = await worker.fetch(
    request("/v1/agent/poll", "POST", {
      agent_id: "cloud-runner",
      actions: ["process"],
    }),
    env
  );
  const cloudEmpty = await cloudPollAgain.json();
  assert.equal(cloudEmpty.task, null);

  // Omitting actions retains the existing Termux Agent behavior.
  const legacyPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "termux-agent" }),
    env
  );
  const legacyClaim = await legacyPoll.json();
  assert.equal(legacyClaim.task.action, "submit");
  assert.equal(legacyClaim.task.payload.video, "legacy-task.mp4");
});

test("agent poll rejects invalid action capability filters", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "must-remain-queued.mp4" },
    }),
    env
  );
  assert.equal(created.status, 201);

  for (const actions of [[], ["unknown"], ["process", "process"], "process"]) {
    const response = await worker.fetch(
      request("/v1/agent/poll", "POST", {
        agent_id: "cloud-runner",
        actions,
      }),
      env
    );
    const body = await response.json();
    assert.equal(response.status, 400);
    assert.equal(body.error, "invalid_agent_actions");
  }

  const count = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM tasks WHERE status = 'queued'"
  ).get().total;
  assert.equal(count, 1);
});

test("agent poll can claim only the requested task ID", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const first = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "older-task.mp4" },
    }),
    env
  );
  const second = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "target-task.mp4" },
    }),
    env
  );
  const firstBody = await first.json();
  const secondBody = await second.json();
  assert.equal(first.status, 201);
  assert.equal(second.status, 201);

  const response = await worker.fetch(
    request("/v1/agent/poll", "POST", {
      agent_id: "staging-e2e",
      actions: ["process"],
      task_id: secondBody.task.id,
    }),
    env
  );
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.task.id, secondBody.task.id);
  assert.equal(body.task.payload.video, "target-task.mp4");

  const firstStatus = sqlite.prepare(
    "SELECT status FROM tasks WHERE id = ?"
  ).get(firstBody.task.id).status;
  assert.equal(firstStatus, "queued");
});

test("agent poll rejects malformed targeted task IDs without claiming work", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "stay-queued.mp4" },
    }),
    env
  );

  const response = await worker.fetch(
    request("/v1/agent/poll", "POST", {
      agent_id: "staging-e2e",
      actions: ["process"],
      task_id: "not-a-uuid",
    }),
    env
  );
  const body = await response.json();
  assert.equal(response.status, 400);
  assert.equal(body.error, "invalid_agent_task_id");
  assert.equal(sqlite.prepare(
    "SELECT COUNT(*) AS total FROM tasks WHERE status = 'queued'"
  ).get().total, 1);
});

console.log("Bridge test harness: SQLite in-memory D1 adapter");


test("retry lifecycle recovers twice, succeeds on final allowed attempt, and never double-claims", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const created = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "retry-lifecycle-fixture.mp4" },
    }), env
  );
  const taskId = (await created.json()).task.id;

  async function claim(agentId) {
    const response = await worker.fetch(
      request("/v1/agent/poll", "POST", { agent_id: agentId, actions: ["process"] }), env
    );
    assert.equal(response.status, 200);
    return (await response.json()).task;
  }

  async function report(status, leaseToken, retryable = false) {
    return worker.fetch(
      request(`/v1/agent/tasks/${taskId}/result`, "POST", {
        status,
        retryable,
        error: status === "failed" ? "temporary provider timeout" : undefined,
        result: status === "succeeded" ? { output_count: 3 } : undefined,
        lease_token: leaseToken,
      }), env
    );
  }

  const first = await claim("lifecycle-agent-1");
  assert.equal(first.id, taskId);
  assert.equal(first.attempt_count, 1);

  // A running task cannot be claimed by a second agent.
  assert.equal(await claim("duplicate-agent"), null);

  const firstFailure = await report("failed", first.lease_token, true);
  const firstFailureBody = await firstFailure.json();
  assert.equal(firstFailure.status, 200);
  assert.equal(firstFailureBody.task.status, "queued");
  assert.equal(firstFailureBody.retry_scheduled, true);

  // A stale acknowledgement cannot schedule another retry.
  const staleFirstReport = await report("failed", first.lease_token, true);
  assert.equal(staleFirstReport.status, 409);

  sqlite.prepare("UPDATE tasks SET next_retry_at = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), taskId);

  const second = await claim("lifecycle-agent-2");
  assert.equal(second.id, taskId);
  assert.equal(second.attempt_count, 2);
  assert.notEqual(second.lease_token, first.lease_token);

  const secondFailure = await report("failed", second.lease_token, true);
  const secondFailureBody = await secondFailure.json();
  assert.equal(secondFailure.status, 200);
  assert.equal(secondFailureBody.task.status, "queued");
  assert.equal(secondFailureBody.retry_scheduled, true);

  sqlite.prepare("UPDATE tasks SET next_retry_at = ? WHERE id = ?")
    .run(new Date(Date.now() - 1000).toISOString(), taskId);

  const third = await claim("lifecycle-agent-3");
  assert.equal(third.id, taskId);
  assert.equal(third.attempt_count, 3);
  assert.notEqual(third.lease_token, second.lease_token);

  const success = await report("succeeded", third.lease_token);
  const successBody = await success.json();
  assert.equal(success.status, 200);
  assert.equal(successBody.task.status, "succeeded");
  assert.equal(successBody.task.attempt_count, 3);
  assert.deepEqual(successBody.task.result, { output_count: 3 });

  // Terminal success cannot be claimed or overwritten by stale reports.
  assert.equal(await claim("after-success-agent"), null);
  const staleSecondReport = await report("failed", second.lease_token, true);
  assert.equal(staleSecondReport.status, 409);

  const finalRow = sqlite.prepare(
    "SELECT status, attempt_count, max_attempts, lease_token FROM tasks WHERE id = ?"
  ).get(taskId);
  assert.equal(finalRow.status, "succeeded");
  assert.equal(finalRow.attempt_count, 3);
  assert.equal(finalRow.max_attempts, 3);
  assert.equal(finalRow.lease_token, null);

  const recovery = sqlite.prepare(
    "SELECT event, attempt_count FROM task_recovery_logs WHERE task_id = ? ORDER BY created_at, rowid"
  ).all(taskId);
  assert.equal(recovery.length, 2);
  assert.deepEqual(recovery.map((entry) => entry.event), ["retry_scheduled", "retry_scheduled"]);
  assert.deepEqual(recovery.map((entry) => entry.attempt_count), [1, 2]);
});
