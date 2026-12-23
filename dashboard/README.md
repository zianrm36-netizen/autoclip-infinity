# AUTOCLIP INFINITY Web Dashboard

Responsive, dependency-free dashboard for the cloud-operated AUTOCLIP INFINITY project.

## Current state

- Mobile-first overview with queue metrics and recent task rows.
- Preview mode uses clearly labeled sample data.
- Read-only live integration calls the same-origin `GET /v1/dashboard/summary` endpoint.
- Live requests use same-origin browser credentials, disable caching, and do not send Bridge shared secrets.
- The UI renders API values as text and displays retry attempt counts.
- If the Bridge or Cloudflare Access session is unavailable, the dashboard restores all preview metrics and sample rows.
- No job submission, queue mutation, Drive access, deletion, overwrite, or workflow dispatch is exposed by the dashboard.
- No Termux or phone-side process is required.

## API dependency

The live summary endpoint is provided by the Cloudflare Access-protected Bridge API in PR #30. It returns aggregate counts and safe task metadata only. The Bridge also exposes read-only task history and detail endpoints; the current dashboard consumes the summary endpoint and shows the recent tasks included in that response.

The dashboard must be served from the same origin as the protected Bridge route, or through a reviewed same-origin reverse proxy. The staging route/hosting configuration is not yet deployed or verified. Until then, the dashboard intentionally remains in preview mode.

Required Cloudflare Access configuration is server-side only:

- `CF_ACCESS_TEAM_DOMAIN`
- `CF_ACCESS_AUD`
- `CF_ACCESS_ALLOWED_EMAILS`

Never put Bridge shared secrets or Cloudflare credentials in browser code, localStorage, or this repository.

## Validation

- Dependency-free dashboard contract tests: `node --test dashboard/tests/dashboard-contract.test.mjs`.
- Browser E2E test source is retained in `dashboard/tests/dashboard-browser.test.mjs`, but is not part of CI yet; add a pinned Playwright dependency and lockfile before enabling it. The workflow intentionally avoids unpinned package installation.
- Bridge Access tests cover JWT validation, summary aggregation, safe task history/detail metadata, and fail-closed behavior.
- CI status is recorded on the corresponding pull requests; do not infer a pass from local/static inspection.

## Next integration phases

1. Merge the cloud/Bridge dependency chain in its reviewed order.
2. Configure and verify the isolated staging Bridge, D1 migrations, and Cloudflare Access through explicitly approved deployment/configuration steps.
3. Configure and verify same-origin staging delivery for the dashboard and Bridge API.
4. Run browser-based staging E2E tests for authenticated live summary, expired/missing Access session, and preview fallback.
5. Add output browsing/download links without enabling delete or overwrite.
6. Add job submission only after separate confirmation, server-side validation, idempotency, and explicit user approval.
7. Deploy production only after separate explicit approval.

## Preview

Open `index.html` in a browser or serve the `dashboard/` directory with a static file server. Without a working same-origin Bridge route and Cloudflare Access session, the UI shows sample data and clearly labels it as preview.
