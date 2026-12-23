# Cloud Runner — Interrupted Upload Recovery

**Status:** Operational runbook (read-only diagnosis; no automatic repair)

## Safety rule

An output directory under `AUTOCLIP_INFINITY/OUTPUT/<job_id>/PIPELINE` is not considered complete until its `_SUCCESS.json` marker is readable and its manifest identity, exact file inventory, sizes, and SHA-256 checksums have been verified.

If an upload is interrupted, the remote directory may exist without a valid success marker. The Cloud Runner intentionally fails closed in this situation. It does **not** delete, overwrite, rename, or resume writing into that directory. Do not treat the presence of MP4 files as proof that the job completed.

Keep the original `INPUT` source and all existing `OUTPUT` data intact while investigating.

## Read-only diagnosis

Use the same authenticated rclone environment already configured for the project. Do not paste OAuth tokens, shared secrets, or config contents into logs or chat.

Set the job identifier explicitly:

```bash
JOB_ID='the-exact-job-id'
REMOTE="gdrive:AUTOCLIP_INFINITY/OUTPUT/$JOB_ID/PIPELINE"
```

1. Check whether the output directory exists:

```bash
rclone lsf "gdrive:AUTOCLIP_INFINITY/OUTPUT" --dirs-only
```

2. Inspect its file inventory and sizes (read-only):

```bash
rclone lsjson "$REMOTE" --recursive --files-only
```

3. Check whether the completion marker can be read:

```bash
rclone cat "$REMOTE/_SUCCESS.json"
```

4. If a marker exists, preserve its contents and compare the listed paths, sizes, and SHA-256 values with the remote files. A marker alone is not sufficient; the Cloud Runner's reconciliation path performs the full identity, exact-inventory, and checksum checks.

These commands only inspect Drive. They do not repair or modify remote data.

## Decision rules

- **No output directory:** the normal task path may proceed after the usual source, capacity, and destination checks.
- **Readable, matching success marker and complete checksums:** the output can be reconciled as already completed; do not upload it again.
- **Missing/unreadable/malformed marker, identity mismatch, unexpected/missing files, size mismatch, or checksum mismatch:** classify the output as **unresolved**. Preserve the entire directory and stop automatic retries for that job until a human reviews it.
- **Partial or ambiguous output:** do not delete individual files, overwrite the directory, or assume that rerunning `rclone copy` is safe.

## Before any repair

A repair procedure is intentionally not automated. Before changing an unresolved output, an operator must:

1. Confirm the exact job ID, task ID, source filename, and source SHA-256.
2. Capture a read-only inventory of the full remote directory and retain it with the incident notes.
3. Verify that the original INPUT source still exists and is unchanged.
4. Decide whether the partial output must be retained for investigation.
5. Obtain explicit approval for any destructive action or any write to the existing output path.

Prefer a separately named recovery destination for any future reprocessing design. Do not repurpose the existing output directory unless a separately reviewed recovery plan explicitly authorizes it.

## Current limitation

The runner detects ambiguous pre-existing output and refuses reuse or overwrite, which protects existing Drive data. It does not yet automatically resume or clean up interrupted uploads. Recovery is a manual, approval-gated operation by design.
