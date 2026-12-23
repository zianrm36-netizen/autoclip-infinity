import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const html = await readFile(resolve(here, "../index.html"), "utf8");

test("dashboard declares Indonesian document and mobile viewport", () => {
  assert.match(html, /<html lang="id">/);
  assert.match(html, /name="viewport"[^>]*width=device-width/);
});

test("preview data is clearly disclosed as simulated", () => {
  assert.match(html, /PREVIEW MODE/);
  assert.match(html, /data simulasi/i);
  assert.match(html, /bukan data live/i);
});

test("dangerous or backend actions remain disabled in preview", () => {
  const disabledButtons = html.match(/<button[^>]*disabled[^>]*>/g) ?? [];
  assert.ok(disabledButtons.length >= 3, "expected all preview actions to remain disabled");
  assert.doesNotMatch(html, /BRIDGE_SHARED_SECRET|localStorage|sessionStorage/);
  assert.doesNotMatch(html, /XMLHttpRequest/);
});

test("dashboard includes responsive breakpoints and accessible navigation", () => {
  assert.match(html, /@media\s*\(max-width:\s*900px\)/);
  assert.match(html, /@media\s*\(max-width:\s*520px\)/);
  assert.match(html, /aria-label="Navigasi utama"/);
  assert.match(html, /role="status"/);
});

test("dashboard only reads the same-origin authenticated summary endpoint", () => {
  assert.ok(html.includes('fetch("/v1/dashboard/summary"'));
  assert.ok(html.includes('method: "GET"'));
  assert.ok(html.includes('credentials: "same-origin"'));
  assert.ok(html.includes('cache: "no-store"'));
  assert.ok(!html.includes('method: "POST"'));
  assert.ok(!html.includes(".delete("));
  assert.ok(!html.includes(".put("));
});

test("dashboard lays out all five summary metrics in one desktop row", () => {
  assert.ok(html.includes("grid-template-columns:repeat(5,minmax(0,1fr))"));
});

test("dashboard displays running count and labels API action accurately", () => {
  assert.ok(html.includes('id="metric-running"'));
  assert.ok(html.includes('<th>AKSI</th>'));
  assert.ok(html.includes('byId("metric-running").textContent = String(summary.running)'));
});

test("dashboard binds the recent jobs table body before rendering", () => {
  assert.ok(html.includes('<tbody id="recent-jobs">'));
});

test("dashboard renders API values as text and keeps preview fallback on failure", () => {
  assert.ok(html.includes("td.textContent = value"));
  assert.ok(html.includes("replaceChildren()"));
  assert.ok(html.includes('setMode("preview"'));
  assert.ok(html.includes('setMode("live"'));
});


test("dashboard displays retry attempts from the Bridge task summary", () => {
  assert.ok(html.includes("<th>PERCOBAAN</th>"));
  assert.ok(html.includes('Number.isInteger(task.attempt_count)'));
  assert.ok(html.includes('Number.isInteger(task.max_attempts)'));
  assert.ok(html.includes('attempts.textContent = attemptCount + "/" + maxAttempts'));
  assert.ok(html.includes("cell.colSpan = 5"));
});


test("dashboard restores every preview metric when the live API fails", () => {
  assert.ok(html.includes("const previewMetrics = {"));
  assert.ok(html.includes("function resetPreview()"));
  for (const id of ["total", "succeeded", "queued", "running", "failed"]) {
    assert.ok(html.includes(`byId("metric-${id}").textContent = previewMetrics.${id}`));
  }
  assert.ok(html.includes("resetPreview();"));
});
