# ChatGPT-first control plane — MCP integration design

Status: design proposal only. No MCP endpoint is deployed, no ChatGPT app is connected, and no Drive or production permissions were changed.

## Product decision

ChatGPT is the primary user-facing control surface. The AUTOCLIP cloud backend remains responsible for validation, durable job state, dispatch, media processing, quality control, and Drive output. A standalone web dashboard is not on the critical path; an optional admin/operations view may be added later.

The integration should start as a narrow remote MCP server. Add an Apps SDK UI only if a real interaction cannot be expressed clearly through tool calls and conversational responses.

## Current ChatGPT platform constraint

OpenAI's current Help Center describes custom MCP connections as web-only; custom MCP connections are not currently supported in ChatGPT mobile apps. Therefore:
- Build and validate the integration using ChatGPT on the web first.
- Do not promise that the user can invoke the custom app from the Android ChatGPT app yet.
- Keep the backend client-agnostic so mobile support can be adopted if OpenAI adds it later.
- Custom MCP availability and creation permissions depend on account/workspace policy. Verify the user's actual UI eligibility during connection; do not infer it from plan labels.

## Proposed user journey

1. User uploads a source video into the dedicated `AUTOCLIP_INFINITY/INPUT` Drive folder.
2. In ChatGPT, user asks to list available inputs or supplies a specific Drive file reference.
3. ChatGPT calls a read-only tool to list or validate files strictly inside that dedicated INPUT folder.
4. User supplies a natural-language processing brief (for example: 10 vertical clips, 30–60 seconds, Indonesian captions, HARP Hook/Attention/Reveal/Payoff, preserve sentence boundaries).
5. ChatGPT summarizes the resolved source and settings, then calls the create-job tool. The backend enforces idempotency and source ownership.
6. The backend records a durable job, queues it, and dispatches the existing cloud media pipeline.
7. ChatGPT polls or retrieves job status and reports progress truthfully.
8. Once complete, ChatGPT lists output artifacts and returns scoped, time-limited download/preview links.

A user-provided URL is a separate ingestion path. It remains disabled until source permissions, platform terms, downloader security, redirect handling, and SSRF protections are reviewed. Do not treat arbitrary YouTube/TikTok URLs as supported.

## MCP tool contract

Expose a small set of purpose-specific tools. Names are proposed and may be adjusted to the MCP SDK conventions.

### Read tools
- `list_drive_inputs()`: list only video files immediately under the configured dedicated INPUT folder. Return stable opaque file IDs, names, sizes, MIME types, and modified timestamps. Never expose a general Drive search.
- `get_job_status(job_id)`: return state, stage, progress if available, timestamps, safe error summary, and retryability.
- `list_job_results(job_id)`: return only artifacts belonging to the requested completed job, with metadata and scoped download handles.
- `get_job_report(job_id)`: return HARP selection rationale, processing settings, QC outcomes, and artifact provenance, with secrets and internal tokens redacted.

### Write tools
- `create_clip_job(source_file_id, prompt, options, idempotency_key)`: validate source membership in dedicated INPUT, enforce quotas and limits, create one durable job, and return its job ID. This tool must not accept arbitrary filesystem paths, raw rclone paths, credentials, or arbitrary shell/filter strings.
- `cancel_clip_job(job_id)`: allow cancellation only while the job is in a cancellable queued/running state; cancellation must be idempotent and lease-safe.

The user must explicitly select/identify a source. Do not auto-process every new file. Repeated submissions with the same idempotency key must not create duplicate jobs.

## Backend boundary

MCP is an adapter, not a replacement for the Bridge or processing engine:

ChatGPT → authenticated MCP adapter → Bridge API → durable task store/queue → cloud media worker → dedicated Drive OUTPUT

The MCP adapter must not run FFmpeg or Whisper inside the request handler. It should authenticate each call, validate arguments, call the Bridge over a private authenticated service boundary, and return compact structured results.

Prefer Cloudflare Queues for buffering and Cloudflare Workflows for durable multi-step orchestration only after reviewing the existing Bridge implementation and the account's current plan/limits. Do not introduce paid services without explicit approval. GitHub Actions may remain a transitional compute runner if it is the only verified existing runner; do not claim always-on queue processing until implemented and tested.

## Security requirements

- Use OAuth 2.1 / MCP authorization for user identity where supported; use server-side service credentials for Bridge-to-worker calls. Never put shared Bridge secrets in tool descriptions, arguments, browser state, logs, or ChatGPT responses.
- Scope Drive operations to the configured dedicated root and its INPUT/OUTPUT/PROCESSING subfolders. No arbitrary Drive IDs may bypass folder-membership checks.
- Validate file IDs against the dedicated INPUT parent at job creation time; re-check before download.
- Do not expose arbitrary Drive list/search/read/write operations.
- Use opaque job IDs, idempotency keys, strict schema validation, bounded prompt/options sizes, and per-user rate limits.
- For URL ingestion: allowlist schemes/domains, resolve and block private/reserved/link-local IPs, revalidate every redirect and DNS resolution, cap duration/bytes, enforce timeouts, and record provenance. Disable URL fetching until these controls and legal review are complete.
- Return short-lived signed artifact links scoped to a single output object; never expose refresh tokens or broad Drive links.
- Redact secrets, authorization headers, lease tokens, and private source URLs from logs and error messages.
- Require explicit user confirmation for costly or irreversible actions; cancellation and retries must be state-aware.
- Maintain quota preflight of at least 1 GiB free before real processing. Preserve INPUT and existing OUTPUT; never overwrite a job folder.

## Job lifecycle and reliability

Suggested states: `accepted` → `queued` → `validating` → `transcribing` → `analyzing` → `rendering` → `quality_check` → `uploading` → `completed`, with terminal `failed` and `cancelled` states.

- Persist state transitions and stage timestamps.
- Use lease fencing/heartbeats so stale workers cannot overwrite newer state.
- Retry only classified transient failures with bounded exponential backoff and jitter.
- Keep terminal failure reasons actionable but safe.
- Make result publication atomic from the user's perspective: mark completed only after all required artifacts and report are verified in OUTPUT.
- Expose actual stage/progress only; never synthesize percentage progress where the worker provides none.

## Implementation sequence

1. Audit current Bridge routes, authentication, D1 schema, worker bindings, and deployment configuration. Map existing capabilities to the proposed tool contract.
2. Implement MCP server scaffolding and schema/contract tests without exposing it publicly.
3. Implement read-only tools first and test authorization + dedicated-Drive scoping with mocks.
4. Implement create/cancel tools behind feature flags and idempotency/lease tests.
5. Connect a private development MCP endpoint to ChatGPT web only after the user approves endpoint exposure and account authorization.
6. Run synthetic-media end-to-end staging tests. Real-media processing requires a separately approved source and quota check.
7. Production deployment, secret changes, OAuth provider configuration, public endpoint exposure, and permission changes require explicit user approval.

## Acceptance criteria

- No access outside the dedicated AUTOCLIP_INFINITY Drive root.
- Unauthorized user cannot list files, inspect jobs, cancel jobs, or retrieve artifacts.
- Duplicate create requests do not create duplicate jobs.
- Job state survives Bridge restarts and worker retries.
- Stale leases cannot publish results.
- No raw credentials, tokens, filesystem paths, or arbitrary commands cross the MCP boundary.
- URL ingestion remains off until SSRF/legal/source authorization tests pass.
- Completed jobs have verified output files and a QC report.
- ChatGPT reports only statuses returned by the backend.
- ChatGPT web connection works end-to-end; mobile support is not claimed until officially supported and tested.

## Official OpenAI references

- Apps SDK overview: https://help.openai.com/en/articles/12515353-building-with-the-apps-sdk
- Connecting custom MCP servers in ChatGPT: https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt
- MCP server authentication: https://developers.openai.com/plugins/build/auth
- MCP server and UI quickstart: https://developers.openai.com/plugins/build/app-quickstart
