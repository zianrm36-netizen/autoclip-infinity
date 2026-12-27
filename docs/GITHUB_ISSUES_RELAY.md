# GitHub Issues Relay

The relay lets the repository owner request a GitHub Actions workflow dispatch by
opening a strictly formatted issue. It is a control-plane adapter only; processing
still runs in the existing staging pipeline.

## Security boundary

- Only issues opened by `zianrm36-netizen` in this exact repository are accepted.
- The issue title must be exactly `[AUTOCLIP RELAY] Dispatch staging pipeline`.
- The body must be one raw JSON object with exactly the documented keys.
- No issue text is evaluated as shell code.
- Dispatch always targets `cloud-agent-integration-staging` and the existing
  `cloud-full-pipeline.yml` workflow. The target workflow retains its own staging
  branch and `confirm_processing` guard.
- `confirm_processing` and `confirm_drive_upload` remain separate booleans.
- The relay does not read, move, rename, or upload Drive files itself.

## Safe dispatch smoke test

Open an issue with the exact title above and this exact JSON body:

```json
{
  "command": "preflight",
  "job_id": "RELAY-SMOKE-001",
  "video_file": "__RELAY_PREFLIGHT_ONLY__",
  "language": "id",
  "confirm_processing": false,
  "confirm_drive_upload": false
}
```

This dispatches the staging workflow with both consent flags false. The workflow
run should be created and its processing job should be skipped by the existing
`confirm_processing` guard. No video is downloaded or processed and no Drive
output is written.

## Explicit processing command

A processing request must name one exact filename and use a unique job ID:

```json
{
  "command": "process",
  "job_id": "REPLACE-WITH-UNIQUE-ID",
  "video_file": "exact-name-in-Drive-INPUT.mp4",
  "language": "id",
  "confirm_processing": true,
  "confirm_drive_upload": false
}
```

This explicitly authorizes processing only. Set `confirm_drive_upload` to
`true` only when separately approving publication of the generated output to
Google Drive. The pipeline's own validation, collision checks, and upload
eligibility checks remain authoritative.

## Required repository capability

The relay workflow needs the Actions write permission on its own
`GITHUB_TOKEN` to call GitHub's workflow-dispatch API. It uses no PAT, external
service, paid provider, Cloudflare resource, or additional repository secret.
