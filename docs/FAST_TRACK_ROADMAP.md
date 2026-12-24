# AUTOCLIP INFINITY — FAST TRACK ROADMAP

**Status:** Active project execution plan  
**Created:** 2026-12-24  
**Primary objective:** Deliver a reliable cloud-first MVP that turns one long-form source video into 5–10 useful vertical clips, with accurate subtitles, stored in the dedicated Google Drive output folder and accompanied by a machine-readable job report.

This document is the canonical execution plan for AUTOCLIP INFINITY. Future work should follow it unless the user explicitly changes the priority.

## 1. Definition of MVP success

A complete end-to-end run must:

1. Accept one source video from the dedicated `AUTOCLIP_INFINITY/INPUT` folder.
2. Analyze the source with HARP and identify promising clip segments.
3. Select 5–10 non-duplicate candidates with sensible start/end boundaries.
4. Render vertical MP4 clips in the cloud (not on the user's phone).
5. Generate, synchronize, and burn readable subtitles into each clip.
6. Save final clips under the dedicated `AUTOCLIP_INFINITY/OUTPUT` folder.
7. Produce a job report containing status, source metadata, selected segments, output paths, quality checks, and errors/warnings.
8. Recover safely from retryable failures without creating duplicate jobs or corrupting completed outputs.

**Primary success metric:** usable clips generated automatically and reliably—not number of features, files, or integrations.

## 2. Accelerated execution phases

### Phase 1 — Repository, workflow, and failure audit
- Map the real production path from workflow entry point through scripts, HARP, renderer, storage, and report generation.
- Inspect recent failed/cancelled GitHub Actions runs and identify exact failing steps and root causes.
- Compare relevant branches and identify the safest implementation base.
- Inventory existing components and tests; reuse working code rather than rebuilding it.
- Record risks, missing links, and a prioritized repair list.

**Exit criteria:** one documented, evidence-backed pipeline map and a prioritized list of blockers.

### Phase 2 — Cloud infrastructure stabilization
- Verify cloud runner setup, workflow permissions, dependencies, storage connectivity, and artifact/report handling.
- Ensure video processing and rendering happen in cloud runners only.
- Verify Drive operations are scoped to `AUTOCLIP_INFINITY`.
- Ensure no paid fallback, billing activation, or surprise-charge path is introduced.

**Exit criteria:** repeatable cloud test job can access only the intended project storage and complete its infrastructure checks.

### Phase 3 — Core clipper engine
- Connect source ingestion, media probing, segment selection, rendering, and output validation.
- Reuse mature, compatible open-source components where they materially improve reliability.
- Produce vertical MP4 outputs with consistent resolution, frame rate, audio, and safe framing.
- Keep temporary files isolated from final outputs.

**Exit criteria:** synthetic/test input produces valid vertical clips with a clear job result.

### Phase 4 — HARP intelligence
- Integrate the strongest existing HARP analysis into the real pipeline.
- Combine scene changes, speech/transcription, hook/attention signals, story context, and silence where supported.
- Rank candidate segments and avoid near-duplicate or weak selections.
- Preserve explainable candidate scores and timestamps in the report.
- Mark uncertain analysis honestly; do not present preliminary scores as verified quality.

**Exit criteria:** HARP returns ranked, timestamped candidates that the clipper can consume.

### Phase 5 — End-to-end pipeline integration
- Connect ingestion → HARP → candidate selection → rendering → subtitles → quality checks → Drive output → report.
- Ensure subtitles are synchronized, readable, correctly positioned, and actually present in final rendered clips.
- Validate output metadata and confirm files are readable.

**Exit criteria:** one test job completes the full pipeline and produces inspectable outputs and a report.

### Phase 6 — Queue, recovery, and anti-duplication
- Add stable job IDs, idempotency keys, locking, and duplicate-submission protection.
- Define retryable versus terminal errors.
- Recover interrupted jobs without overwriting valid completed outputs.
- Track job state transitions and clean up only project-owned temporary data under a defined retention policy.

**Exit criteria:** repeated or interrupted test submissions do not create duplicate final outputs or damage completed jobs.

### Phase 7 — Quality and performance
- Test clip boundaries, hook strength, pacing, subtitle timing, audio continuity, vertical crop, and output integrity.
- Measure processing time, resource use, and failure rate.
- Tune candidate selection and rendering settings based on actual test results.
- Prefer a smaller set of strong clips over filling a quota with weak clips.

**Exit criteria:** quality checks pass consistently on representative test material and performance limitations are documented.

### Phase 8 — Monetization readiness
- Prepare campaign-ready output naming, reports, and repeatable batch workflow.
- Verify that outputs meet practical TikTok clip requirements without claiming guaranteed views or earnings.
- Document the user-facing run procedure and known limitations.

**Exit criteria:** the user can submit a source, receive validated clips, and understand the result without manual pipeline repair.

## 3. Execution rules to minimize interruptions

- Work independently on safe, reversible audits, documentation, code improvements, and non-destructive tests.
- Do not ask the user to make routine technical decisions when a safe default can be selected and documented.
- Batch related work and report meaningful milestones instead of stopping for minor confirmations.
- Run independent, non-conflicting audits/tests in parallel when safe.
- Maintain a concise progress log: completed, current blocker, next action, and test evidence.
- Do not claim a phase is complete without its exit criteria and test evidence.
- If a blocker is outside the approved scope, isolate it and continue other safe work.

## 4. Non-negotiable constraints

### Free-first and no surprise charges
- Use components, models, providers, hosting, and storage that can operate within genuinely free usage.
- Finite free quotas are acceptable only when limits are explicit and no paid fallback is configured.
- Never enable billing, paid tiers, paid APIs, credit-card requirements, or automatic paid fallback without explicit approval.
- State clearly when a service's free availability or quota cannot be guaranteed.

### Cloud-first processing
- All video rendering and production media processing must run in the cloud.
- The phone is not a rendering machine and must not be a required processing dependency.
- Do not add Termux-side development or local FFmpeg requirements to the user's phone workflow.
- Keep the local Ubuntu environment lightweight and use it only as a control/development workspace when needed.

### Data and storage safety
- Restrict Google Drive operations to `AUTOCLIP_INFINITY` on the dedicated project account.
- Never access the user's personal Drive account or files outside the project folder.
- Preserve all source files in `INPUT` and all final outputs in `OUTPUT`.
- Do not delete, move, overwrite, or bulk-modify user data.
- Only manage system-owned temporary/job data under a documented retention policy.

### Repository and production safety
- Preserve existing uncommitted local changes; inspect before pulling, resetting, rebasing, or replacing files.
- Use a separate branch/worktree for isolated changes where practical.
- Do not merge to `main`, push release changes, deploy production, alter secrets/permissions, run migrations, or change authentication without explicit approval.
- Do not process a real user video until the user explicitly approves that processing run.
- Use synthetic or designated test assets for development and validation.

### Security
- Never print, paste, commit, or request passwords, OAuth tokens, API keys, or secret values in chat or repository files.
- Keep credentials in approved secret stores and use least-privilege access.
- Treat any workspace password gate in a mobile PRoot environment as a convenience deterrent, not a real security boundary.

## 5. Work prioritization

When choosing the next task, use this order:

1. Fix a verified blocker on the MVP critical path.
2. Connect existing working components that are not yet integrated.
3. Add reliability protections needed for safe repeatable runs.
4. Improve measurable clip quality and runtime.
5. Defer dashboards, multi-project workspace expansion, optional integrations, and cosmetic features until the MVP works.

Do not add features merely because they are interesting. Every task should either remove a demonstrated blocker, satisfy an MVP exit criterion, or measurably improve reliability or clip quality.

## 6. Current progress

- **Phase 1 — Repository, workflow, and failure audit: COMPLETE (2026-12-24).** Read-only audit report: [docs/PHASE1_AUDIT_REPORT.md](PHASE1_AUDIT_REPORT.md).
- Key confirmed blockers: staging rclone OAuth config parse failure; subtitle burn-in missing from main renderer; security audit flags unpinned actions on staging; staging branch is heavily diverged from main.
- Main pipeline foundation and core test suites are present; reuse them rather than rebuilding.

## 7. Next execution step

Proceed to **Phase 2 — Cloud infrastructure stabilization**, then implement the first MVP-critical slice: safely validate the Drive config shape without exposing secrets, followed by subtitle burn-in and synthetic render tests. Do not process a real source video without explicit approval.

Do not assume that a component is integrated merely because its file exists. Trace the actual workflow call chain and use test/run logs as evidence.

The Phase 1 audit report records:
- actual end-to-end workflow map;
- recent CI failures with exact failing steps and root causes;
- existing reusable components and test coverage;
- critical-path blockers ranked by impact;
- safe next implementation steps.

---

**Operating principle:** Move quickly on reversible work, verify before declaring success, protect user data, and stop only when an action crosses an explicit approval boundary.
