# AUTOCLIP INFINITY Web Dashboard

Responsive, dependency-free first UI foundation for the cloud-operated AUTOCLIP INFINITY project.

## Current state

- Static mobile-first dashboard shell.
- Overview cards, recent-job table, pipeline stage view, and disabled quick-action placeholders.
- Explicit preview-mode banner: all displayed job counts and rows are mock data.
- No API calls, authentication, secrets, Drive access, queue operations, or workflow dispatch.
- No Termux or phone-side process is required to view this static UI.

## Next integration phases

1. Add a same-origin dashboard delivery path on the staging Bridge/Pages host.
2. Define read-only authenticated endpoints for queue summaries, task detail, diagnostics, and service health. Never expose lease tokens or internal secrets to the browser.
3. Add a secure session/authentication design. Do not persist the Bridge shared secret in localStorage or commit it to the repository.
4. Connect read-only live data and show explicit stale/offline states.
5. Add job submission only after a separate confirmation flow, server-side validation, idempotency, and explicit user approval.
6. Add output browsing/download links without enabling delete or overwrite.
7. Add responsive tests, accessibility checks, and workflow/security validation.
8. Deploy staging only after explicit approval; production deployment requires separate approval.

## Preview

Open `index.html` in a browser or serve the `dashboard/` directory with any static file server. The preview is not a live control panel yet.
