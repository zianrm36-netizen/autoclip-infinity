# AUTOCLIP INFINITY

Cloud-operated, free-first AI video clipping pipeline. GitHub Actions is the execution engine; Google Drive is the media store. Termux is an optional mobile control surface, not a video-processing runtime. Codespaces is an optional development gateway.

## Latest continuation — 2026-12-28

- **Staging head:** `5570c8b73b1fd30e8108ff759c3c5d9a9120750b` plus subsequent installer/docs commits. Workspace Hub and AI Studio tests passed on the current installer commit in [run #52336638788](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52336638788).
- **Drive scope fix:** PR [#224](https://github.com/zianrm36-netizen/autoclip-infinity/pull/224) and [#225](https://github.com/zianrm36-netizen/autoclip-infinity/pull/225) merged. Both `main` and staging now inventory only `AUTOCLIP_INFINITY/INPUT`; Drive OUTPUT is not enumerated by the preflight.
- **Self-dispatch proof:** owner-guarded staging relay [run #52335341549](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52335341549) successfully dispatched Cloud Runner [run #52335372207](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52335372207). Queue claim and video processing were intentionally skipped in that smoke test.
- **Encrypted full-pipeline relay:** `.github/workflows/staging-full-pipeline-dispatch-relay.yml` is prepared to dispatch the exact previously approved INPUT source with `confirm_processing=true` and `confirm_drive_upload=false`. It refuses to dispatch unless `AUTOCLIP_CLIENT_PUBLIC_KEY_B64` contains a valid Termux public key.
- **Termux bootstrap:** the updated one-link installer generates the GPG keypair locally and publishes only the public key as the repository variable. The private key remains in Termux. The updated installer does not run a render or write to Drive.
- **Production readiness:** not yet claimed. Relay attempt [run #52336863961](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52336863961) failed closed because repository variable `AUTOCLIP_CLIENT_PUBLIC_KEY_B64` is not yet configured; the FULL PIPELINE dispatch step was skipped, so no source was processed. The updated one-link Termux installer now generates the device keypair locally and publishes only its public key. After that one-time device setup, the relay can be retriggered. No Drive OUTPUT upload or production deployment has occurred.

## Current status — 2026-12-28

**Engineering hardening is green; production readiness is not yet claimed.**

- **Main code baseline after docs PR #201 (before this status refresh):** `85d9948ac1b731fb99471b9618d42a53d6b0f3fa`
- **Staging code baseline after PR #205 (before this docs-only PR):** `6bcc498dcac9e3a0263624e3aa6ca75749157f85`
- **Main security/CI:** PRs [#196](https://github.com/zianrm36-netizen/autoclip-infinity/pull/196), [#198](https://github.com/zianrm36-netizen/autoclip-infinity/pull/198), [#200](https://github.com/zianrm36-netizen/autoclip-infinity/pull/200), [#202](https://github.com/zianrm36-netizen/autoclip-infinity/pull/202), and docs PRs [#201](https://github.com/zianrm36-netizen/autoclip-infinity/pull/201) and [#206](https://github.com/zianrm36-netizen/autoclip-infinity/pull/206) merged. PR #202 archived production and main-branch staging Cloudflare Worker/D1 deployment workflows. Full Test Suite, Actionlint, HARP tests, Bridge Tests, and Workflow Quality/Security Audit all passed on main code baseline `4977e0e` before docs-only PRs.
- **Staging pipeline:** PRs [#193](https://github.com/zianrm36-netizen/autoclip-infinity/pull/193), [#194](https://github.com/zianrm36-netizen/autoclip-infinity/pull/194), [#197](https://github.com/zianrm36-netizen/autoclip-infinity/pull/197), [#199](https://github.com/zianrm36-netizen/autoclip-infinity/pull/199), and [#203](https://github.com/zianrm36-netizen/autoclip-infinity/pull/203), [#204](https://github.com/zianrm36-netizen/autoclip-infinity/pull/204), [#205](https://github.com/zianrm36-netizen/autoclip-infinity/pull/205) merged. PR #203 archived the staging Cloudflare Worker/D1 deployment workflow; PR #204 updated its regression contract; PR #205 archived the remaining production-deploy and Drive-test workflows from staging. No Cloudflare deployment workflow remains active on either branch. Pipeline Tests, Bridge Tests, Cloud Runner validation, Actionlint, and Workflow Quality/Security Audit all passed on staging head `6bcc498d`.
- **Relay smoke:** owner-only GitHub Issues Relay run [#52136541507](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52136541507) succeeded. Staging full-pipeline run [#64](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52136558193) was correctly **skipped** because both processing and Drive-upload consents were false.
- **Latest real-source result:** full-pipeline run [#62](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52121446429) downloaded and transcribed a real source, rendered a vertical MP4, and passed technical media checks. Adaptive AI QC returned `review` after a `ValueError`; Editing Director was unavailable. The clip was not published and no Drive OUTPUT upload occurred. PR #194 adds bounded schema-repair retries and diagnostics, but this fix still needs a fresh real-source verification run.

- **Current readiness PR:** [#222](https://github.com/zianrm36-netizen/autoclip-infinity/pull/222) remains an open draft on `work/production-readiness-roadmap`, not merged. It raises the candidate ceiling to 20, reviews every rendered clip in bounded QC batches of five, connects Termux RENDER to the guarded staging workflow, and lets users explicitly apply saved AI Producer blueprints.
- **Latest CI evidence:** Pipeline Tests [run #52228816519](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52228816519) passed (280 pipeline/verifier/renderer tests plus the remaining Cloud Runner/recovery suites); Workspace Hub and AI Studio [run #52228816330](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52228816330) passed (71 tests); Workflow Quality/Security [run #52228816329](https://github.com/zianrm36-netizen/autoclip-infinity/actions/runs/52228816329) passed Zizmor and Actionlint. All three runs cover head `93ec5ecebe377eac1af728fb08365ada29e5847e`.
- **Campaign controls:** text briefs pasted into AI Producer Chat can define exact required/prohibited phrases, CTA, hashtags, platform, and a 25–60 second duration cap. Phrase/duration rules are enforced before render; caption metadata is written to `campaign_caption.txt`. PDF/image brief ingestion and broader semantic/visual compliance are not implemented.
- **Validation boundary:** renderer integration uses generated synthetic media and deterministic test AI, including campaign-rule pass/block checks. The PR adds a performance report, but no real-source benchmark or 60-minute-under-10-minute result exists. Live provider reliability, on-device Termux testing, and Drive OUTPUT publication remain unverified.

## Active architecture

- **Execution:** GitHub Actions cloud runners; no local Android video processing.
- **Storage:** dedicated Google Drive `AUTOCLIP_INFINITY/INPUT` and `OUTPUT`.
- **AI:** dynamic, free-first provider routing with bounded fallback and response validation. The real-video workflow can route dynamically across Groq, Gemini, OpenRouter, and Z.AI when their keys are configured. Provider availability, health, and response validity are evaluated per run; no paid service may be activated without separate approval.
- **Editorial:** AI-first discovery, HARP Hook/Attention/Reveal/Payoff policy, evidence verification, Editing Director, FFmpeg 720×1280 rendering, FFprobe/FFmpeg integrity checks, and post-render Adaptive QC.
- **Candidate/QC capacity:** the PR #222 draft sets a maximum discovery target of 20 candidates (not a forced quota) and reviews the full rendered inventory in bounded batches of five. This behavior is CI-verified on the PR branch only, pending merge.
- **Mobile control:** Termux is optional mobile remote-control tooling. PR #222 adds a native video picker and consent-gated RENDER dispatch, plus optional saved AI Producer blueprint application; this remains PR-branch-only pending merge and real-device testing. Codespaces is optional for development. Cloudflare dashboard/Zero Trust/D1 is not part of the active operating path; production and staging Worker/D1 deploy workflows are archived pending separate explicit approval.

## Safety and execution rules

- `.github/workflows/cloud-full-pipeline.yml` is manual-only on staging. Real processing requires `confirm_processing=true`; Drive OUTPUT writing separately requires `confirm_drive_upload=true`.
- Scheduled INPUT intake is **read-only inventory only**. It does not download, transcribe, render, or process video.
- The staging Bridge queue runner requires a manual dispatch, `run_queue=true`, both separate consents, and one exact Bridge task UUID. It cannot claim arbitrary FIFO tasks.
- The main-branch staging Bridge dispatch is manual-only, requires an exact source filename/job ID, and has the same separate consent gates.
- Legacy HARP v2 clip-engine, single-provider transcription, and old Drive-test workflows are archived outside `.github/workflows`; they cannot be dispatched as active Actions workflows.
- No production deployment, paid service activation, or Drive OUTPUT write is authorized by CI success.

## Run the approved full pipeline

1. Place the exact source video in `AUTOCLIP_INFINITY/INPUT/`.
2. Open **Actions → AUTOCLIP INFINITY FULL PIPELINE** on `cloud-agent-integration-staging`.
3. Enter the exact filename, unique job ID, and language.
4. Set `confirm_processing=true` only when you approve downloading and processing that exact source.
5. Set `confirm_drive_upload=true` only when you separately approve writing the generated output to Drive OUTPUT.
6. Review the workflow logs and artifacts. A successful workflow is not enough: the rendered MP4 must exist and Adaptive QC must be `passed`.

The owner-only GitHub Issues Relay can safely dispatch a preflight with both consent flags false. See [docs/GITHUB_ISSUES_RELAY.md](docs/GITHUB_ISSUES_RELAY.md).

## Provider and storage configuration

The primary Drive bootstrap uses the split secrets `RCLONE_REFRESH_TOKEN`, `RCLONE_CONFIG_ID`, and `RCLONE_CONFIG_SECRET`, and locks the `gdrive:` remote to the dedicated AUTOCLIP root. The optional Bridge queue path additionally requires `BRIDGE_STAGING_SHARED_SECRET`. AI provider keys are optional; if no valid eligible provider is available, the pipeline must fail closed rather than fabricate candidates or QC approval.

## Remaining release gates

1. Re-run the exact real source after PR #194 with current explicit processing consent and confirm Editing Director recovery plus Adaptive QC `PASS`.
2. Inspect the generated MP4, subtitles, duration, audio/video integrity, and QC report—not just the Actions conclusion.
3. Only after QC passes, request separate explicit consent before any Drive OUTPUT write and verify the uploaded files by identity/hash.
4. Production deployment remains a separate future decision and is not authorized.

## Project documentation

- [Current project state and verification log](PROJECT_STATE.md)
- [Architecture](ARCHITECTURE.md)
- [Runbook](RUNBOOK.md)
- [Master plan](MASTER_PLAN.md)
- [AI Editorial Engine](docs/AI_EDITORIAL_ENGINE.md)
- [GitHub Issues Relay](docs/GITHUB_ISSUES_RELAY.md)
- [One-link Termux guide](docs/TERMUX_ONE_LINK_GUIDE.md)
- [AI Producer Studio release guide](docs/AI_PRODUCER_STUDIO_RELEASE_1_0.md)
