# AUTOCLIP INFINITY — Agent Instructions

These instructions apply to every coding agent and assistant working on this repository, including ChatGPT, DeepSeek-based agents, Codex, and code-review agents. The project must remain portable across AI providers; no single assistant is a required runtime dependency.

## First steps for every new agent session

1. Read this file before making changes.
2. Read `README.md`, `PROJECT_STATE.md`, `ARCHITECTURE.md`, and the relevant sections of `RUNBOOK.md`.
3. Inspect the current branch, latest commit, open PR, and CI results. Do not assume an old chat summary is current.
4. Treat GitHub history, tests, and current repository files as the source of truth. If documentation conflicts, report the conflict and correct it in a focused documentation change.
5. Continue from the existing architecture; do not rebuild working components without evidence and a clear reason.

## Project priorities

1. Preserve user data and prevent accidental duplicate processing.
2. Prefer safe, small, reversible changes with focused tests.
3. Keep normal operation fully cloud-only. The user's Android phone must not need Termux, an Android shell, local Python/rclone, a phone-side agent, or a background sync process.
4. Keep staging and production strictly separated.
5. Keep the project AI-provider-agnostic so another coding agent can take over using repository documentation and Git history.
6. Report only actions and test results that were actually verified.

## Mandatory safety boundaries

- Never merge a pull request, deploy a Worker, apply a remote D1 migration, change repository/account permissions, or modify secrets without explicit user approval.
- Never enqueue or claim a task, dispatch a queue-processing workflow, process a real video, or write to Google Drive without explicit user approval for that specific operation.
- Never delete, overwrite, rename, or automatically clean Google Drive INPUT files or final OUTPUT files.
- Do not run workflows with `run_queue=true`, `confirm_processing=true`, or `confirm_drive_upload=true` unless the user explicitly approves that operation.
- Treat ambiguous, partial, or unverifiable Drive uploads as unresolved. Preserve evidence and stop; do not attempt automatic cleanup, overwrite, or promotion.
- Do not expose credentials, tokens, secret values, private user data, or environment files in logs, commits, test output, or generated artifacts.
- Do not add new external apps, dependencies, permissions, services, or AI-provider integrations that require secrets or access changes without user approval.
- Never ask the user to paste an API key, password, token, or OTP into chat. Explain how the user can add secrets through GitHub's secure settings when explicitly authorized.

## Safe autonomous work

Agents may inspect code and workflow configuration, write documentation, implement reversible code changes on an isolated development branch, add deterministic unit tests, run local/mock test suites that do not contact external services, and inspect GitHub Actions results.

Before any action with external side effects, stop and request approval. In particular, distinguish a local/mock test from a live Drive, Cloudflare, Bridge, GitHub permission, secret, or video-processing operation.

## AI-agent interoperability

- A new agent must use this repository's `AGENTS.md`, `PROJECT_STATE.md`, `README.md`, `ARCHITECTURE.md`, and `RUNBOOK.md` as its handoff pack.
- Use a separate branch and a Pull Request for proposed code changes. Do not push experimental changes to the default branch or overwrite another agent's branch.
- Before editing, inspect the latest branch head and relevant file versions. Avoid duplicate work if another agent has already implemented the change.
- Keep commits small and explain intent, risk, and tests. Include exact commit SHA and CI links in handoff notes.
- Run deterministic tests and let GitHub Actions validate the exact commit. A model's own claim that code is correct is not a substitute for tests.
- Do not assume access to ChatGPT memory, another agent's chat history, local files, or connected accounts. Everything needed to resume work must be documented in this repository.
- Treat AI-generated code and review comments as suggestions that require verification. Do not accept or merge changes solely because another agent produced them.
- If a provider-specific integration is proposed (for example DeepSeek API), keep it optional, preserve the current provider fallback behavior, document cost/limits, and request approval before adding API secrets or changing permissions.

## Architecture and data boundaries

- User interface/control: GitHub repository and GitHub Actions UI; browser/mobile access is sufficient for normal operation.
- Compute: GitHub Actions cloud runners and the explicitly approved Bridge/Cloud Runner.
- Bridge/Cloud Runner: lease-aware task coordination and processing; queue polling is opt-in.
- AI Router: optional verification through configured providers with heuristic fallback; missing API credentials must not block the core deterministic pipeline.
- Google Drive: persistent source files in `AUTOCLIP_INFINITY/INPUT` and deliverables in `AUTOCLIP_INFINITY/OUTPUT`.
- Staging Worker/D1 must never target production resources. Verify exact target identifiers and workflow guards before any deployment-related change.
- Legacy CLI or historical Termux code may remain for compatibility, but it is not part of the supported operating path and must never be required on the user's phone.

## Engineering rules

- Keep changes focused and compatible with the existing Python/Node versions and pinned GitHub Actions.
- Add regression tests for bug fixes and safety-sensitive behavior.
- Prefer mocks/in-memory simulations for fault injection. Clearly label simulations; they do not prove external provider semantics.
- Do not claim that Google Drive folder moves, uploads, or promotion are atomic unless tested against the actual provider under an explicitly approved experiment.
- Preserve fail-closed behavior for malformed manifests, uncertain leases, duplicate job IDs, missing checksums, incomplete inventories, and ambiguous remote state.
- Avoid introducing automatic retries for non-idempotent external writes unless the operation has a proven idempotency/reconciliation strategy.
- Keep generated video files out of Git history and ordinary CI artifacts unless explicitly required and approved.

## Validation

For code changes, run the narrowest relevant local tests first, then the relevant existing suite. CI must be checked against the exact commit SHA. Do not describe a workflow as passing while it is queued or in progress.

Useful local-only checks (adapt to the files changed):

```bash
python -m unittest scripts.test_cloud_runner -v
python -m unittest scripts.test_staged_upload_simulator -v
python -m unittest scripts.deploy.test_safety_guards -v
node --test bridge/tests/*.test.mjs
```

Do not run commands that require live credentials or contact Drive/Cloudflare/Bridge unless the user has approved the corresponding operation.

## Reporting

Every handoff must state:
- what changed and the commit SHA;
- which tests ran and their exact result;
- whether CI passed on that exact SHA;
- whether any external systems or user data were touched (say so explicitly);
- remaining risks or approvals needed.

Never call the project production-ready solely because CI is green.
