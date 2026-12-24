# AUTOCLIP INFINITY — Phase 1 Audit Report

**Audit date:** 2026-12-24  
**Scope:** Read-only GitHub repository, workflow, test, and recent Actions audit  
**Production branch reviewed:** main

## Executive result

The repository already contains a usable cloud-first pipeline foundation. Rebuilding it would waste time. The shortest route is to stabilize the existing main-branch pipeline and connect the missing quality requirements.

Current main pipeline:

Google Drive INPUT → GitHub Actions → FFmpeg audio extraction → Whisper Large-v3-Turbo → HARP Story Analyzer v3.2 → optional AI Router verification → FFmpeg vertical rendering → Google Drive OUTPUT/{job_id}/PIPELINE + report/artifact.

Main workflow: .github/workflows/cloud-full-pipeline.yml.

## 1. Existing reusable components

| Component | Location | Audit observation |
|---|---|---|
| Cloud transcription | .github/workflows/cloud-full-pipeline.yml | Whisper Large-v3-Turbo runs on GitHub-hosted Ubuntu; source video is downloaded from Drive INPUT. |
| HARP Story Analyzer v3.2 | scripts/harp_v3/ | Transcript/SRT-based heuristic categories: HOOK, ATTENTION, REVEAL, PAYOFF, CTA; builds story sequences. |
| AI Router | router/ | Optional Groq/Gemini/OpenRouter adapters with fallback behavior; heuristic-only mode is used when no keys are available. |
| AI candidate verifier | scripts/pipeline/ai_verifier.py | Optional batch verification; pipeline preserves heuristic candidates on verifier fallback. |
| Cloud renderer | scripts/pipeline/renderer.py | FFmpeg vertical crop to 720x1280, H.264/AAC; default maximum 5 clips. |
| Pipeline orchestrator | scripts/pipeline/full_pipeline.py | Connects SRT parsing, HARP, optional verification, rendering, and JSON reporting. |
| Visual HARP v2 experiment | .github/workflows/cloud-clip-engine.yml and scripts/harp/ | Separate visual/scene-based candidate path; currently a three-test-clip workflow, not the transcript-aware full pipeline. |
| Bridge / queue / recovery | staging branch additions under bridge/ and scripts/cloud_runner.py | Substantial work exists on a divergent staging branch; it is not safe to merge wholesale. |

## 2. CI and branch findings

### Test status observed on 2026-12-24

On the roadmap documentation branch, GitHub Actions reported:
- AUTOCLIP Cloud Workflow Lint: **success**
- AUTOCLIP HARP Unit Tests: **success**
- AUTOCLIP INFINITY Full Test Suite: **success**
- Workflow Quality and Security Audit: **failure status reported**, but that run exposed zero jobs through the GitHub Jobs API; do not infer its cause from that run alone.

A separate staging-branch security-audit run exposed a concrete failure:
- cloud-runner-adv150-staging.yml had three unpinned action references: actions/checkout@v4, actions/setup-python@v5, and actions/upload-artifact@v4.
- zizmor also warned that checkout credential persistence was not disabled.
- The actionlint job passed; the zizmor audit job failed with exit code 14.

### Staging ADV150 E2E failure

Run 51599388710 failed during the read-only Drive INPUT preflight. rclone reported:

drive: failed when making oauth client: failed to create oauth client: unexpected end of JSON input

The workflow reached the source check but could not initialize the Google Drive OAuth client. This points to malformed/incomplete rclone token configuration in the secret-provided config or its serialization. It does not prove the account itself is invalid. Do not print or expose the secret; diagnose with a redacted structure/JSON validity check and compare the expected rclone config shape.

### Branch divergence

cloud-agent-integration-staging is 447 commits ahead and 43 commits behind main (diverged). It contains significant additional work (Bridge, cloud runner, recovery, quality gate, staged uploads) and also removes/replaces several main workflows. Do not merge this branch wholesale or rebase it into main as a shortcut. Review only the specific changes required by the MVP and port them selectively after compatibility and tests are established.

## 3. Confirmed MVP gaps on main

1. **Subtitles are not burned into rendered clips.** The main renderer's FFmpeg command applies only scale/crop, H.264, and AAC. It does not pass an SRT/ASS subtitle filter or subtitle file. The full pipeline writes a transcript SRT but the final MP4 does not embed/burn it.
2. **Current output target is 5 clips, not 5–10.** renderer.py defaults to DEFAULT_MAX_CLIPS = 5; the pipeline's default is also 5.
3. **HARP's main path is transcript-heuristic, not full visual/story intelligence.** The full pipeline uses HARP v3.2 SRT analysis. The visual HARP v2 path is separate and not fused into candidate scoring in the main workflow.
4. **The main renderer is basic.** It center-crops to 9:16; no subject-aware reframing, visual quality scoring, or post-render subtitle/clip validation is evident in the main renderer.
5. **Operational docs are stale/inconsistent.** README describes eight workflows while the current main tree contains more. PROJECT_STATE.md still contains older contradictory milestone/status notes and references Termux/local paths despite the current cloud-only operating direction.

## 4. Strengths to preserve

- Main full-pipeline workflow has a unique job ID input, concurrency grouping, Drive quota preflight, and refusal to overwrite an existing output job folder.
- Cloud rendering and transcription are already used; no local phone FFmpeg or Termux development is needed.
- Full test suite, HARP tests, and workflow lint all passed on the roadmap branch at audit time.
- Existing modules and fixtures offer a practical base for deterministic synthetic tests.
- The separate visual clip engine previously produced test outputs, so preserve it as a test/analysis path while avoiding confusion with the production full pipeline.

## 5. Prioritized blockers and recommended action

| Priority | Blocker | Next action |
|---|---|---|
| P0 | Google Drive OAuth config fails in staging E2E | Add redacted config-shape validation; compare the RCLONE_CONFIG_CONTENT secret format with the expected rclone config; do not change secrets without approval. |
| P0 | Final MP4 has no subtitles | Extend renderer to accept subtitle path/style and burn subtitles; add synthetic FFmpeg integration test and verify subtitles are visible. |
| P1 | Pipeline uses only transcript HARP v3.2 | Define a normalized candidate schema and selectively fuse visual signals only after proving timestamps and scoring compatibility. |
| P1 | Quality/security audit failure | Pin every external action to a reviewed full commit SHA and set persist-credentials: false; re-run zizmor. |
| P1 | Staging branch is highly divergent | Selectively review/port only useful queue, recovery, and quality-gate changes; no wholesale merge. |
| P2 | Output cap is 5 and may be too rigid | Keep 5 as safe default initially; tune toward 5–10 only after quality checks demonstrate enough strong candidates. |
| P2 | Docs/status inconsistent | Update README and PROJECT_STATE after pipeline behavior is verified. |

## 6. Safety and execution decision

- Keep main unchanged until a focused implementation branch is ready.
- Keep the roadmap and audit documents on the documentation branch for now.
- Do not alter GitHub secrets, Cloudflare configuration, OAuth grants, Drive permissions, or production deployment.
- Do not trigger a real ADV150 processing job yet. Use synthetic fixtures and test assets until the user explicitly approves a real-video run.
- Preserve Drive INPUT and final OUTPUT.
- Keep all media processing on cloud runners and maintain free-first operation without paid fallback.

## Phase 1 conclusion

**Audit is complete for the repository's main pipeline path and the key recent failures.** The production foundation is present; the next critical implementation slice should be:

1. Fix and validate the Drive config format in a safe staging-only way (without exposing secrets).
2. Add subtitle burn-in and subtitle timing/visibility validation to the main renderer.
3. Add end-to-end synthetic tests for the complete main pipeline.
4. Then selectively integrate visual candidate signals and queue/recovery improvements.

Do not spend time building a new clipper engine or a new dashboard before these blockers are resolved.
