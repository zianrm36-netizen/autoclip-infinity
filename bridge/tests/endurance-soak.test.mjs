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

  bind(...values) {
    return new Statement(this.db, this.sql, values);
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

async function claimWave(call, taskIds, wave, attempt) {
  const responses = await Promise.all(taskIds.map((_, index) =>
    call("/v1/agent/poll", {
      agent_id: `soak-wave-${wave}-attempt-${attempt}-agent-${index}`,
      actions: ["process"],
    })
  ));

  for (const response of responses) assert.equal(response.status, 200);
  const tasks = responses.map((response) => response.body.task).filter(Boolean);
  assert.equal(tasks.length, taskIds.length, "every task in the wave must be claimed");
  assert.equal(new Set(tasks.map((task) => task.id)).size, taskIds.length);
  assert.equal(new Set(tasks.map((task) => task.lease_token)).size, taskIds.length);
  assert.deepEqual(tasks.map((task) => task.id).sort(), [...taskIds].sort());
  for (const task of tasks) assert.equal(task.attempt_count, attempt);
  return tasks;
}

test("soak: sustained task churn across five waves preserves queue, retry, and lease invariants", async (t) => {
  const { sqlite, call } = await setup(t);
  const waves = 5;
  const tasksPerWave = 40;
  const retryPerWave = 20;
  const allTaskIds = [];
  const staleLeases = [];
  let totalRetryEvents = 0;

  for (let wave = 1; wave <= waves; wave += 1) {
    const taskIds = [];

    for (let index = 0; index < tasksPerWave; index += 1) {
      const created = await call("/v1/tasks", {
        action: "process",
        payload: {
          video: `soak-wave-${wave}-${index}.mp4`,
          job_id: `soak-wave-${wave}-job-${index}`,
        },
      });
      assert.equal(created.status, 201);
      taskIds.push(created.body.task.id);
      allTaskIds.push(created.body.task.id);
    }

    const firstAttempt = await claimWave(call, taskIds, wave, 1);
    const immediateSuccesses = firstAttempt.slice(retryPerWave);
    const transientFailures = firstAttempt.slice(0, retryPerWave);

    const firstResults = await Promise.all([
      ...immediateSuccesses.map((task) =>
        call(`/v1/agent/tasks/${task.id}/result`, {
          status: "succeeded",
          result: { simulated: true, wave, attempt: 1 },
          lease_token: task.lease_token,
        })
      ),
      ...transientFailures.map((task) =>
        call(`/v1/agent/tasks/${task.id}/result`, {
          status: "failed",
          retryable: true,
          error: "simulated transient soak failure",
          lease_token: task.lease_token,
        })
      ),
    ]);

    for (let index = 0; index < firstResults.length; index += 1) {
      const response = firstResults[index];
      assert.equal(response.status, 200);
      if (index < immediateSuccesses.length) {
        assert.equal(response.body.task.status, "succeeded");
      } else {
        assert.equal(response.body.task.status, "queued");
        assert.equal(response.body.retry_scheduled, true);
      }
    }

    staleLeases.push(...transientFailures);
    totalRetryEvents += retryPerWave;

    const retryRows = sqlite.prepare(
      "SELECT id, status, attempt_count, lease_owner, lease_token, next_retry_at FROM tasks WHERE id IN (" +
      taskIds.slice(0, retryPerWave).map(() => "?").join(",") + ")"
    ).all(...taskIds.slice(0, retryPerWave));
    assert.equal(retryRows.length, retryPerWave);
    for (const row of retryRows) {
      assert.equal(row.status, "queued");
      assert.equal(row.attempt_count, 1);
      assert.equal(row.lease_owner, null);
      assert.equal(row.lease_token, null);
      assert.ok(Date.parse(row.next_retry_at) > Date.now());
    }

    // Make only this wave's scheduled retries due; later waves remain isolated.
    sqlite.prepare(
      "UPDATE tasks SET next_retry_at = ? WHERE id IN (" +
      taskIds.slice(0, retryPerWave).map(() => "?").join(",") + ")"
    ).run(new Date(Date.now() - 1000).toISOString(), ...taskIds.slice(0, retryPerWave));

    const secondAttempt = await claimWave(
      call,
      taskIds.slice(0, retryPerWave),
      wave,
      2,
    );
    const secondResults = await Promise.all(secondAttempt.map((task) =>
      call(`/v1/agent/tasks/${task.id}/result`, {
        status: "succeeded",
        result: { simulated: true, wave, attempt: 2 },
        lease_token: task.lease_token,
      })
    ));

    for (const response of secondResults) {
      assert.equal(response.status, 200);
      assert.equal(response.body.task.status, "succeeded");
    }

    // A completed wave must leave no active leases or non-terminal tasks behind.
    const waveRows = sqlite.prepare(
      "SELECT status, attempt_count, lease_owner, lease_token FROM tasks WHERE id IN (" +
      taskIds.map(() => "?").join(",") + ")"
    ).all(...taskIds);
    assert.equal(waveRows.length, tasksPerWave);
    assert.equal(waveRows.filter((row) => row.status === "succeeded").length, tasksPerWave);
    assert.equal(waveRows.filter((row) => row.lease_token !== null).length, 0);
    assert.equal(waveRows.filter((row) => row.lease_owner !== null).length, 0);
    assert.equal(waveRows.filter((row) => row.attempt_count === 1).length, tasksPerWave - retryPerWave);
    assert.equal(waveRows.filter((row) => row.attempt_count === 2).length, retryPerWave);

    const eventCount = sqlite.prepare(
      "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE event = 'retry_scheduled'"
    ).get().total;
    assert.equal(eventCount, totalRetryEvents);
  }

  // Every stale attempt-1 report must be fenced off after its retry completed.
  const staleResponses = await Promise.all(staleLeases.map((task) =>
    call(`/v1/agent/tasks/${task.id}/result`, {
      status: "succeeded",
      result: { stale: true },
      lease_token: task.lease_token,
    })
  ));
  for (const response of staleResponses) {
    assert.equal(response.status, 409);
    assert.equal(response.body.error, "lease_invalid_or_expired");
  }

  const totals = sqlite.prepare(
    "SELECT status, COUNT(*) AS total FROM tasks GROUP BY status ORDER BY status"
  ).all().map((row) => ({ status: row.status, total: row.total }));
  assert.deepEqual(totals, [{ status: "succeeded", total: waves * tasksPerWave }]);

  const retryLogs = sqlite.prepare(
    "SELECT COUNT(*) AS total FROM task_recovery_logs WHERE event = 'retry_scheduled'"
  ).get().total;
  assert.equal(retryLogs, waves * retryPerWave);
  assert.equal(
    sqlite.prepare("SELECT COUNT(*) AS total FROM tasks WHERE lease_token IS NOT NULL").get().total,
    0,
  );
  assert.equal(new Set(allTaskIds).size, waves * tasksPerWave);
});
