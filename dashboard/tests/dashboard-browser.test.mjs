import test, { before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { chromium } from "playwright";

const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
let server;
let browser;
let baseUrl;

before(async () => {
  server = createServer((_request, response) => {
    response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    response.end(html);
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  baseUrl = `http://127.0.0.1:${server.address().port}/`;
  browser = await chromium.launch({ headless: true });
});

after(async () => {
  await browser?.close();
  await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
});

async function openDashboard(handler) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.route("**/v1/dashboard/summary", handler);
  await page.goto(baseUrl);
  return { context, page };
}

const summary = (overrides = {}) => ({
  summary: { total: 0, queued: 0, running: 0, succeeded: 0, failed: 0, ...overrides },
  recent_tasks: []
});

test("live dashboard renders valid summary and safely displays task text", async () => {
  const payload = summary({ total: 1, succeeded: 1 });
  payload.recent_tasks = [{
    id: '<img src=x onerror="window.__xss=1">',
    action: "clip",
    status: "succeeded",
    updated_at: "2026-12-23T10:00:00Z",
    attempt_count: 1,
    max_attempts: 3
  }];
  const { context, page } = await openDashboard((route) => route.fulfill({
    status: 200, contentType: "application/json", body: JSON.stringify(payload)
  }));
  try {
    await page.getByText("LIVE / READ-ONLY").waitFor();
    assert.equal(await page.locator("#metric-total").textContent(), "1");
    assert.equal(await page.locator("#recent-jobs tr").count(), 1);
    assert.match(await page.locator("#recent-jobs").textContent(), /<img src=x/);
    assert.equal(await page.locator("#recent-jobs img").count(), 0);
    assert.equal(await page.evaluate(() => window.__xss), undefined);
    assert.match(await page.locator("#recent-jobs").textContent(), /1\/3/);
  } finally {
    await context.close();
  }
});

test("live dashboard handles an empty queue with zero metrics", async () => {
  const { context, page } = await openDashboard((route) => route.fulfill({
    status: 200, contentType: "application/json", body: JSON.stringify(summary())
  }));
  try {
    await page.getByText("LIVE / READ-ONLY").waitFor();
    assert.equal(await page.locator("#metric-total").textContent(), "0");
    assert.equal(await page.locator("#recent-jobs tr").count(), 1);
    assert.match(await page.locator("#recent-jobs").textContent(), /Belum ada job/);
  } finally {
    await context.close();
  }
});

for (const status of [401, 503]) {
  test(`API HTTP ${status} returns to clearly labelled preview mode`, async () => {
    const { context, page } = await openDashboard((route) => route.fulfill({
      status, contentType: "application/json", body: JSON.stringify({ error: "unavailable" })
    }));
    try {
      await page.getByText("PREVIEW MODE").waitFor();
      assert.match(await page.locator("#data-message").textContent(), /data simulasi/i);
      assert.match(await page.locator("#data-message").textContent(), /bukan status job sebenarnya/i);
      assert.equal(await page.locator("#refresh").isDisabled(), false);
    } finally {
      await context.close();
    }
  });
}

test("invalid live payload falls back to preview without leaving stale metrics", async () => {
  let requestCount = 0;
  const { context, page } = await openDashboard((route) => {
    requestCount += 1;
    const body = requestCount === 1
      ? JSON.stringify(summary({ total: 99 }))
      : JSON.stringify({ summary: { total: "99" }, recent_tasks: [] });
    return route.fulfill({ status: 200, contentType: "application/json", body });
  });
  try {
    await page.getByText("LIVE / READ-ONLY").waitFor();
    await page.locator("#refresh").click();
    await page.getByText("PREVIEW MODE").waitFor();
    assert.notEqual(await page.locator("#metric-total").textContent(), "99");
    assert.match(await page.locator("#data-message").textContent(), /data simulasi/i);
  } finally {
    await context.close();
  }
});
