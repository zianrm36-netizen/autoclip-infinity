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
    "0005_allow_ubuntu_agent_actions.sql",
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

test("maintenance mode keeps health available and blocks database routes", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());
  env.MAINTENANCE_MODE = "true";
  env.DB = {
    prepare() { throw new Error("D1 must not be accessed during maintenance"); },
    batch() { throw new Error("D1 must not be accessed during maintenance"); },
  };

  const health = await worker.fetch(
    request("/health", "GET", undefined, false), env
  );
  assert.equal(health.status, 200);

  const id = "00000000-0000-4000-8000-000000000000";
  const token = "a".repeat(64);
  const lease = "00000000-0000-4000-8000-000000000001";
  const blocked = [
    request(`/v1/diagnostics/${id}?token=${token}`),
    request("/v1/diagnostics", "POST", { report: {} }),
    request("/v1/tasks"),
    request("/v1/tasks", "POST", {
      action: "submit", payload: { video: "test.mp4" },
    }),
    request("/v1/agent/poll", "POST", { agent_id: "test-agent" }),
    request(`/v1/agent/tasks/${id}/heartbeat`, "POST", { lease_token: lease }),
    request(`/v1/agent/tasks/${id}/result`, "POST", {
      status: "succeeded", lease_token: lease,
    }),
  ];

  for (const req of blocked) {
    const response = await worker.fetch(req, env);
    const body = await response.json();
    assert.equal(response.status, 503);
    assert.equal(body.error, "maintenance_mode");
  }
});

test("protected routes reject invalid credentials", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const response = await worker.fetch(
    request("/v1/tasks", "GET", undefined, false), env
  );

  assert.equal(response.status, 401);
});

test("agent ping verifies credentials without accessing D1 or task queues", async () => {
  const env = {
    BRIDGE_SHARED_SECRET: "test-secret",
    DB: {
      prepare() { throw new Error("Ping must not access D1"); },
      batch() { throw new Error("Ping must not access D1"); },
    },
  };

  const unauthorized = await worker.fetch(
    request("/v1/agent/ping", "POST", { agent_id: "ubuntu-dev-01" }, false), env
  );
  assert.equal(unauthorized.status, 401);

  const invalidId = await worker.fetch(
    request("/v1/agent/ping", "POST", { agent_id: "cloud-worker-01" }), env
  );
  assert.equal(invalidId.status, 400);

  const response = await worker.fetch(
    request("/v1/agent/ping", "POST", { agent_id: "ubuntu-dev-01" }), env
  );
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.deepEqual(body, {
    ok: true,
    service: "autoclip-bridge",
    agent_id: "ubuntu-dev-01",
    protocol: "ubuntu-agent-v1",
  });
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

console.log("Bridge test harness: SQLite in-memory D1 adapter");


test("Ubuntu development tasks are allowlisted and validated", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  for (const [action, payload] of [
    ["agent_diagnostics", {}],
    ["repo_status", {}],
    ["run_tests", { suite: "router" }],
    ["run_tests", { suite: "agent" }],
  ]) {
    const response = await worker.fetch(
      request("/v1/tasks", "POST", { action, payload }), env
    );
    assert.equal(response.status, 201, action);
  }

  const invalid = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "run_tests", payload: { suite: "arbitrary", command: "rm -rf /" },
    }), env
  );
  assert.equal(invalid.status, 400);
});

test("Ubuntu development agent cannot claim ordinary video-processing tasks", async (t) => {
  const { sqlite, env } = await setup();
  t.after(() => sqlite.close());

  const devResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "repo_status", payload: {},
    }), env
  );
  assert.equal(devResponse.status, 201);

  const processResponse = await worker.fetch(
    request("/v1/tasks", "POST", {
      action: "process",
      payload: { video: "sample.mp4", job_id: "JOB-001" },
    }), env
  );
  assert.equal(processResponse.status, 201);

  // A regular cloud worker must skip the older development-only task.
  const regularPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "cloud-worker-01" }), env
  );
  const regularClaim = await regularPoll.json();
  assert.equal(regularClaim.task.action, "process");

  // The Ubuntu development agent receives only the dedicated task.
  const devPoll = await worker.fetch(
    request("/v1/agent/poll", "POST", { agent_id: "ubuntu-dev-01" }), env
  );
  const devClaim = await devPoll.json();
  assert.equal(devClaim.task.action, "repo_status");
});

test("Ubuntu action migration preserves existing task and lease data", async () => {
  const sqlite = new DatabaseSync(":memory:");
  try {
    for (const file of [
      "0001_create_tasks.sql",
      "0002_allow_process_action.sql",
      "0003_create_diagnostic_reports.sql",
      "0004_add_task_recovery.sql",
    ]) {
      sqlite.exec(await readFile(new URL(`migrations/${file}`, root), "utf8"));
    }

    sqlite.prepare(`
      INSERT INTO tasks (
        id, action, payload_json, status, result_json, error_text,
        created_at, updated_at, attempt_count, max_attempts,
        lease_owner, lease_token, lease_until, heartbeat_at, next_retry_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    `).run(
      "legacy-task-001", "process", JSON.stringify({ video: "kept.mp4" }),
      "running", null, null, "2026-01-01T00:00:00.000Z",
      "2026-01-01T00:01:00.000Z", 2, 4, "worker-01",
      "00000000-0000-4000-8000-000000000001",
      "2026-01-01T00:06:00.000Z", "2026-01-01T00:01:00.000Z", null
    );

    sqlite.exec(await readFile(
      new URL("migrations/0005_allow_ubuntu_agent_actions.sql", root), "utf8"
    ));

    const row = sqlite.prepare("SELECT * FROM tasks WHERE id = ?").get("legacy-task-001");
    assert.equal(row.action, "process");
    assert.equal(row.status, "running");
    assert.equal(row.attempt_count, 2);
    assert.equal(row.max_attempts, 4);
    assert.equal(row.lease_owner, "worker-01");
    assert.equal(row.lease_token, "00000000-0000-4000-8000-000000000001");
    assert.equal(JSON.parse(row.payload_json).video, "kept.mp4");

    sqlite.prepare(`
      INSERT INTO tasks (id, action, payload_json, created_at, updated_at)
      VALUES (?, ?, ?, ?, ?)
    `).run("new-agent-task", "agent_diagnostics", "{}", "now", "now");

    assert.throws(() => sqlite.prepare(`
      INSERT INTO tasks (id, action, payload_json, created_at, updated_at)
      VALUES (?, ?, ?, ?, ?)
    `).run("bad-task", "arbitrary_shell", "{}", "now", "now"));

    const indexes = sqlite.prepare(
      "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'tasks'"
    ).all().map((entry) => entry.name);
    for (const name of [
      "idx_tasks_status_created", "idx_tasks_created",
      "idx_tasks_lease", "idx_tasks_retry",
    ]) assert.ok(indexes.includes(name), name);
  } finally {
    sqlite.close();
  }
});
