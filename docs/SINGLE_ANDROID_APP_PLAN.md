# Single Android App Control Center — AUTOCLIP INFINITY

Status: architecture proposal only. No server deployed, no mobile app installed, and no account or Drive permissions changed.

## Product goal

One Android app for natural-language AI chat and AUTOCLIP control:
- select a specific source video from the dedicated AUTOCLIP_INFINITY Drive INPUT folder;
- submit a clipping brief;
- inspect truthful job status and HARP/QC reports;
- view and retrieve completed clips from the dedicated OUTPUT folder.

GitHub, Cloudflare, and Drive remain infrastructure behind the scenes.

## Candidate stack

- Android client: Switchboard, a third-party native Android client for LibreChat.
- Chat/agent server: LibreChat.
- Model layer: configurable provider adapter; prefer a genuinely free-tier or self-hosted model after benchmarking. No paid provider without explicit approval.
- AUTOCLIP integration: narrow authenticated MCP adapter or equivalent tool API calling the existing Bridge/pipeline.
- Media execution: existing cloud pipeline and GitHub Actions runner until a separately reviewed worker migration is justified.
- Storage: only the existing dedicated Google Drive root AUTOCLIP_INFINITY.

Switchboard is a third-party LibreChat client and does not provide a hosted LibreChat server. F-Droid currently lists version 2026.12.0 (added Dec 20, 2026), requiring Android 8.0+ and describing compatibility with LibreChat v0.8.9+dev.0688779b; earlier v0.8.x servers are expected to work with feature gating. The user's Android 8.1 device meets the stated minimum. Sources: [Switchboard on F-Droid](https://f-droid.org/en/packages/com.garfiec.librechat/) and [LibreChat MCP stdio configuration](https://www.librechat.ai/docs/configuration/librechat_yaml/object_structure/mcp_servers).

## User experience

1. User opens Switchboard on Android.
2. User chats with the configured assistant.
3. Assistant offers a read-only list of eligible videos from the dedicated INPUT folder, or accepts a specific file selection.
4. User describes desired clips in natural language (language, vertical format, duration, captions, HARP Hook/Attention/Reveal/Payoff).
5. Assistant resolves source and settings and presents a concise confirmation summary.
6. Only after explicit user confirmation, the create-job tool submits one idempotent job.
7. Assistant reports status from the backend; it must not invent progress.
8. When completed, assistant lists only artifacts belonging to that job and provides scoped links/previews.

No automatic processing of every new upload. Arbitrary YouTube/TikTok URL ingestion remains disabled.

## Architecture

~~~text
Switchboard (Android)
        |
        | authenticated chat
        v
LibreChat server
        |
        | model + agent tool calls
        v
Narrow AUTOCLIP tool adapter (MCP/API)
        |
        | authenticated, schema-validated calls
        v
Existing Bridge / durable job state
        |
        v
Cloud media workflow (Whisper -> HARP -> AI verification -> FFmpeg)
        |
        v
AUTOCLIP_INFINITY/OUTPUT/{job_id}
~~~

The tool adapter must not execute FFmpeg, Whisper, arbitrary shell commands, or arbitrary Drive operations inside a chat request.

## Initial tool contract

Read-only tools first:
- list_drive_inputs(): list only eligible video files directly inside the configured dedicated INPUT folder.
- get_job_status(job_id): return actual state, stage, timestamps, safe error summary, and retryability.
- list_job_results(job_id): return only verified artifacts belonging to that job.
- get_job_report(job_id): return HARP rationale, settings, QC, and provenance with secrets redacted.

Write tools, gated behind confirmation:
- create_clip_job(source_file_id, prompt, options, idempotency_key): validate file membership in INPUT, preflight quota, enforce limits, and create one durable job.
- cancel_clip_job(job_id): cancel only when the backend confirms the job is safely cancellable.

Never expose general Drive search/write, raw rclone paths, credentials, arbitrary filesystem paths, shell commands, or unrestricted URL fetch.

## Security and operating constraints

- All Drive access stays inside the dedicated AUTOCLIP_INFINITY root and its approved subfolders. Never inspect or modify other Drive content.
- Preserve INPUT source files and existing/final OUTPUT by default.
- Do not overwrite an existing job folder or create duplicate jobs.
- Require at least 1 GiB free Drive space before upload or real processing.
- Keep URL ingestion disabled until source authorization, platform terms, SSRF, DNS/redirect, size, and timeout protections are independently reviewed.
- Authenticate every tool call; validate user identity and source-file parent membership on the server.
- Use least-privilege service credentials, short-lived artifact links, redacted logs, rate limits, idempotency, and lease-fenced job state.
- No secrets in chat, prompts, app configuration shared with the user, or logs.
- No new paid dependency, public endpoint exposure, OAuth/provider setup, secret changes, permission changes, or production deployment without explicit user approval.
- No Termux, Android shell scripts, or local phone compute.

## Cost model

Target Rp0/month where possible, not a promise of unlimited free processing. Evaluate separately:
1. LibreChat hosting;
2. model inference (free-tier quota or self-hosted compute);
3. MCP/Bridge hosting;
4. GitHub Actions minutes and artifact limits;
5. Drive storage and transfer limits.

The design must fail closed before invoking any paid service. No automatic billing fallback.

## Delivery phases

1. Compatibility and repository audit: verify current Bridge API, job schema, existing cloud workflow dispatch path, LibreChat release requirements, and Switchboard compatibility.
2. Synthetic contract tests: define and test narrow tool schemas with mocks; no public endpoint and no real Drive/video actions.
3. Read-only integration: list eligible INPUT files and inspect synthetic job statuses through a private development setup.
4. Confirmed job creation: add idempotent create/cancel tools and tests; require explicit confirmation in the UI.
5. Private end-to-end staging: only after user approves account authentication and endpoint exposure; use synthetic media first.
6. Production readiness: review cost ceilings, authentication, backups, logs, rate limits, recovery, and permissions. Production deployment requires separate explicit approval.

## Acceptance criteria

- One Android app for chat and AUTOCLIP control.
- No Termux or separate dashboard for normal use.
- Only the dedicated AUTOCLIP_INFINITY Drive root is accessible.
- User selects the source; nothing auto-processes.
- Duplicate submissions cannot create duplicate jobs.
- Write actions require explicit confirmation.
- Status and progress are backend-grounded.
- No paid fallback or unexpected billing.
- INPUT and existing OUTPUT are preserved.
- Synthetic end-to-end test passes before any real video is processed.
- No production endpoint, credentials, OAuth scopes, or permissions are changed without explicit approval.


## Implementation checkpoint — 2026-12-24

Completed in repository proposals (not deployed):
- Read-only adapter service layer with synthetic access-control, scope, redaction, and job-status tests.
- Dependency-free MCP stdio transport exposing only four read-only tools.
- Private runtime entry point and server-side Google Drive/Bridge provider implementations; secrets are read only from environment variables and never printed.
- Single-operator identity gate: LibreChat's server-resolved user ID must match one configured allowed operator ID; other users fail closed.
- Separate Bridge PR #55 proposes an Access-protected exact job_id lookup endpoint. Its Bridge CI passed on the tested code commit.

Still not complete:
- Full Python suite passed on commit `70d01e0516bb08b953eeb032b6ee860a4724db1a`, including adapter, MCP stdio, and scoped Drive/Bridge provider tests; Cloud Workflow Lint also passed on that commit.
- Bridge PR #55 and adapter PR #54 remain drafts and need review/integration.
- No LibreChat host, database, model provider, or Switchboard connection has been provisioned.
- No Google OAuth refresh token, Cloudflare Access service token, secret manager, or production URL has been configured.
- No per-user job ownership model exists; the current design is private single-operator only.
- Write operations (job creation/cancellation) remain disabled.

A real deployment requires explicit approval for credentials/OAuth, Cloudflare Access and hosting configuration, endpoint exposure, and deployment. The user must also select an available host and acceptable inference option; a free unlimited hosted LibreChat/model service is not assumed.
