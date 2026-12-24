# AUTOCLIP INFINITY — Operations Runbook

**Operating model:** cloud-first. Normal pipeline operation requires no Termux, Android shell, local Python, local rclone, or phone-side background process.
**Audience:** repository operator.
**Related:** [README.md](README.md), [ARCHITECTURE.md](ARCHITECTURE.md), [PROJECT_STATE.md](PROJECT_STATE.md).

## Supported daily operation — GitHub Actions

### 1. Prepare the source

Upload the source video to the existing Google Drive folder:

`AUTOCLIP_INFINITY/INPUT/`

Use the exact filename, including its extension. Do not rename or overwrite existing INPUT files as part of a job submission. Keep source files and completed OUTPUT deliverables; this runbook does not authorize automatic cleanup.

### 2. Start the cloud pipeline

1. Open the repository's **Actions** tab.
2. Select **AUTOCLIP INFINITY FULL PIPELINE**.
3. Choose **Run workflow** on the intended branch.
4. Enter a unique `job_id`, the exact `video_file` filename, and language code (default `id`).
5. Set `confirm_processing=true` only when you approve downloading and processing that real source video.
6. Set `confirm_drive_upload=true` only when you separately approve writing the finished output to Google Drive `OUTPUT/{job_id}/`.
7. Start the workflow and inspect its run summary and logs.

Processing and Drive upload are separate approvals. If processing is not explicitly approved, the workflow does not run the processing job. If Drive upload is not explicitly approved, the workflow preserves its available Actions artifact without writing the result to Drive.

### 3. Retrieve results

- When Drive upload was approved and verified, find the result under `AUTOCLIP_INFINITY/OUTPUT/{job_id}/PIPELINE/`.
- When Drive upload was not approved, download the preserved GitHub Actions artifact from that workflow run before its retention period expires.
- Check the workflow conclusion and output manifest; do not treat a started workflow as a successful completed job.

## Cloud queue runner — staging integration only

`AUTOCLIP Cloud Runner` is a separate Bridge queue integration, not the normal daily workflow.

- It is staging-only and is not production-ready or deployed as a supported production service.
- Push/validation runs execute tests only. Queue polling requires a manual dispatch from `cloud-agent-integration-staging` with `run_queue=true`.
- A queue run can claim and process one real task, access the configured Drive remote, and write a completed result. Do not enable it without explicit approval for that specific staging operation.
- Required staging secrets are read from GitHub Actions; never paste secrets, passwords, tokens, or OTPs into chat or commit them to the repository.
- Do not point the staging runner at production Bridge or production D1.

## Optional developer tooling (not required)

`scripts/autoclip_cli.py` and local test commands remain optional for use on a supported computer. They are not required to upload a source, run the cloud pipeline, or retrieve cloud results.

### Optional Termux remote terminal

See [docs/TERMUX_BOOTSTRAP.md](docs/TERMUX_BOOTSTRAP.md) for the proposed installer and setup. Termux is only a remote SSH control terminal for the existing GitHub Codespace; the clipping engine, Python, FFmpeg, and video processing remain in the cloud. The installer does not create or delete Codespaces and does not configure Cloudflare, D1, or payment services. The current `autoclip` command only connects to the remote shell; status/job subcommands are a separate future task.

## Automated validation

GitHub Actions runs the relevant suites for changes to the router, HARP, pipeline, Bridge, Cloud Runner, and workflow definitions. Use the exact commit SHA and final check conclusion when reporting validation. A queued or in-progress check is not a pass; a documentation-only commit with no checks must not be described as CI-verified.

## Troubleshooting

### Workflow stops before processing

- Confirm the exact source filename exists in Drive `AUTOCLIP_INFINITY/INPUT/`.
- Confirm `confirm_processing` was explicitly enabled.
- Review the first failing step in the Actions log. Do not retry blindly if an OUTPUT directory may already exist.

### Output upload is skipped or fails

- Confirm `confirm_drive_upload` was explicitly enabled if a Drive write was intended.
- Check the workflow's Drive-space preflight and destination-conflict messages.
- Never delete INPUT or completed OUTPUT files just to make a retry succeed. Use a new unique job ID only after confirming that doing so will not create an unwanted duplicate job or output.

### Transcription checkpoint recovery (staging Cloud Runner)

The staging Cloud Runner can preserve a completed Whisper transcription as a GitHub Actions artifact for 3 days. The artifact contains only the SRT, TXT, and a JSON integrity manifest; it does not contain the source video, audio extraction, rendered clips, or AI credentials.

For a retry of the same Bridge task:
1. Open the prior staging Cloud Runner workflow run and note its numeric run ID.
2. Confirm that the run produced the artifact named `autoclip-transcription-checkpoints-<run-id>`.
3. Dispatch the staging Cloud Runner with `run_queue=true` and set `checkpoint_run_id` to that exact prior run ID.
4. The runner downloads that artifact and accepts the transcript only if task ID, job ID, source SHA-256, language, model version, file sizes, and SHA-256 checksums all match.
5. If any check fails, the artifact is ignored and Whisper runs again. The new run publishes its own checkpoint artifact if transcription completes.

This is an optional, manually selected recovery aid; it does not automatically claim a task, access another repository, or write checkpoint data to Google Drive. Completed Whisper transcription and deterministic HARP story analysis are checkpointed. HARP cache reuse additionally requires matching task/job IDs, source SHA-256, transcript SHA-256, analyzer version, and an intact payload checksum. AI verification and rendering still run again after a retry. Artifacts expire after 3 days, and no video files are stored in them.

### Workflow cancellation, timeout, or interrupted Drive upload

A cancelled GitHub Actions run can stop before its final upload or completion checks. Treat the workflow conclusion as authoritative; a started run is not proof of a complete result.

- The full-pipeline workflow saves its available output as a GitHub Actions artifact before attempting the optional Drive upload. If the run is cancelled during upload, preserve and inspect that artifact.
- The full-pipeline workflow refuses to upload into an existing `OUTPUT/{job_id}` directory. A partial upload can therefore block a blind retry with the same job ID.
- The Bridge Cloud Runner uses a success manifest published only after the uploaded file inventory is verified. If the task is retried after a runner interruption, it reuses prior output only when task identity, job ID, source hash, complete inventory, and remote SHA-256 checks all match.
- If a Cloud Runner finds an existing output folder without a valid success manifest, it deliberately stops for manual reconciliation. This includes a partially uploaded folder; it does not delete, overwrite, or guess which files are safe.
- Preserve the entire affected OUTPUT folder and the source in INPUT. Do not delete files, overwrite the folder, or launch another job to work around the collision. Have an authorized operator inspect the Actions artifact/logs and Drive inventory, then decide on a documented recovery action with explicit approval.

A Bridge lease expiry can make a task eligible for retry, but it does not make an incomplete Drive upload safe to reuse. Queue recovery and output recovery are separate safeguards.

- **Cloud Runner checkpoint limitation:** the staging runner's GitHub Actions artifact contains reports/logs only; rendered clips and intermediate transcription files live on the ephemeral runner disk. If the runner is cancelled or the VM disappears before a verified Drive upload, those local intermediates are not resumable and a later lease retry may repeat transcription/rendering.
- This is currently an explicit safety trade-off: do not add automatic checkpoint uploads to Drive, artifact retention of rendered videos, or cross-run restore without a separate storage/retention design and explicit approval. Such changes affect storage cost, user video privacy, and Drive usage.
- Recovery decision by failure boundary: (1) before output upload, retry may recompute from the preserved INPUT source; (2) during output upload, treat the existing job folder as partial and stop for manual reconciliation; (3) after all output files are verified but before the success manifest is published, stop because the folder lacks a trusted completion marker; (4) after manifest publication but before Bridge acknowledgement, retry may reuse output only after the manifest identity, inventory, and remote hashes all verify.
- No recovery path may delete, rename, or overwrite INPUT/OUTPUT automatically. Keep the same job ID blocked while an incomplete output folder exists; an authorized operator must approve any manual remediation.

### AI verification falls back

The pipeline may finish with heuristic-only verification when free AI providers are unavailable or return malformed responses. Check the workflow report's `ai_verified` and fallback reason fields. Do not interpret a successful render as proof that AI verification succeeded.

### Cloud Runner cannot reach Drive or Bridge

For the staging queue runner, verify that the required staging GitHub Actions secrets are configured by an authorized repository maintainer. The workflow deliberately fails closed when its Drive remote or staging Bridge configuration is missing. Do not print secret values into logs.

## Data and safety rules

- Preserve all source files in Drive `INPUT` and final deliverables in `OUTPUT`.
- No automatic deletion, overwrite, rename, or cleanup of source or final output files.
- Prevent duplicate job IDs and refuse an existing output destination.
- Check local runner disk capacity and Drive free space before transfer/write operations.
- Stop safely on missing source metadata, insufficient disk/quota, lease loss, checksum mismatch, incomplete pipeline status, or destination collision.
- Never deploy Worker/D1, apply migrations, claim queue tasks, process real videos, or write to Drive without the required explicit approval.
- Production readiness is not claimed for the Bridge/Cloud Runner integration.
