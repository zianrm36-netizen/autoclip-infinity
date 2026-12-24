# AUTOCLIP Chat Adapter Contract (Draft)

**Status:** design and synthetic acceptance criteria only. No adapter endpoint is implemented or deployed by this document.  
**Target branch:** `research/open-source-fusion-audit-20261224`  
**Audience:** LibreChat agent/MCP adapter, Switchboard client, Bridge maintainers.

## 1. Boundary and trust model

The Android client talks only to LibreChat. LibreChat's server-side tool runtime talks to a dedicated AUTOCLIP adapter. The adapter talks to the existing Bridge and to the one approved Drive root. Neither Switchboard nor model context receives Bridge shared secrets, Cloudflare service credentials, rclone configuration, Drive refresh tokens, or raw internal paths.

```text
Switchboard
  -> LibreChat (user session / agent)
  -> AUTOCLIP adapter (server-side auth + schema validation)
      -> Bridge dashboard API (read-only status)
      -> Bridge task API (write, server-to-server only)
      -> Drive API (read-only INPUT metadata; root-scoped)
  -> existing Cloud Runner / media pipeline
```

The adapter must not run FFmpeg, Whisper, shell commands, arbitrary filesystem operations, or arbitrary URL fetches in a chat request.

## 2. Public tool surface

Expose exactly these tools in the first release:

### Read-only

#### `list_drive_inputs()`

No user-supplied folder ID or path is accepted.

Return:
```json
{
  "items": [
    {
      "source_id": "opaque-drive-file-id",
      "name": "source-video.mp4",
      "mime_type": "video/mp4",
      "size_bytes": 123456,
      "modified_time": "2026-12-24T00:00:00Z"
    }
  ],
  "eligible_count": 1
}
```

Rules:
- Server config pins the dedicated AUTOCLIP root ID and its INPUT child ID. Never search Drive globally.
- List direct children of INPUT only; do not recurse into folders.
- Allow only configured video MIME types/extensions; reject shortcuts, folders, unknown types, and ambiguous duplicates.
- Return only metadata required for selection. Never return access tokens, download URLs, parent IDs, rclone paths, or arbitrary Drive metadata.
- Paginate server-side with a hard cap; never silently claim a truncated list is complete.

#### `get_job_status(job_id)`

Return only the task summary and a normalized stage/status. Do not expose task payload, lease owner/token, raw worker logs, or secrets.

#### `list_job_results(job_id)`

Return verified artifact metadata for this exact job only. The adapter must confirm the artifact parent is `OUTPUT/{job_id}` under the dedicated root. Links, if supported, must be short-lived and scoped to individual artifacts.

#### `get_job_report(job_id)`

Return a redacted report belonging to the exact job. Do not infer HARP scores or progress when no report exists; return `not_ready`.

### Write (disabled until separately approved)

#### `create_clip_job(source_id, prompt, options, idempotency_key, confirmed)`

The adapter must reject the call unless `confirmed === true` and the server can verify that the user confirmed the exact source, prompt, and options shown in the immediately preceding confirmation summary.

- Resolve `source_id` server-side and verify it is still a direct eligible child of the pinned INPUT folder.
- Never accept a filename as authority, a path, URL, arbitrary Drive ID outside INPUT, or caller-supplied output path.
- Enforce prompt/options length and allowlists; clip count must remain within the pipeline's supported limit.
- Require Drive free space >= 1 GiB before any real processing/upload.
- Require a cryptographically random caller idempotency key. Persist key + canonical request hash + resulting task ID. Same key + same request returns the original task; same key + different request returns 409.
- Generate a unique job ID server-side and check it against existing output folders/tasks. Never reuse an output directory.
- Create exactly one durable Bridge task only after all checks pass.
- Return `task_id`, `job_id`, and `queued`; do not claim processing has started until Bridge/runner confirms it.

#### `cancel_clip_job(job_id)`

Not part of the first release. Add only after safe cancellation semantics are implemented and tested; cancellation must never delete source files or completed outputs.

## 3. Authentication

- User -> LibreChat: normal authenticated user session.
- LibreChat -> adapter: authenticated server-to-server call; bind each call to a stable user/session identity and enforce an allowlist.
- Adapter -> Bridge dashboard: Cloudflare Access JWT or another explicitly configured least-privilege read-only identity.
- Adapter -> Bridge task submission: Bridge shared secret stays in server-side secret storage only. Never put it in tool schemas, agent prompts, client config, browser storage, or logs.
- Adapter -> Drive: read-only credentials scoped as narrowly as Google supports, with runtime checks that all file parents descend from the pinned AUTOCLIP root.
- Apply per-user and global rate limits; redact identifiers where practical; audit tool name, user identity, request ID, and outcome without logging secrets or raw source content.

Do not add CORS origins for arbitrary clients. Do not expose the Bridge shared-secret task endpoint publicly as the mobile API.

## 4. Status mapping

Treat Bridge task state as authoritative. Initial mapping:

| Bridge state | Adapter state | User-facing wording |
|---|---|---|
| queued | queued | Menunggu antrean |
| running | running | Sedang diproses |
| succeeded | completed | Selesai |
| failed | failed | Gagal; tampilkan ringkasan aman |
| missing task | not_found | Job tidak ditemukan |
| report/artifact absent | not_ready | Belum tersedia |

Do not synthesize percentage progress. If a stage field is not actually emitted by the runner, omit it rather than guessing. Retry state should be shown only when returned by the backend.

## 5. Existing implementation compatibility

Source inspection shows the Bridge already has:
- Shared-secret-protected task submission/status routes.
- A Cloudflare Access-protected read-only dashboard API for task summary/list/detail.
- D1 uniqueness protection for process `job_id` in the staging stack.

The dashboard API does not provide a Drive INPUT picker or a chat-specific create-job operation. Its task summary is intentionally narrow and should remain so. The task submission API is not suitable for direct exposure to Switchboard because it uses the Bridge shared secret.

Therefore, implement the adapter as a separate server-side boundary. Reuse Bridge endpoints; do not create a second task database, queue, worker lease system, or media pipeline.

## 6. Synthetic acceptance tests (no Drive, no real video, no production endpoint)

| ID | Scenario | Expected result |
|---|---|---|
| R-01 | List INPUT with one eligible mock video | Only that metadata item is returned |
| R-02 | Mock Drive contains another user's file outside pinned root | It is never queried or returned |
| R-03 | INPUT contains folder, shortcut, unsupported MIME, or non-video | Items are excluded |
| R-04 | INPUT list exceeds page cap | Response marks truncation; no false complete count |
| R-05 | Read status for queued/running/succeeded/failed task | Exact normalized state is returned |
| R-06 | Read status for unknown job | `not_found`; no internal error leakage |
| R-07 | Request task detail through read-only API | No payload, lease token, or raw log is exposed |
| R-08 | List results for job A while job B exists | Only artifacts whose parent is OUTPUT/A are returned |
| W-01 | Create job without confirmation | 403/confirmation_required; no Bridge task created |
| W-02 | Confirmed request references source outside INPUT | 404/invalid_source; no task created |
| W-03 | Drive free space below 1 GiB | 409/insufficient_storage; no task created |
| W-04 | Same idempotency key and identical request repeated | Same task ID returned; one task total |
| W-05 | Same idempotency key reused with changed prompt/options/source | 409/idempotency_conflict; no second task |
| W-06 | Two different requests race with same job/output identity | One succeeds; other gets conflict; no output overwrite |
| W-07 | Bridge returns unauthorized/unavailable | Safe error returned; no retry storm and no false queued claim |
| S-01 | Client attempts to pass raw path, arbitrary URL, folder ID, or extra field | Schema rejects request |
| S-02 | Tool result/log contains token-shaped secret | Redaction test ensures it never reaches model/client |
| S-03 | User A requests User B's job | Denied unless explicit ownership policy grants access |
| S-04 | Duplicate tool invocation after timeout | Idempotent result; no duplicate process task |

All tests use in-memory/mock Drive, mock Bridge responses, synthetic IDs, and fake time. Tests must not call Cloudflare, Google Drive, GitHub Actions dispatch, or real media providers.

## 7. Release gates

1. Implement and pass all read-only synthetic tests.
2. Review user identity binding and root-scoped Drive queries.
3. Implement write path only after explicit approval; pass W-01 through W-07 and S-01 through S-04.
4. Run staging CI on the exact reviewed commit.
5. Obtain explicit approval before adding secrets/permissions, provisioning or deploying Cloudflare/LibreChat, exposing endpoints, or processing any real source.
6. Keep Switchboard connection and real-media test as separate approval steps.

## 8. Explicitly out of scope

- Termux, Android shell scripts, or phone-side processing.
- Arbitrary Drive search or write.
- Arbitrary URL ingestion.
- Model-controlled shell/filesystem access.
- New paid dependencies or paid fallback.
- Automatic processing of all uploads.
- Production deployment, OAuth, secret or permission changes.


## 9. Implementation checkpoint (2026-12-24)

A dependency-free Python service layer now exists at `scripts/autoclip_adapter/readonly.py`, with synthetic tests at `scripts/test_autoclip_adapter.py`. The full test workflow includes that test module.

Implemented in this checkpoint:
- authenticated host context is required before any operation;
- INPUT listing is pinned to the configured INPUT folder, verifies returned parent membership, filters folders/shortcuts/non-video files, and returns metadata only;
- result listing filters to the exact job and configured OUTPUT root and never returns arbitrary download URLs;
- status mapping is conservative and rejects unknown states;
- reports must match the requested job and are redacted before returning;
- job ownership is checked before backend lookup;
- no create/cancel/write method exists in this read-only service layer.

**Important integration gap:** this is a tested service-layer boundary, not a deployed HTTP or MCP server. The current main-branch Bridge API exposes authenticated task list/detail routes, but its task summary omits the process payload's `job_id`. A proposed staging-only endpoint `GET /v1/dashboard/jobs/{job_id}` is now in separate draft PR #55; it returns only sanitized task metadata and is not deployed or merged. It is protected by the existing Cloudflare Access operator allow-list, not by per-user LibreChat ownership. Therefore the adapter's provider contract deliberately requires `get_task_by_job_id` and `user_can_access_job`; do not wire the latter to a model-supplied user ID or treat operator authentication as per-user ownership. Keep the adapter private/single-operator until an explicit identity mapping is designed and tested.

The new synthetic suite is running in GitHub Actions on the PR branch. Its result must be checked before calling this checkpoint verified. No production provider, Drive credentials, Bridge secret, external endpoint, or real data was used.


## 10. Bridge lookup implementation proposal

A separate draft PR proposes the narrow, read-only Bridge endpoint `GET /v1/dashboard/jobs/{job_id}` on `cloud-agent-integration-staging`. It queries only `process` tasks by exact persisted `job_id` and returns task metadata without the source filename, task payload, result, error text, or lease fields. Synthetic D1/Cloudflare Access tests cover exact lookup, action filtering, invalid identifiers, and redaction.

PR #55 is intentionally separate from this adapter PR because its base is the staging Bridge foundation. It is not merged or deployed. Cloudflare Access authenticates the approved operator, not each LibreChat user. Until a real user-to-job ownership mapping exists, any connected MCP adapter must remain private and single-operator, and all ownership checks must fail closed.


## 11. MCP transport checkpoint

A dependency-free stdio MCP transport now exists at `scripts/autoclip_adapter/mcp_stdio.py`. It exposes only the four read-only tools defined above, accepts identity only from a trusted host-injected `AdapterContext`, and does not accept folder IDs, user IDs, paths, URLs, shell commands, or credentials as tool arguments. Provider exceptions are converted to a generic `internal_error` response so secret-bearing exception strings are not sent to the model.

The transport is a reusable host-injected component, not a standalone configured production server: a host must still construct it with concrete scoped Drive/Bridge providers and a trusted authenticated context. The new synthetic protocol tests are included in the full test workflow. No stdio server has been launched against real accounts and no MCP endpoint has been exposed.


## 12. Provider and runtime checkpoint

A standard-library-only provider implementation now exists in `scripts/autoclip_adapter/providers.py`, with a private MCP process entry point in `scripts/autoclip_adapter/__main__.py`.

- Google Drive reads are restricted to the configured INPUT and OUTPUT roots. Job artifacts are resolved only through `OUTPUT/{job_id}/PIPELINE` and its `clips` child; the report is the exact `pipeline_report.json` file.
- Google OAuth refresh is performed server-side and cached in memory. No access token or refresh credential is persisted by this code.
- Bridge requests use a fixed HTTPS base URL and Cloudflare Access service-token headers; redirects are rejected to avoid forwarding credentials to another host.
- The operator identity is pinned to one configured `AUTOCLIP_ALLOWED_USER_ID`. Other identities fail closed. This is single-operator mode, not multi-user job ownership.
- The MCP process writes protocol messages to stdout only; startup diagnostics are generic and go to stderr.

Required runtime environment variable *names* (values must be injected by a secret manager and never committed): `AUTOCLIP_DRIVE_INPUT_FOLDER_ID`, `AUTOCLIP_DRIVE_OUTPUT_FOLDER_ID`, `AUTOCLIP_ALLOWED_USER_ID`, `AUTOCLIP_REQUEST_USER_ID`, `AUTOCLIP_BRIDGE_BASE_URL`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REFRESH_TOKEN`, `CF_ACCESS_CLIENT_ID`, and `CF_ACCESS_CLIENT_SECRET`.

This runtime has not been configured or launched against real accounts. The Drive refresh token must have the narrowest practical read-only scope, and its account must only be authorized for the dedicated AUTOCLIP folders. The code pins root IDs, but deployment still requires review of the actual account grants, Cloudflare Access policy, and secret storage. Do not deploy or expose it until that review and explicit approval are complete.


### LibreChat stdio configuration shape

LibreChat supports operator-managed stdio MCP servers in `librechat.yaml`. The intended configuration shape is below; it is a template only and must not be applied until the private host, account grants, and secrets have been reviewed.

```yaml
mcpServers:
  autoclip-infinity:
    type: stdio
    command: python3
    cwd: ${AUTOCLIP_REPO_ROOT}
    args:
      - -m
      - scripts.autoclip_adapter
    env:
      AUTOCLIP_REQUEST_USER_ID: '{{LIBRECHAT_USER_ID}}'
      AUTOCLIP_ALLOWED_USER_ID: ${AUTOCLIP_ALLOWED_USER_ID}
      AUTOCLIP_DRIVE_INPUT_FOLDER_ID: ${AUTOCLIP_DRIVE_INPUT_FOLDER_ID}
      AUTOCLIP_DRIVE_OUTPUT_FOLDER_ID: ${AUTOCLIP_DRIVE_OUTPUT_FOLDER_ID}
      AUTOCLIP_BRIDGE_BASE_URL: ${AUTOCLIP_BRIDGE_BASE_URL}
      GOOGLE_OAUTH_CLIENT_ID: ${GOOGLE_OAUTH_CLIENT_ID}
      GOOGLE_OAUTH_CLIENT_SECRET: ${GOOGLE_OAUTH_CLIENT_SECRET}
      GOOGLE_OAUTH_REFRESH_TOKEN: ${GOOGLE_OAUTH_REFRESH_TOKEN}
      CF_ACCESS_CLIENT_ID: ${CF_ACCESS_CLIENT_ID}
      CF_ACCESS_CLIENT_SECRET: ${CF_ACCESS_CLIENT_SECRET}
    timeout: 60000
    initTimeout: 30000
```

The process receives the current LibreChat user ID from a server-resolved placeholder and compares it with the one allowed operator ID. Any other user is denied by the adapter before the Bridge lookup. Do not expose this MCP server to other LibreChat accounts until per-user ownership is implemented.
