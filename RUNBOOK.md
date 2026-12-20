# AUTOCLIP INFINITY — Operations Runbook

**Version:** v1.0
**Audience:** operator (you)
**Related:** [README.md](README.md), [ARCHITECTURE.md](ARCHITECTURE.md)

## Prerequisites Check

Run before first use (read-only):

    python3 --version      # expect 3.11+
    rclone version         # expect v1.60+
    ffmpeg -version        # expect 6.0+
    git --version          # any recent
    rclone listremotes     # expect: gdrive:

## First-Time Setup

### 1. Clone repo (if not already)

    cd ~
    git clone https://github.com/zianrm36-netizen/autoclip-infinity.git
    cd autoclip-infinity

### 2. Create `.env` with API keys

    cp .env.example .env
    # Edit .env with real keys (use hidden input — see below)

**Safe way to fill keys (hidden input, no shell history):**

    cd ~/autoclip-infinity && python3 - <<'PY'
    import getpass
    from pathlib import Path
    REQUIRED = [
        ("GROQ_API_KEY", "gsk_"),
        ("GEMINI_API_KEY", "AIza"),
        ("OPENROUTER_API_KEY", "sk-or-v1-"),
        ("GITHUB_TOKEN", "ghp_"),
    ]
    lines = ["# AUTOCLIP INFINITY — local secrets (DO NOT COMMIT)"]
    for k, prefix in REQUIRED:
        v = getpass.getpass(f"{k} (hidden): ").strip()
        if v:
            lines.append(f"{k}={v}")
    Path(".env").write_text("\n".join(lines) + "\n")
    Path(".env").chmod(0o600)
    print("OK: .env written")
    PY

### 3. Verify keys (live smoke test)

    cd ~/autoclip-infinity
    python3 scripts/router_smoke.py
    # Expect: ALL PROVIDERS OK (3/3)

### 4. GitHub Secrets (for cloud AI verify — optional)

Without these, cloud pipeline runs heuristic-only (still works, less accurate):

1. Open https://github.com/zianrm36-netizen/autoclip-infinity/settings/secrets/actions
2. Add: `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`
3. (Existing) `RCLONE_CONFIG_CONTENT` — already set from earlier

## Daily Use — Submit → Status → Fetch

### Submit a video

    cd ~/autoclip-infinity
    python3 scripts/autoclip_cli.py submit ~/storage/shared/AUTOCLIP/INPUT/video.mov

Expected output:
    [1/2] Uploading video.mov -> gdrive:AUTOCLIP_INFINITY/INPUT/video.mov
      OK: uploaded
    [2/2] Triggering cloud-full-pipeline.yml (job_id=AUTO-20261220-153000)...
      OK: job AUTO-20261220-153000 triggered

Custom job_id:
    python3 scripts/autoclip_cli.py submit video.mov --job-id MY-PROJECT-001

### Check status

    python3 scripts/autoclip_cli.py status              # recent GitHub runs
    python3 scripts/autoclip_cli.py status <job_id>     # specific job

### Fetch results (when run is complete)

    python3 scripts/autoclip_cli.py fetch <job_id>
    # Output lands in ~/storage/shared/AUTOCLIP/OUTPUT/{job_id}/PIPELINE/
    # Override: --output /custom/path

### List all jobs

    python3 scripts/autoclip_cli.py list

## Running Tests

### Full suite (169 tests)

    # 1. Router (43)
    python3 -m unittest discover -s router/tests -t . -b

    # 2. Story Analyzer (26)
    python3 -m unittest discover -s scripts/harp_v3 -t . -b

    # 3. Pipeline (65)
    python3 -m unittest discover -s scripts/pipeline -t . -b

    # 4. CLI (35)
    python3 -m unittest -b scripts/test_autoclip_cli.py

### Live smoke tests (real APIs, needs .env)

    python3 scripts/router_smoke.py               # 3 providers live check
    python3 scripts/router_live_failover_test.py  # 4 failover scenarios

## Troubleshooting

### `ERROR: GITHUB_TOKEN not set`

Add `GITHUB_TOKEN=ghp_...` to `.env`. Token must be Classic PAT with `workflow` scope.

### `router_smoke.py` → `401` / `auth_error`

Key invalid or expired. Regenerate at provider console, update `.env`.

### `ai_verified=false, fallback_reason=parse_error`

AI response truncated or malformed. Check:
- `router/adapters/openai_compat.py` has `"max_tokens": 4096`
- `router/adapters/gemini.py` has `maxOutputTokens: 4096` + `responseMimeType`
- stderr shows `[ai_verifier DEBUG]` preview of response

### `ai_verified=false, fallback_reason=router_error`

All providers failed. Check `.env` keys + run `router_smoke.py`. Pipeline still completes with heuristic fallback.

### Cloud workflow fails at "Verify required secrets"

Add `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` to GitHub Secrets (settings/secrets/actions).

### `ffmpeg not found` in pipeline

Install ffmpeg: `pkg install ffmpeg` (Termux). Cloud runner has ffmpeg preinstalled.

### `rclone` upload fails

Check Drive config: `rclone listremotes` → should show `gdrive:`. Reconfigure with `rclone config`.

### State file corrupt (`.autoclip_jobs.json`)

Graceful fallback — router returns empty state (no crash). Delete file if needed:
`rm ~/.autoclip_jobs.json`

## Maintenance

### Update AI keys (rotate every 90 days)

Use hidden input script from First-Time Setup section. `.env` is chmod 600, gitignored.

### Update provider order

Edit `.env`: `AI_ROUTER_ORDER=gemini,groq,openrouter` (comma-separated).

### Clean test artifacts

    rm -rf ~/m7_e2e*     # temp e2e output dirs (regenerable)

### Update docs after important changes

Update `PROJECT_STATE.md` after each milestone step (rule #6).

## Emergency

### All AI providers down

Pipeline automatically falls back to heuristic-only (`ai_verified=false`). Clips still rendered. Safe.

### Accidental `.env` exposure

1. Rotate all keys at provider consoles immediately
2. Update `.env` with new keys
3. Verify: `python3 scripts/router_smoke.py`
4. If committed to git: use `git filter-repo` (manual — contact repo owner)

### Local storage full

Check: `df -h ~/storage/shared`. Cleanup:
- Test dirs: `~/m7_e2e*`
- Old OUTPUT: check `~/storage/shared/AUTOCLIP/OUTPUT/`
- Local INPUT (keep only active video)
