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

const BODY_TOO_LARGE = Symbol("body_too_large");
const MAX_TASK_BODY_BYTES = 16 * 1024;

async function readJson(request, maxBytes = Number.POSITIVE_INFINITY) {
  try {
    const declaredLength = Number(request.headers.get("content-length"));
    if (Number.isFinite(declaredLength) && declaredLength > maxBytes) {
      await request.body?.cancel();
      return BODY_TOO_LARGE;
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
        return BODY_TOO_LARGE;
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
function taskRow(row, includeLeaseToken = false) {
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
    attempt_count: row.attempt_count ?? 0,
    max_attempts: row.max_attempts ?? 3,
    ...(includeLeaseToken ? {
      lease_owner: row.lease_owner ?? null,
      lease_token: row.lease_token ?? null,
      lease_until: row.lease_until ?? null,
      heartbeat_at: row.heartbeat_at ?? null,
    } : {}),
  };
}

function taskSummary(row) {
  if (!row) return null;
  return {
    id: row.id,
    action: row.action,
    status: row.status,
    created_at: row.created_at,
    updated_at: row.updated_at,
    attempt_count: row.attempt_count ?? 0,
    max_attempts: row.max_attempts ?? 3,
  };
}


const accessJwksCache = new Map();
const ACCESS_JWKS_TTL_MS = 10 * 60 * 1000;

function dashboardAccessConfig(env) {
  const rawDomain = String(env.CF_ACCESS_TEAM_DOMAIN || "").trim().replace(/\/+$/, "");
  const teamDomain = rawDomain.startsWith("https://") ? rawDomain : `https://${rawDomain}`;
  const audience = String(env.CF_ACCESS_AUD || "").trim();
  const allowedEmails = String(env.CF_ACCESS_ALLOWED_EMAILS || "")
    .split(",").map((value) => value.trim().toLowerCase()).filter(Boolean);
  const allowedServiceTokenIds = String(env.CF_ACCESS_ALLOWED_SERVICE_TOKEN_IDS || "")
    .split(",").map((value) => value.trim()).filter(Boolean);

  let parsed;
  try {
    parsed = new URL(teamDomain);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || parsed.pathname !== "/" ||
      parsed.search || parsed.hash || !audience || (!allowedEmails.length && !allowedServiceTokenIds.length)) return null;
  return { issuer: teamDomain, jwksUrl: teamDomain + "/cdn-cgi/access/certs", audience, allowedEmails, allowedServiceTokenIds };
}

function decodeBase64Url(value) {
  if (typeof value !== "string" || !/^[A-Za-z0-9_-]+$/.test(value)) throw new Error("invalid_base64url");
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - normalized.length % 4) % 4);
  const binary = atob(padded);
  return Uint8Array.from(binary, (character) => character.charCodeAt(0));
}

function decodeJwtJson(value) {
  return JSON.parse(new TextDecoder().decode(decodeBase64Url(value)));
}

async function getAccessJwks(config) {
  const cached = accessJwksCache.get(config.jwksUrl);
  if (cached && Date.now() - cached.fetchedAt < ACCESS_JWKS_TTL_MS) return cached.keys;

  const response = await fetch(config.jwksUrl, {
    method: "GET",
    headers: { Accept: "application/json" },
    redirect: "error",
  });
  if (!response.ok) throw new Error("access_jwks_unavailable");
  const body = await response.json();
  if (!Array.isArray(body?.keys) || body.keys.length > 20) throw new Error("access_jwks_invalid");
  accessJwksCache.set(config.jwksUrl, { keys: body.keys, fetchedAt: Date.now() });
  return body.keys;
}

async function verifyDashboardAccess(request, env) {
  const config = dashboardAccessConfig(env);
  if (!config) return { configured: false, valid: false };

  const token = request.headers.get("Cf-Access-Jwt-Assertion") || "";
  const parts = token.split(".");
  if (parts.length !== 3 || token.length > 12000) return { configured: true, valid: false };

  try {
    const header = decodeJwtJson(parts[0]);
    const claims = decodeJwtJson(parts[1]);
    if (header?.alg !== "RS256" || typeof header.kid !== "string" ||
        header.kid.length > 200 || claims?.iss !== config.issuer ||
        !Number.isFinite(claims.exp) || claims.exp <= Math.floor(Date.now() / 1000) ||
        (claims.nbf !== undefined && (!Number.isFinite(claims.nbf) || claims.nbf > Math.floor(Date.now() / 1000)))) {
      return { configured: true, valid: false };
    }

    const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
    const emailAllowed = typeof claims.email === "string" &&
      config.allowedEmails.includes(claims.email.trim().toLowerCase());
    const serviceTokenAllowed = claims.type === "app" && claims.sub === "" &&
      typeof claims.common_name === "string" &&
      config.allowedServiceTokenIds.includes(claims.common_name);
    if (!audiences.includes(config.audience) || (!emailAllowed && !serviceTokenAllowed)) {
      return { configured: true, valid: false };
    }

    const keys = await getAccessJwks(config);
    const jwk = keys.find((key) => key.kid === header.kid && key.kty === "RSA" &&
      (!key.alg || key.alg === "RS256") && (!key.use || key.use === "sig"));
    if (!jwk) return { configured: true, valid: false };

    const publicKey = await crypto.subtle.importKey(
      "jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]
    );
    const signed = new TextEncoder().encode(parts[0] + "." + parts[1]);
    const signature = decodeBase64Url(parts[2]);
    const valid = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", publicKey, signature, signed);
    return { configured: true, valid };
  } catch {
    return { configured: true, valid: false };
  }
}

async function recoverExpiredTasks(env, nowIso) {
  const expired = await env.DB.prepare(`
    SELECT id, attempt_count, max_attempts, lease_owner, lease_token
    FROM tasks
    WHERE status = 'running' AND (lease_until IS NULL OR lease_until <= ?)
    ORDER BY lease_until ASC
    LIMIT 25
  `).bind(nowIso).all();

  const rows = expired.results || [];
  if (!rows.length) return 0;

  const statements = [];

  for (const row of rows) {
    const exhausted = row.attempt_count >= row.max_attempts;
    const exponent = Math.min(Math.max(row.attempt_count - 1, 0), 7);
    const delay = Math.min(30 * (2 ** exponent), 3600);
    const retryAt = new Date(Date.parse(nowIso) + delay * 1000).toISOString();

    const event = exhausted ? "retry_exhausted" : "retry_scheduled";
    const errorText = exhausted
      ? "lease_expired_max_attempts_exhausted"
      : "lease_expired_retry_scheduled";

    const predicate = `
      FROM tasks
      WHERE id = ? AND status = 'running'
        AND lease_token IS ? AND (lease_until IS NULL OR lease_until <= ?)
    `;

    statements.push(env.DB.prepare(`
      INSERT INTO task_recovery_logs
        (id, task_id, event, attempt_count, lease_owner, created_at)
      SELECT ?, id, 'lease_expired', attempt_count, lease_owner, ?
      ${predicate}
    `).bind(
      crypto.randomUUID(), nowIso,
      row.id, row.lease_token, nowIso
    ));

    statements.push(env.DB.prepare(`
      INSERT INTO task_recovery_logs
        (id, task_id, event, attempt_count, lease_owner, created_at)
      SELECT ?, id, ?, attempt_count, lease_owner, ?
      ${predicate}
    `).bind(
      crypto.randomUUID(), event, nowIso,
      row.id, row.lease_token, nowIso
    ));

    statements.push(env.DB.prepare(exhausted ? `
      UPDATE tasks
      SET status = 'failed', error_text = ?, updated_at = ?,
          lease_owner = NULL, lease_token = NULL,
          lease_until = NULL, heartbeat_at = NULL,
          next_retry_at = NULL
      WHERE id = ? AND status = 'running'
        AND lease_token IS ? AND (lease_until IS NULL OR lease_until <= ?)
    ` : `
      UPDATE tasks
      SET status = 'queued', error_text = ?, updated_at = ?,
          lease_owner = NULL, lease_token = NULL,
          lease_until = NULL, heartbeat_at = NULL,
          next_retry_at = ?
      WHERE id = ? AND status = 'running'
        AND lease_token IS ? AND (lease_until IS NULL OR lease_until <= ?)
    `).bind(...(exhausted
      ? [errorText, nowIso, row.id, row.lease_token, nowIso]
      : [errorText, nowIso, retryAt, row.id, row.lease_token, nowIso]
    )));
  }

  await env.DB.batch(statements);
  return rows.length;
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

    if (path.startsWith("/v1/dashboard/")) {
      const access = await verifyDashboardAccess(request, env);
      if (!access.configured) {
        return json({ ok: false, error: "dashboard_auth_not_configured" }, 503);
      }
      if (!access.valid) {
        return json({ ok: false, error: "unauthorized" }, 401);
      }

      if (method === "GET" && path === "/v1/dashboard/summary") {
        const statusRows = await env.DB.prepare(
          "SELECT status, COUNT(*) AS count FROM tasks GROUP BY status"
        ).all();
        const counts = { queued: 0, running: 0, succeeded: 0, failed: 0 };
        for (const row of statusRows.results || []) {
          if (Object.hasOwn(counts, row.status)) counts[row.status] = row.count;
        }
        const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
        const recent = await env.DB.prepare(
          "SELECT * FROM tasks ORDER BY created_at DESC LIMIT 10"
        ).all();
        return json({
          ok: true,
          summary: { total, ...counts },
          recent_tasks: (recent.results || []).map(taskSummary),
        });
      }

      if (method === "GET" && path === "/v1/dashboard/tasks") {
        const rawLimit = url.searchParams.get("limit");
        const parsedLimit = rawLimit === null || rawLimit.trim() === "" ? 20 : Number(rawLimit);
        const limit = Number.isFinite(parsedLimit)
          ? Math.min(Math.max(Math.trunc(parsedLimit), 1), 100)
          : 20;
        const result = await env.DB.prepare(
          "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?"
        ).bind(limit).all();
        return json({ ok: true, tasks: (result.results || []).map(taskSummary) });
      }

      if (method === "GET" && path.startsWith("/v1/dashboard/jobs/")) {
        const jobId = path.slice("/v1/dashboard/jobs/".length);
        if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(jobId)) {
          return json({ ok: false, error: "invalid_job_id" }, 400);
        }
        const row = await env.DB.prepare(`
          SELECT * FROM tasks
          WHERE action = 'process'
            AND json_valid(payload_json)
            AND json_extract(payload_json, '$.job_id') = ?
          LIMIT 1
        `).bind(jobId).first();
        return row
          ? json({ ok: true, job_id: jobId, task: taskSummary(row) })
          : json({ ok: false, error: "not_found" }, 404);
      }

      if (method === "GET" && path.startsWith("/v1/dashboard/tasks/")) {
        const id = path.slice("/v1/dashboard/tasks/".length);
        if (!id || id.includes("/")) return json({ ok: false, error: "invalid_id" }, 400);
        const row = await env.DB.prepare("SELECT * FROM tasks WHERE id = ?").bind(id).first();
        return row ? json({ ok: true, task: taskSummary(row) })
          : json({ ok: false, error: "not_found" }, 404);
      }

      return json({ ok: false, error: "not_found" }, 404);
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
      const body = await readJson(request, MAX_TASK_BODY_BYTES);
      if (body === BODY_TOO_LARGE) {
        return json({ ok: false, error: "task_payload_too_large" }, 413);
      }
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
            p.video === "." || p.video === ".." ||
            p.video.includes("/") || p.video.includes("\\") ||
            p.video.includes("://") ||
            (p.job_id !== undefined &&
              (typeof p.job_id !== "string" || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(p.job_id))) ||
            (p.language !== undefined &&
              (typeof p.language !== "string" || !/^[A-Za-z0-9_-]{2,12}$/.test(p.language))) ||
            (p.max_clips !== undefined &&
              (!Number.isInteger(p.max_clips) || p.max_clips < 1 || p.max_clips > 5))) {
          return json({ ok: false, error: "invalid_process_payload" }, 400);
        }
      }

      const id = crypto.randomUUID();
      const now = new Date().toISOString();
      try {
        await env.DB.prepare(
          "INSERT INTO tasks (id, action, payload_json, status, created_at, updated_at) VALUES (?, ?, ?, 'queued', ?, ?)"
        ).bind(id, body.action, JSON.stringify(body.payload), now, now).run();
      } catch (error) {
        // The unique partial index is the atomic guard. This lookup only turns
        // its constraint failure into a stable client response.
        if (body.action === "process" && typeof body.payload.job_id === "string") {
          const existing = await env.DB.prepare(`
            SELECT id FROM tasks
            WHERE action = 'process'
              AND json_extract(payload_json, '$.job_id') = ?
            LIMIT 1
          `).bind(body.payload.job_id).first();
          if (existing) {
            return json({
              ok: false,
              error: "duplicate_process_job_id",
              message: "job_id has already been used by another process task",
            }, 409);
          }
        }
        throw error;
      }

      return json({ ok: true, task: { id, status: "queued" } }, 201);
    }

    if (method === "GET" && path === "/v1/tasks") {
      const rawLimit = url.searchParams.get("limit");
      const parsedLimit = rawLimit === null || rawLimit.trim() === "" ? 20 : Number(rawLimit);
      const limit = Number.isFinite(parsedLimit)
        ? Math.min(Math.max(Math.trunc(parsedLimit), 1), 100)
        : 20;
      const result = await env.DB.prepare(
        "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?"
      ).bind(limit).all();
      return json({ ok: true, tasks: (result.results || []).map(taskSummary) });
    }

    if (method === "GET" && path.startsWith("/v1/tasks/")) {
      const id = path.slice("/v1/tasks/".length);
      if (!id || id.includes("/")) return json({ ok: false, error: "invalid_id" }, 400);
      const row = await env.DB.prepare("SELECT * FROM tasks WHERE id = ?").bind(id).first();
      return row ? json({ ok: true, task: taskSummary(row) })
        : json({ ok: false, error: "not_found" }, 404);
    }

    if (method === "POST" && path === "/v1/agent/poll") {
      const body = await readJson(request, 4000);
      const agentId = body?.agent_id;
      const allowedActions = ["submit", "status", "fetch", "list", "process"];
      const requestedActions = body?.actions;
      const requestedTaskId = body?.task_id;

      if (typeof agentId !== "string" || !/^[A-Za-z0-9._-]{1,64}$/.test(agentId)) {
        return json({ ok: false, error: "invalid_agent_id" }, 400);
      }

      if (requestedTaskId !== undefined &&
          (typeof requestedTaskId !== "string" ||
           !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(requestedTaskId))) {
        return json({ ok: false, error: "invalid_agent_task_id" }, 400);
      }

      if (requestedActions !== undefined &&
          (!Array.isArray(requestedActions) ||
           requestedActions.length < 1 ||
           requestedActions.length > allowedActions.length ||
           new Set(requestedActions).size !== requestedActions.length ||
           requestedActions.some((action) => !allowedActions.includes(action)))) {
        return json({ ok: false, error: "invalid_agent_actions" }, 400);
      }

      const now = new Date();
      const nowIso = now.toISOString();
      await recoverExpiredTasks(env, nowIso);
      const leaseUntil = new Date(now.getTime() + 5 * 60 * 1000).toISOString();
      const leaseToken = crypto.randomUUID();

      const actionFilterSql = requestedActions
        ? `AND action IN (${requestedActions.map(() => "?").join(", ")})`
        : "";
      const taskIdFilterSql = requestedTaskId ? "AND id = ?" : "";
      const claimed = await env.DB.prepare(`
        UPDATE tasks
        SET status = 'running',
            attempt_count = attempt_count + 1,
            lease_owner = ?,
            lease_token = ?,
            lease_until = ?,
            heartbeat_at = ?,
            next_retry_at = NULL,
            updated_at = ?
        WHERE id = (
          SELECT id FROM tasks
          WHERE status = 'queued'
            AND attempt_count < max_attempts
            AND (next_retry_at IS NULL OR next_retry_at <= ?)
            ${taskIdFilterSql}
            ${actionFilterSql}
          ORDER BY created_at ASC
          LIMIT 1
        )
        AND status = 'queued'
        RETURNING *
      `).bind(
        agentId, leaseToken, leaseUntil, nowIso, nowIso, nowIso,
        ...(requestedTaskId ? [requestedTaskId] : []),
        ...(requestedActions || [])
      ).first();

      return json({ ok: true, task: taskRow(claimed, true) });
    }

    if (method === "POST" && path.startsWith("/v1/agent/tasks/") && path.endsWith("/heartbeat")) {
      const id = path.slice("/v1/agent/tasks/".length, -"/heartbeat".length);
      if (!id || id.includes("/")) return json({ ok: false, error: "invalid_id" }, 400);

      const body = await readJson(request, 4000);
      if (typeof body?.lease_token !== "string" || !/^[0-9a-f-]{36}$/i.test(body.lease_token)) {
        return json({ ok: false, error: "lease_invalid_or_expired" }, 409);
      }

      const now = new Date();
      const nowIso = now.toISOString();
      const leaseUntil = new Date(now.getTime() + 5 * 60 * 1000).toISOString();

      const renewed = await env.DB.prepare(`
        UPDATE tasks
        SET lease_until = ?, heartbeat_at = ?, updated_at = ?
        WHERE id = ?
          AND status = 'running'
          AND lease_token = ?
          AND lease_until > ?
        RETURNING id, status, lease_until
      `).bind(leaseUntil, nowIso, nowIso, id, body.lease_token, nowIso).first();

      return renewed
        ? json({ ok: true, task: renewed })
        : json({ ok: false, error: "lease_invalid_or_expired" }, 409);
    }

    if (method === "POST" && path.startsWith("/v1/agent/tasks/") && path.endsWith("/result")) {
      const id = path.slice("/v1/agent/tasks/".length, -"/result".length);
      if (!id || id.includes("/")) return json({ ok: false, error: "invalid_id" }, 400);

      const body = await readJson(request, 12000);
      if (!body || !["succeeded", "failed"].includes(body.status)) {
        return json({ ok: false, error: "invalid_result" }, 400);
      }

      if (typeof body.lease_token !== "string" || !/^[0-9a-f-]{36}$/i.test(body.lease_token)) {
        return json({ ok: false, error: "lease_invalid_or_expired" }, 409);
      }

      const now = new Date().toISOString();
      const resultJson = body.status === "succeeded" ? JSON.stringify(body.result ?? null) : null;
      const errorText = body.status === "failed" ? String(body.error || "task_failed").slice(0, 2000) : null;
      if (body.retryable !== undefined && typeof body.retryable !== "boolean") {
        return json({ ok: false, error: "invalid_retryable_flag" }, 400);
      }

      // Only an explicit retryable failure is requeued. The lease token and
      // unexpired-lease predicates remain the fencing guard for this transition.
      const current = body.status === "failed" && body.retryable === true
        ? await env.DB.prepare(`
            SELECT attempt_count, max_attempts, lease_owner FROM tasks
            WHERE id = ? AND status = 'running'
              AND lease_token = ? AND lease_until > ?
          `).bind(id, body.lease_token, now).first()
        : null;
      const shouldRetry = Boolean(
        current && current.attempt_count < current.max_attempts
      );
      const exhaustedRetry = Boolean(
        current && current.attempt_count >= current.max_attempts
      );
      const exponent = Math.min(Math.max((current?.attempt_count || 1) - 1, 0), 7);
      const retryAt = shouldRetry
        ? new Date(Date.parse(now) + Math.min(30 * (2 ** exponent), 3600) * 1000).toISOString()
        : null;
      const nextStatus = shouldRetry ? "queued" : body.status;

      const statements = [env.DB.prepare(`
        UPDATE tasks
        SET status = ?, result_json = ?, error_text = ?, updated_at = ?,
            next_retry_at = ?,
            lease_owner = NULL, lease_token = NULL, lease_until = NULL,
            heartbeat_at = NULL
        WHERE id = ?
          AND status = 'running'
          AND lease_token = ?
          AND lease_until > ?
      `).bind(nextStatus, resultJson, errorText, now, retryAt, id, body.lease_token, now)];

      if (current) {
        const event = exhaustedRetry ? "retry_exhausted" : "retry_scheduled";
        statements.push(env.DB.prepare(`
          INSERT INTO task_recovery_logs
            (id, task_id, event, attempt_count, lease_owner, created_at)
          SELECT ?, id, ?, ?, ?, ?
          FROM tasks
          WHERE id = ? AND updated_at = ? AND status = ? AND lease_token IS NULL
            AND changes() > 0
        `).bind(
          crypto.randomUUID(), event, current.attempt_count,
          current.lease_owner, now, id, now, nextStatus
        ));
      }

      // D1 batches run transactionally, so a new poll cannot claim the
      // requeued task between the state transition and its recovery log.
      const batchResults = await env.DB.batch(statements);
      const changed = batchResults[0]?.meta?.changes ?? batchResults[0]?.changes ?? 0;
      if (!changed) {
        return json({ ok: false, error: "lease_invalid_or_expired" }, 409);
      }

      return json({
        ok: true,
        task: { id, status: nextStatus, next_retry_at: retryAt },
        ...(shouldRetry ? { retry_scheduled: true } : {}),
      });
    }

    return json({ ok: false, error: "not_found" }, 404);
  },
};
