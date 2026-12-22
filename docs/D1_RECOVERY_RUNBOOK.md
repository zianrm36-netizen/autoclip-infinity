# D1 Production Recovery Runbook

**Status:** Manual procedure — not yet restore-tested
**Database:** `autoclip-bridge-db`
**Storage:** Cloudflare D1 production
**Related:** `docs/FAILOVER_DESIGN.md`

## 1. Purpose

This runbook describes how to recover the AUTOCLIP Bridge D1
database after a failed migration, schema change, or accidental
data modification.

Recovery is manual and requires explicit operator approval.

This document does not authorize a production restore, migration,
Worker deployment, or any database mutation.

## 2. Recovery Safety Rules

- D1 Time Travel restore is destructive and operates in place.
- Data written after the selected recovery point will be lost.
- Never restore based only on a failed workflow status.
- Never execute restore automatically from GitHub Actions.
- Confirm the database ID and timestamp independently.
- Stop or suspend application writes before restoring.
- Preserve the pre-restore state and returned previous bookmark
  securely for possible undo.
- Never publish API tokens, bookmarks, or recovery credentials
  in repository files, public artifacts, or logs.
- Do not assume a successful restore means the Worker is compatible
  with the restored schema.

## 3. Recovery Checkpoint

The deployment workflow captures a checkpoint before migration:

1. Confirms the existing D1 database is present.
2. Confirms the database storage version is `production`.
3. Requests a Time Travel bookmark at the captured UTC timestamp.
4. Verifies that the bookmark exists.
5. Uploads `checkpoint.json` as a GitHub Actions artifact.

Checkpoint fields:

- `database_id`
- `captured_at`
- `commit`

The raw bookmark is deliberately not stored in the artifact.

The timestamp can be used to retrieve the corresponding bookmark
again. Cloudflare returns the nearest bookmark at or before that
timestamp.

### Finding the checkpoint

1. Open the repository's GitHub Actions page.
2. Find the deployment workflow run that captured the checkpoint.
3. Open the run and locate its artifacts.
4. Download the artifact named:
   `d1-recovery-checkpoint-RUN_ID-RUN_ATTEMPT`
5. Inspect `checkpoint.json`.
6. Verify the database ID, timestamp, and commit against the
   intended recovery event.

Artifacts have a configured retention of 7 days. Download and
securely preserve the checkpoint when needed. Artifact retention
does not extend Cloudflare Time Travel retention.

## 4. Before Restore — Mandatory Approval Gate

Do not proceed until all items are confirmed:

- [ ] Incident and reason for recovery are documented.
- [ ] Explicit approval for production restore is obtained.
- [ ] Correct Cloudflare account and database are verified.
- [ ] Database storage version is `production`.
- [ ] Checkpoint artifact is available and verified.
- [ ] Checkpoint timestamp is within the account's Time Travel
      retention window.
- [ ] Expected data loss since the checkpoint is understood.
- [ ] Application writes and in-flight operations are suspended.
- [ ] Current Worker version and rollback plan are recorded.
- [ ] Current database state has a separately recorded recovery
      point where possible.
- [ ] A secure location is ready for the restore response,
      especially `previous_bookmark`.

If any item cannot be verified, STOP.

## 5. Retrieve the Recovery Bookmark

Use the Cloudflare D1 bookmark API:

GET
`/accounts/{account_id}/d1/database/{database_id}/time_travel/bookmark`

Pass the checkpoint timestamp as the `timestamp` query parameter.

Verify that the API response reports success and contains a
non-empty bookmark.

Do not proceed if the database ID or timestamp differs from
the approved checkpoint.

## 6. Restore Procedure — Manual and Destructive

This section is a reference procedure, not an instruction to
execute now.

The Cloudflare API endpoint is:

POST
`/accounts/{account_id}/d1/database/{database_id}/time_travel/restore`

The `timestamp` query parameter identifies the recovery point.
Alternatively, the `bookmark` parameter can be used.

Required API token permission: `D1 Write`.

Before sending the request:

1. Reconfirm explicit production restore approval.
2. Reconfirm the exact database ID.
3. Reconfirm the exact UTC timestamp.
4. Confirm application writes remain suspended.
5. Ensure the operator can securely preserve the API response.

After the request:

- Verify API `success == true`.
- Verify the response message indicates successful restoration.
- Securely preserve `result.previous_bookmark`.
- Securely preserve the returned new bookmark.
- Do not paste either bookmark into public GitHub issues,
  commits, artifacts, or logs.

The returned `previous_bookmark` represents the database state
before the restore and may be used to undo the restore.

## 7. Post-Restore Validation

Keep application writes suspended during validation.

Run read-only checks:

- Confirm database identity and storage version.
- Run the existing D1 Read-Only Audit workflow.
- Confirm the expected legacy schema is present when restoring
  to the pre-migration checkpoint.
- Verify task and diagnostic table structure.
- Inspect task status counts.
- Confirm there are no unexpected running tasks.
- Verify the Worker version is compatible with the restored schema.

Do not apply migration 0004 automatically after restoration.

If the restored database has the legacy schema, the Worker must
not be allowed to execute code that requires recovery columns
until a separately reviewed migration has completed.

Resume application traffic only after validation and explicit
operator approval.

## 8. Undo / Recovery from a Bad Restore

If the restore itself produces an unexpected state:

1. Keep application writes suspended.
2. Do not discard the saved `previous_bookmark`.
3. Reassess the incident and obtain explicit approval.
4. Use the saved previous bookmark to restore the prior state.
5. Validate the database again before resuming traffic.

Undo is also destructive and requires its own approval.

## 9. Retention and Limitations

Cloudflare D1 Time Travel retention:

- Workers Free: 7 days.
- Workers Paid: 30 days.

A bookmark outside the plan's retention window cannot be used.

The GitHub checkpoint artifact is only a recovery reference.
It is not an independent database backup.

This procedure has not yet been tested with a real restore.
Do not describe recovery as fully tested until a separate,
controlled restore exercise has succeeded.

## 10. Official References

- D1 Time Travel and backups:
  https://developers.cloudflare.com/d1/reference/time-travel/
- Get D1 bookmark API:
  https://developers.cloudflare.com/api/d1/time-travel/methods/get-bookmark/
- Restore D1 database API:
  https://developers.cloudflare.com/api/d1/time-travel/methods/restore/

---

**Operational status:** Documentation only. No restore, migration,
database write, secret update, or Worker deployment is performed
by this runbook.
