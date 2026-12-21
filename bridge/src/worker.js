const json = (data, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "referrer-policy": "no-referrer",
    },
  });

async function authorized(request, env) {
  const header = request.headers.get("Authorization") || "";
  const supplied = header.startsWith("Bearer ") ? header.slice(7) : "";
  const expected = env.BRIDGE_SHARED_SECRET || "";
  if (!supplied || !expected || supplied.length !== expected.length) return false;

  let diff = 0;
  for (let i = 0; i < supplied.length; i++) {
    diff |= supplied.charCodeAt(i) ^ expected.charCodeAt(i);
  }
  return diff === 0;
}

async function readJson(request, maxBytes = Number.POSITIVE_INFINITY) {
  try {
    const declaredLength = Number(request.headers.get("content-length"));
    if (Number.isFinite(declaredLength) && declaredLength > maxBytes) {
      await request.body?.cancel();
      return null;
    }

    if (!request.body) return null;

    const reader = request.body.getReader();
    const chunks = [];
    let totalBytes = 0;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      totalBytes += value.byteLength;
      if (totalBytes > maxBytes) {
        await reader.cancel();
        return null;
      }

      chunks.push(value);
    }

    const bytes = new Uint8Array(totalBytes);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    }

    return JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    return null;
  }
}

async function sha256Hex(value) {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0")).join("");
}

function safeDiagnosticReport(report) {
  const rules = {
    generated_at: (v) => typeof v === "string" && !Number.isNaN(Date.parse(v)),
    device_alias: (v) => typeof v === "string" && /^[A-Za-z0-9._-]{1,40}$/.test(v),
    agent_version: (v) => typeof v === "string" && /^[A-Za-z0-9._+-]{1,40}$/.test(v),
    python_version: (v) => typeof v === "string" && /^[A-Za-z0-9._+-]{1,40}$/.test(v),
    termux_version: (v) => typeof v === "string" && /^[A-Za-z0-9._+-]{1,60}$/.test(v),
    repo_branch: (v) => typeof v === "string" && /^[A-Za-z0-9._/-]{1,100}$/.test(v),
    git_commit: (v) => typeof v === "string" && /^[a-fA-F0-9]{7,64}$/.test(v),
    git_dirty_count: (v) => Number.isInteger(v) && v >= 0 && v <= 100000,
    bridge_health: (v) => typeof v === "boolean",
    drive_remote_reachable: (v) => typeof v === "boolean",
    input_count: (v) => Number.isInteger(v) && v >= 0 && v <= 1000000,
    output_count: (v) => Number.isInteger(v) && v >= 0 && v <= 1000000,
    disk_free_bytes: (v) => Number.isSafeInteger(v) && v >= 0,
    unit_test_status: (v) => ["passed", "failed", "skipped", "not_run"].includes(v),
    syntax_check_status: (v) => ["passed", "failed", "skipped", "not_run"].includes(v)
  };

  if (!report || typeof report !== "object" || Array.isArray(report)) return null;
  for (const [key, value] of Object.entries(report)) {
    if (!rules[key] || !rules[key](value)) return null;
  }
  return report;
}
function taskRow(row) {
  if (!row) return null;
  return {
    id: row.id,
    action: row.action,
    payload: JSON.parse(row.payload_json),
    status: row.status,
    result: row.result_json ? JSON.parse(row.result_json) : null,
    error: row.error_text,
    created_at: row.created_at,
    updated_at: row.updated_at,
  };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method;

    if (method === "GET" && path === "/health") {
      return json({ ok: true, service: "autoclip-bridge" });
    }

    if (method === "GET" && path.startsWith("/v1/diagnostics/")) {
      const id = path.slice("/v1/diagnostics/".length);
      const token = url.searchParams.get("token") || "";
      if (!/^[0-9a-f-]{36}$/i.test(id) || !/^[0-9a-f]{64}$/.test(token)) {
        return json({ ok: false, error: "invalid_or_expired_report" }, 404);
      }

      const tokenHash = await sha256Hex(token);
      const row = await env.DB.prepare(
        "SELECT report_json, expires_at FROM diagnostic_reports WHERE id = ? AND token_hash = ?"
      ).bind(id, tokenHash).first();

      if (!row || Date.parse(row.expires_at) <= Date.now()) {
        return json({ ok: false, error: "invalid_or_expired_report" }, 404);
      }

      return json({
        ok: true,
        report: JSON.parse(row.report_json),
        expires_at: row.expires_at
      });
    }

    if (!(await authorized(request, env))) {
      return json({ ok: false, error: "unauthorized" }, 401);
    }

    if (method === "POST" && path === "/v1/diagnostics") {
      const body = await readJson(request, 20000);
      const report = safeDiagnosticReport(body?.report);
      if (!report) {
        return json({ ok: false, error: "invalid_diagnostic_report" }, 400);
      }

      const reportJson = JSON.stringify(report);
      if (new TextEncoder().encode(reportJson).length > 16000) {
        return json({ ok: false, error: "report_too_large" }, 413);
      }

      const id = crypto.randomUUID();
      const tokenBytes = crypto.getRandomValues(new Uint8Array(32));
      const token = Array.from(tokenBytes)
        .map((b) => b.toString(16).padStart(2, "0")).join("");
      const tokenHash = await sha256Hex(token);
      const now = new Date();
      const createdAt = now.toISOString();
      const expiresAt = new Date(now.getTime() + 24 * 60 * 60 * 1000).toISOString();

      await env.DB.prepare(
        "DELETE FROM diagnostic_reports WHERE expires_at <= ?"
      ).bind(createdAt).run();

      await env.DB.prepare(
        "INSERT INTO diagnostic_reports (id, token_hash, report_json, created_at, expires_at) VALUES (?, ?, ?, ?, ?)"
      ).bind(id, tokenHash, reportJson, createdAt, expiresAt).run();

      return json({
        ok: true,
        report_id: id,
        read_url: url.origin + "/v1/diagnostics/" + id + "?token=" + token,
        expires_at: expiresAt
      }, 201);
    }

    if (method === "POST" && path === "/v1/tasks") {
      const body = await readJson(request);
      const allowed = ["submit", "status", "fetch", "list", "process"];
      if (!body || !allowed.includes(body.action) ||
          typeof body.payload !== "object" || body.payload === null ||
          Array.isArray(body.payload)) {
        return json({ ok: false, error: "invalid_task" }, 400);
      }

      if (body.action === "process") {
        const p = body.payload;
        const keys = ["video", "job_id", "language", "max_clips"];
        if (Object.keys(p).some((key) => !keys.includes(key)) ||
            typeof p.video !== "string" || !p.video.trim() ||
            p.video.includes("://") ||
            (p.job_id !== undefined &&
              (typeof p.job_id !== "string" || !/^[A-Za-z0-9._-]{1,100}$/.test(p.job_id))) ||
            (p.language !== undefined &&
              (typeof p.language !== "string" || !/^[A-Za-z0-9_-]{2,12}$/.test(p.language))) ||
            (p.max_clips !== undefined &&
              (!Number.isInteger(p.max_clips) || p.max_clips < 1 || p.max_clips > 5))) {
          return json({ ok: false, error: "invalid_process_payload" }, 400);
        }
      }

      const id = crypto.randomUUID();
      const now = new Date().toISOString();
      await env.DB.prepare(
        "INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at) VALUES (?, ?, ?, 'queued', ?, ?)"
      ).bind(id, body.action, JSON.stringify(body.payload), now, now).run();

      return json({ ok: true, task: { id, status: "queued" } }, 201);
    }

    if (method === "GET" && path === "/v1/tasks") {
      const limit = Math.min(Math.max(Number(url.searchParams.get("limit")) || 20, 1), 100);
      const result = await env.DB.prepare(
        "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?"
      ).bind(limit).all();
      return json({ ok: true, tasks: (result.results || []).map(taskRow) });
    }

    if (method === "GET" && path.startsWith("/v1/tasks/")) {
      const id = path.slice("/v1/tasks/".length);
      if (!id || id.includes("/")) return json({ ok: false, error: "invalid_id" }, 400);
      const row = await env.DB.prepare("SELECT * FROM tasks WHERE id = ?").bind(id).first();
      return row ? json({ ok: true, task: taskRow(row) })
        : json({ ok: false, error: "not_found" }, 404);
    }

    if (method === "POST" && path === "/v1/agent/poll") {
      const now = new Date().toISOString();
      const claimed = await env.DB.prepare(`
        UPDATE tasks
        SET status = 'running', updated_at = ?
        WHERE id = (
          SELECT id FROM tasks
          WHERE status = 'queued'
          ORDER BY created_at ASC
          LIMIT 1
        )
        AND status = 'queued'
        RETURNING *
      `).bind(now).first();

      return json({ ok: true, task: taskRow(claimed) });
    }

    if (method === "POST" && path.startsWith("/v1/agent/tasks/") && path.endsWith("/result")) {
      const id = path.slice("/v1/agent/tasks/".length, -"/result".length);
      if (!id || id.includes("/")) return json({ ok: false, error: "invalid_id" }, 400);

      const body = await readJson(request);
      if (!body || !["succeeded", "failed"].includes(body.status)) {
        return json({ ok: false, error: "invalid_result" }, 400);
      }

      const now = new Date().toISOString();
      const resultJson = body.status === "succeeded" ? JSON.stringify(body.result ?? null) : null;
      const errorText = body.status === "failed" ? String(body.error || "task_failed").slice(0, 2000) : null;

      const updated = await env.DB.prepare(`
        UPDATE tasks
        SET status = ?, result_json = ?, error_text = ?, updated_at = ?
        WHERE id = ? AND status = 'running'
        RETURNING id, status
      `).bind(body.status, resultJson, errorText, now, id).first();

      return updated ? json({ ok: true, task: updated })
        : json({ ok: false, error: "task_not_running_or_not_found" }, 409);
    }

    return json({ ok: false, error: "not_found" }, 404);
  },
};
