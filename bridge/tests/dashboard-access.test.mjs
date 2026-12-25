import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";
import { webcrypto } from "node:crypto";

const root = new URL("../", import.meta.url);
const workerSource = await readFile(new URL("src/worker.js", root), "utf8");
const workerUrl = "data:text/javascript;base64," + Buffer.from(workerSource).toString("base64");
const worker = (await import(workerUrl)).default;
let domainCounter = 0;

class D1Statement {
  constructor(db, sql, values = []) { this.db = db; this.sql = sql; this.values = values; }
  bind(...values) { return new D1Statement(this.db, this.sql, values); }
  first() { return this.db.prepare(this.sql).get(...this.values) ?? null; }
  all() { return { results: this.db.prepare(this.sql).all(...this.values) }; }
  run() { return this.db.prepare(this.sql).run(...this.values); }
}
class D1Memory {
  constructor(db) { this.db = db; }
  prepare(sql) { return new D1Statement(this.db, sql); }
  async batch(statements) {
    this.db.exec("BEGIN IMMEDIATE");
    try { const results = statements.map((statement) => statement.run()); this.db.exec("COMMIT"); return results; }
    catch (error) { this.db.exec("ROLLBACK"); throw error; }
  }
}

async function setup(t) {
  const sqlite = new DatabaseSync(":memory:");
  t.after(() => sqlite.close());
  for (const file of [
    "0001_create_tasks.sql", "0002_allow_process_action.sql",
    "0003_create_diagnostic_reports.sql", "0004_add_task_recovery.sql",
    "0005_unique_process_job_id.sql",
  ]) sqlite.exec(await readFile(new URL(`migrations/${file}`, root), "utf8"));
  const domain = `test-${++domainCounter}.cloudflareaccess.com`;
  const pair = await webcrypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true, ["sign", "verify"]
  );
  const jwk = await webcrypto.subtle.exportKey("jwk", pair.publicKey);
  Object.assign(jwk, { kid: "dashboard-test-key", alg: "RS256", use: "sig" });
  t.mock.method(globalThis, "fetch", async (input) => {
    assert.equal(String(input), `https://${domain}/cdn-cgi/access/certs`);
    return new Response(JSON.stringify({ keys: [jwk] }), { status: 200, headers: { "content-type": "application/json" } });
  });
  return {
    sqlite,
    pair,
    jwk,
    env: {
      DB: new D1Memory(sqlite),
      BRIDGE_SHARED_SECRET: "existing-agent-secret",
      CF_ACCESS_TEAM_DOMAIN: domain,
      CF_ACCESS_AUD: "autoclip-dashboard-test-audience",
      CF_ACCESS_ALLOWED_EMAILS: "owner@example.com",
      CF_ACCESS_ALLOWED_SERVICE_TOKEN_IDS: "service-client-id-123",
    },
  };
}

function b64url(value) { return Buffer.from(value).toString("base64url"); }
async function token(pair, env, overrides = {}) {
  const header = { alg: "RS256", typ: "JWT", kid: "dashboard-test-key" };
  const now = Math.floor(Date.now() / 1000);
  const claims = {
    iss: `https://${env.CF_ACCESS_TEAM_DOMAIN}`,
    aud: [env.CF_ACCESS_AUD],
    exp: now + 600,
    nbf: now - 10,
    email: "owner@example.com",
    ...overrides,
  };
  const input = b64url(JSON.stringify(header)) + "." + b64url(JSON.stringify(claims));
  const signature = await webcrypto.subtle.sign("RSASSA-PKCS1-v1_5", pair.privateKey, new TextEncoder().encode(input));
  return input + "." + Buffer.from(signature).toString("base64url");
}
function request(path, jwt) {
  return new Request(`https://bridge.test${path}`, {
    method: "GET",
    headers: jwt ? { "Cf-Access-Jwt-Assertion": jwt } : {},
  });
}

test("Cloudflare Access identity can read aggregate summary without exposing task secrets", async (t) => {
  const { sqlite, pair, env } = await setup(t);
  sqlite.prepare("INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)")
    .run("task-queued", "process", JSON.stringify({ video: "private-source.mp4" }), "queued", "2026-12-23T00:00:00.000Z", "2026-12-23T00:00:00.000Z");
  sqlite.prepare("INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at, lease_token) VALUES (?, ?, ?, ?, ?, ?, ?)")
    .run("task-running", "process", JSON.stringify({ video: "private-source-2.mp4" }), "running", "2026-12-23T00:01:00.000Z", "2026-12-23T00:01:00.000Z", "private-lease-token");

  const jwt = await token(pair, env);
  const response = await worker.fetch(request("/v1/dashboard/summary", jwt), env);
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.deepEqual(body.summary, { total: 2, queued: 1, running: 1, succeeded: 0, failed: 0 });
  assert.equal(body.recent_tasks.length, 2);
  assert.equal(Object.hasOwn(body.recent_tasks[0], "lease_token"), false);
  assert.equal(JSON.stringify(body).includes("private-source"), false);
  assert.equal(JSON.stringify(body).includes("private-lease-token"), false);
});

test("dashboard API rejects missing JWT, wrong audience, expired tokens, and unapproved email", async (t) => {
  const { pair, env } = await setup(t);
  const cases = [
    [null, 401],
    [await token(pair, env, { aud: ["another-audience"] }), 401],
    [await token(pair, env, { exp: Math.floor(Date.now() / 1000) - 1 }), 401],
    [await token(pair, env, { email: "intruder@example.com" }), 401],
    [await token(pair, env, { nbf: Math.floor(Date.now() / 1000) + 120 }), 401],
  ];
  for (const [jwt, expectedStatus] of cases) {
    const response = await worker.fetch(request("/v1/dashboard/tasks", jwt), env);
    assert.equal(response.status, expectedStatus);
  }
});

test("dashboard API rejects a JWT with a forged signature", async (t) => {
  const { pair, env } = await setup(t);
  const attacker = await webcrypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true, ["sign", "verify"]
  );
  const forged = await token(attacker, env);
  const response = await worker.fetch(request("/v1/dashboard/summary", forged), env);
  assert.equal(response.status, 401);
});

test("dashboard API fails closed until Access configuration is provided", async (t) => {
  const { sqlite } = await setup(t);
  const response = await worker.fetch(request("/v1/dashboard/summary"), { DB: { prepare() { throw new Error("DB must not be touched"); } } });
  const body = await response.json();
  assert.equal(response.status, 503);
  assert.equal(body.error, "dashboard_auth_not_configured");
  assert.ok(sqlite);
});


test("Access-protected task history and detail expose retry metadata only", async (t) => {
  const { sqlite, pair, env } = await setup(t);
  const now = "2026-12-23T00:00:00.000Z";
  sqlite.prepare(`
    INSERT INTO tasks
      (id, action, payload_json, status, result_json, error_text, created_at, updated_at,
       attempt_count, max_attempts, lease_token, lease_owner)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `).run(
    "history-task-01", "process", JSON.stringify({ video: "private-video.mp4" }),
    "failed", JSON.stringify({ private: "result" }), "private error", now, now,
    2, 3, "private-lease", "private-runner"
  );

  const jwt = await token(pair, env);
  const listResponse = await worker.fetch(request("/v1/dashboard/tasks?limit=10", jwt), env);
  const list = await listResponse.json();
  assert.equal(listResponse.status, 200);
  assert.equal(list.tasks.length, 1);
  assert.deepEqual(list.tasks[0], {
    id: "history-task-01", action: "process", status: "failed",
    created_at: now, updated_at: now, attempt_count: 2, max_attempts: 3,
  });

  const detailResponse = await worker.fetch(request("/v1/dashboard/tasks/history-task-01", jwt), env);
  const detail = await detailResponse.json();
  assert.equal(detailResponse.status, 200);
  assert.deepEqual(detail.task, list.tasks[0]);

  const serialized = JSON.stringify({ list, detail });
  for (const secret of ["private-video.mp4", "private-lease", "private-runner", "private error", "private"]) {
    assert.equal(serialized.includes(secret), false, `must not expose ${secret}`);
  }
});

test("Access-protected task detail rejects malformed and unknown identifiers", async (t) => {
  const { pair, env } = await setup(t);
  const jwt = await token(pair, env);
  const malformed = await worker.fetch(request("/v1/dashboard/tasks/a/b", jwt), env);
  assert.equal(malformed.status, 400);
  const missing = await worker.fetch(request("/v1/dashboard/tasks/not-found", jwt), env);
  assert.equal(missing.status, 404);
});


test("dashboard API remains read-only for POST, PUT, and DELETE", async (t) => {
  const { sqlite, pair, env } = await setup(t);
  const jwt = await token(pair, env);
  const before = sqlite.prepare("SELECT COUNT(*) AS count FROM tasks").get().count;

  for (const method of ["POST", "PUT", "DELETE"]) {
    const response = await worker.fetch(new Request("https://bridge.test/v1/dashboard/summary", {
      method,
      headers: { "Cf-Access-Jwt-Assertion": jwt, "content-type": "application/json" },
      body: method === "DELETE" ? undefined : JSON.stringify({ action: "process", payload: { video: "must-not-run.mp4" } }),
    }), env);
    assert.equal(response.status, 404, `${method} must not be supported by dashboard API`);
  }

  const after = sqlite.prepare("SELECT COUNT(*) AS count FROM tasks").get().count;
  assert.equal(after, before, "read-only dashboard requests must not mutate task data");
});

test("Access-protected job lookup returns metadata for one exact process job_id", async (t) => {
  const { sqlite, pair, env } = await setup(t);
  const now = "2026-12-24T00:00:00.000Z";
  sqlite.prepare(`
    INSERT INTO tasks
      (id, action, payload_json, status, created_at, updated_at, attempt_count, max_attempts)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
  `).run(
    "task-job-lookup-01", "process",
    JSON.stringify({ video: "private-source.mov", job_id: "JOB-2026-001", language: "id" }),
    "running", now, now, 1, 3
  );
  const jwt = await token(pair, env);
  const response = await worker.fetch(
    request("/v1/dashboard/jobs/JOB-2026-001", jwt), env
  );
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.job_id, "JOB-2026-001");
  assert.deepEqual(body.task, {
    id: "task-job-lookup-01", action: "process", status: "running",
    created_at: now, updated_at: now, attempt_count: 1, max_attempts: 3,
  });
  assert.equal(JSON.stringify(body).includes("private-source.mov"), false);
  assert.equal(JSON.stringify(body).includes("language"), false);
});

test("job lookup does not match task IDs, other actions, or malformed job IDs", async (t) => {
  const { sqlite, pair, env } = await setup(t);
  const now = "2026-12-24T00:00:00.000Z";
  sqlite.prepare(`
    INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?)
  `).run(
    "task-id-is-not-job-id", "process",
    JSON.stringify({ video: "input.mp4" }), "queued", now, now
  );
  sqlite.prepare(`
    INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?)
  `).run(
    "task-fetch-action", "fetch",
    JSON.stringify({ job_id: "JOB-OTHER-002" }), "queued", now, now
  );
  const jwt = await token(pair, env);
  const byTaskId = await worker.fetch(
    request("/v1/dashboard/jobs/task-id-is-not-job-id", jwt), env
  );
  assert.equal(byTaskId.status, 404);
  const wrongAction = await worker.fetch(
    request("/v1/dashboard/jobs/JOB-OTHER-002", jwt), env
  );
  assert.equal(wrongAction.status, 404);
  const malformed = await worker.fetch(
    request("/v1/dashboard/jobs/bad@id", jwt), env
  );
  assert.equal(malformed.status, 400);
});

test("dashboard API accepts only explicitly allow-listed Cloudflare service-token identities", async (t) => {
  const { pair, env } = await setup(t);
  const allowed = await token(pair, env, {
    email: undefined,
    common_name: "service-client-id-123",
    sub: "",
    type: "app",
  });
  const response = await worker.fetch(request("/v1/dashboard/summary", allowed), env);
  assert.equal(response.status, 200);

  const denied = await token(pair, env, {
    email: undefined,
    common_name: "different-service-client-id",
    sub: "",
    type: "app",
  });
  const deniedResponse = await worker.fetch(request("/v1/dashboard/summary", denied), env);
  assert.equal(deniedResponse.status, 401);
});

test("dashboard API rejects a correctly signed token from the wrong issuer", async (t) => {
  const { pair, env } = await setup(t);
  const jwt = await token(pair, env, { iss: "https://attacker.cloudflareaccess.com" });
  const response = await worker.fetch(request("/v1/dashboard/summary", jwt), env);
  assert.equal(response.status, 401);
});
