# AUTOCLIP INFINITY — Agent Instructions

These instructions apply to all coding agents, including Codex and code-review agents.

## Project priorities

1. Preserve user data and prevent accidental duplicate processing.
2. Prefer safe, small, reversible changes with focused tests.
3. Keep the Termux workflow usable; the phone is a control/sync environment, not the heavy processing host.
4. Keep staging and production strictly separated.
5. Report only actions and test results that were actually verified.

## Mandatory safety boundaries

- Never merge a pull request, deploy a Worker, apply a remote D1 migration, change repository/account permissions, or modify secrets without explicit user approval.
- Never enqueue or claim a task, dispatch a queue-processing workflow, process a real video, or write to Google Drive without explicit user approval for that specific operation.
- Never delete, overwrite, rename, or automatically clean Google Drive INPUT files or final OUTPUT files.
- Do not run workflows with `run_queue=true`, `confirm_processing=true`, or `confirm_drive_upload=true` unless the user explicitly approves that operation.
- Treat ambiguous, partial, or unverifiable Drive uploads as unresolved. Preserve evidence and stop; do not attempt automatic cleanup, overwrite, or promotion.
- Do not expose credentials, tokens, secret values, private user data, or environment files in logs, commits, test output, or generated artifacts.
- Do not add new external apps, dependencies, permissions, or services unless they materially improve reliability and the user approves any required access change.

## Safe autonomous work

Agents may inspect code and workflow configuration, write documentation, implement local-only code changes, add deterministic unit tests, run local test suites that do not contact external services, and inspect GitHub Actions results.

Before any action with external side effects, stop and request approval. In particular, distinguish a local/mock test from a live Drive, Cloudflare, Bridge, or video-processing operation.

## Architecture and data boundaries

- Termux/Android: lightweight control, local file handling, and synchronization.
- GitHub repository and Actions: source control, CI, and explicitly authorized cloud jobs.
- Bridge/Cloud Runner: lease-aware task coordination and processing; queue polling is opt-in.
- Google Drive: persistent source files in `AUTOCLIP_INFINITY/INPUT` and deliverables in `AUTOCLIP_INFINITY/OUTPUT`.
- Staging Worker/D1 must never target production resources. Verify exact target identifiers and workflow guards before any deployment-related change.

## Engineering rules

- Keep changes focused and compatible with the existing Python/Node versions and pinned GitHub Actions.
- Add regression tests for bug fixes and safety-sensitive behavior.
- Prefer mocks/in-memory simulations for fault injection. Clearly label simulations; they do not prove external provider semantics.
- Do not claim that Google Drive folder moves, uploads, or promotion are atomic unless tested against the actual provider under an explicitly approved experiment.
- Preserve fail-closed behavior for malformed manifests, uncertain leases, duplicate job IDs, missing checksums, incomplete inventories, and ambiguous remote state.
- Avoid introducing automatic retries for non-idempotent external writes unless the operation has a proven idempotency/reconciliation strategy.
- Keep generated video files out of Git history and ordinary CI artifacts unless explicitly required and approved.

## Validation

For code-only changes, run the narrowest relevant local tests first, then the relevant existing suite. CI must be checked against the exact commit SHA. Do not describe a workflow as passing while it is queued or in progress.

Useful local-only checks (adapt to the files changed):

```bash
python -m unittest scripts.test_cloud_runner -v
python -m unittest scripts.test_staged_upload_simulator -v
python -m unittest scripts.deploy.test_safety_guards -v
node --test bridge/tests/*.test.mjs
```

Do not run commands that require live credentials or contact Drive/Cloudflare/Bridge unless the user has approved the corresponding operation.

## Reporting

Every handoff should state:
- what changed and the commit SHA;
- which tests ran and their exact result;
- whether CI passed on that exact SHA;
- whether any external systems or user data were touched (say so explicitly);
- remaining risks or approvals needed.

Never call the project production-ready solely because CI is green.