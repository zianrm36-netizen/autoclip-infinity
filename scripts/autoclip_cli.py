#!/usr/bin/env python3
"""AUTOCLIP INFINITY CLI — submit, status, fetch, list cloud pipeline jobs."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

DEFAULT_REPO = "zianrm36-netizen/autoclip-infinity"
DEFAULT_WORKFLOW = "cloud-full-pipeline.yml"
DEFAULT_REF = "cloud-agent-integration-staging"
DEFAULT_LANGUAGE = "id"
DRIVE_REMOTE = "gdrive:AUTOCLIP_INFINITY"
JOBS_FILE = Path.home() / ".autoclip_jobs.json"
REPO_ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path: Path | None = None) -> int:
    """Load .env file into os.environ. Returns count loaded."""
    path = path or (REPO_ROOT / ".env")
    if not path.exists():
        return 0
    count = 0
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ[k.strip()] = v.strip()
        count += 1
    return count


def load_jobs() -> dict[str, Any]:
    """Load jobs from ~/.autoclip_jobs.json. Returns {job_id: job_dict}."""
    if not JOBS_FILE.exists():
        return {}
    try:
        data = json.loads(JOBS_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def save_jobs(jobs: dict[str, Any]) -> None:
    """Atomic save via tmp+replace."""
    tmp = JOBS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(jobs, indent=2, ensure_ascii=False))
    tmp.replace(JOBS_FILE)


def record_job(job_id: str, **fields: Any) -> dict[str, Any]:
    """Upsert a job record."""
    jobs = load_jobs()
    existing = jobs.get(job_id, {})
    existing.update(fields)
    existing["updated_at"] = datetime.now(timezone.utc).isoformat()
    if "created_at" not in existing:
        existing["created_at"] = existing["updated_at"]
    jobs[job_id] = existing
    save_jobs(jobs)
    return existing


def get_job(job_id: str) -> dict[str, Any] | None:
    """Retrieve a job record."""
    jobs = load_jobs()
    return jobs.get(job_id)


def _get_github_token() -> str:
    """Prefer the saved GitHub CLI login; use environment tokens as CI fallback."""
    env = os.environ.copy()
    env.pop("GITHUB_TOKEN", None)
    env.pop("GH_TOKEN", None)

    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
            env=env,
        )
        token = result.stdout.strip()
        if token:
            return token
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        pass

    token = (
        os.environ.get("GITHUB_TOKEN", "").strip()
        or os.environ.get("GH_TOKEN", "").strip()
    )
    if token:
        return token

    raise SystemExit(
        "ERROR: GitHub authentication unavailable. "
        "Run `gh auth login` once, or set GITHUB_TOKEN in CI."
    )


def get_config() -> dict[str, str]:
    """Load config using saved GitHub CLI login or CI environment token."""
    return {
        "github_token": _get_github_token(),
        "github_repo": os.environ.get("GITHUB_REPO", DEFAULT_REPO).strip(),
        "drive_remote": os.environ.get("DRIVE_REMOTE", DRIVE_REMOTE).strip(),
    }


def _gh_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def github_trigger_workflow(
    token: str,
    repo: str,
    workflow: str,
    ref: str,
    inputs: dict[str, str],
    timeout_s: float = 30.0,
) -> tuple[bool, str]:
    """POST workflow_dispatch. Returns (ok, message)."""
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"
    try:
        resp = requests.post(
            url,
            headers=_gh_headers(token),
            json={"ref": ref, "inputs": inputs},
            timeout=timeout_s,
        )
    except requests.RequestException as exc:
        return False, f"network error: {type(exc).__name__}"
    if resp.status_code in (200, 204):
        return True, ""
    return False, f"HTTP {resp.status_code}: {resp.text[:300]}"


def github_list_runs(
    token: str,
    repo: str,
    workflow: str,
    per_page: int = 10,
    timeout_s: float = 30.0,
) -> list[dict[str, Any]]:
    """List recent workflow runs. Returns list of run dicts."""
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs"
    try:
        resp = requests.get(
            url,
            headers=_gh_headers(token),
            params={"event": "workflow_dispatch", "per_page": per_page},
            timeout=timeout_s,
        )
    except requests.RequestException:
        return []
    if resp.status_code != 200:
        return []
    try:
        data = resp.json()
        return data.get("workflow_runs", []) or []
    except ValueError:
        return []


def rclone_upload(local_path: Path, drive_target: str) -> tuple[bool, str]:
    """Upload only to a verified-empty Drive destination; never overwrite."""
    if not local_path.exists():
        return False, f"local file not found: {local_path}"
    target = str(drive_target).rstrip("/")
    if "/" not in target:
        return False, "Drive destination must include an explicit parent folder"
    parent, filename = target.rsplit("/", 1)
    if not parent or not filename:
        return False, "invalid Drive destination; refusing upload"
    try:
        listing = subprocess.run(
            ["rclone", "lsf", parent, "--files-only"],
            capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        return False, "Drive destination preflight timeout; refusing upload"
    except FileNotFoundError:
        return False, "rclone not found in PATH"
    if listing.returncode != 0:
        return False, (listing.stderr or "Drive destination preflight failed; refusing upload")[:300]
    if filename in listing.stdout.splitlines():
        return False, f"Drive destination already exists: {target}; refusing to overwrite"
    try:
        result = subprocess.run(
            ["rclone", "copyto", "--immutable", str(local_path), target],
            capture_output=True, text=True, timeout=300,
        )
    except subprocess.TimeoutExpired:
        return False, "rclone upload timeout"
    except FileNotFoundError:
        return False, "rclone not found in PATH"
    if result.returncode != 0:
        return False, (result.stderr or "unknown rclone error")[:300]
    return True, ""


def rclone_download(drive_source: str, local_dir: Path) -> tuple[bool, str]:
    """Download from Drive source into local_dir."""
    local_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            ["rclone", "copy", drive_source, str(local_dir)],
            capture_output=True, text=True, timeout=300,
        )
    except subprocess.TimeoutExpired:
        return False, "rclone download timeout"
    except FileNotFoundError:
        return False, "rclone not found in PATH"
    if result.returncode != 0:
        return False, (result.stderr or "unknown rclone error")[:300]
    return True, ""


def _validate_job_id(job_id: str) -> bool:
    """Match the full-pipeline workflow's bounded, path-safe job ID rule."""
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", job_id))


def _generate_job_id() -> str:
    """Generate unique job ID."""
    return f"AUTO-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"


def cmd_submit(args) -> int:
    if getattr(args, "confirm_source_upload", False) is not True:
        print("ERROR: source upload not approved; pass --confirm-source-upload.")
        return 1
    if getattr(args, "confirm_processing", False) is not True:
        print("ERROR: video processing not approved; pass --confirm-processing.")
        return 1
    if getattr(args, "confirm_drive_upload", False) is not True:
        print("ERROR: Drive OUTPUT upload not approved; pass --confirm-drive-upload.")
        return 1

    video_path = Path(args.video).expanduser().resolve()
    if not video_path.exists():
        print(f"ERROR: video not found: {video_path}")
        return 1
    job_id = args.job_id or _generate_job_id()
    if not _validate_job_id(job_id):
        print(f"ERROR: invalid job_id (allowed: A-Za-z0-9._-): {job_id}")
        return 1

    cfg = get_config()

    drive_input = f"{cfg['drive_remote']}/INPUT/{video_path.name}"
    print(f"[1/2] Uploading {video_path.name} -> {drive_input}")
    ok, err = rclone_upload(video_path, drive_input)
    if not ok:
        print(f"ERROR: upload failed: {err}")
        return 1
    print("  OK: uploaded")

    print(f"[2/2] Triggering {DEFAULT_WORKFLOW} (job_id={job_id})...")
    inputs = {
        "job_id": job_id,
        "video_file": video_path.name,
        "language": args.language,
        "confirm_processing": "true",
        "confirm_drive_upload": "true",
    }
    ok, err = github_trigger_workflow(
        cfg["github_token"], cfg["github_repo"], DEFAULT_WORKFLOW, DEFAULT_REF, inputs,
    )
    if not ok:
        print(f"ERROR: trigger failed: {err}")
        record_job(job_id, video=video_path.name, status="trigger_failed", error=err)
        return 1

    record_job(
        job_id,
        video=video_path.name,
        language=args.language,
        status="triggered",
        drive_output=f"{cfg['drive_remote']}/OUTPUT/{job_id}/PIPELINE",
    )
    print(f"  OK: job {job_id} triggered")
    print(f"\nTrack with: autoclip status {job_id}")
    print(f"Fetch with: autoclip fetch {job_id}")
    return 0


def _validate_youtube_url(url: str) -> bool:
    """Accept only a single HTTPS YouTube video URL; workflow performs deeper checks."""
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    allowed_hosts = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() in allowed_hosts
        and not parsed.username
        and not parsed.password
    )


def _confirm_import_action(prompt: str) -> bool:
    """Require an explicit interactive yes; EOF and every other answer fail closed."""
    try:
        answer = input(f"{prompt} [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer == "y"


def cmd_import_url(args) -> int:
    """Ask for three independent approvals, then dispatch the cloud importer."""
    import re

    url = args.video_url.strip()
    if not _validate_youtube_url(url):
        print("ERROR: provide one HTTPS URL from youtube.com or youtu.be.")
        return 1

    import_id = args.import_id or f"YT-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", import_id):
        print("ERROR: invalid import ID (allowed: A-Za-z0-9._-; max 80 chars).")
        return 1

    # This CLI is intentionally a controller: download and Drive upload stay on
    # the consent-gated GitHub-hosted runner, not inside the Codespace.
    if not _confirm_import_action("Approve inspecting metadata and downloading this video?"):
        print("Cancelled before any GitHub dispatch.")
        return 1
    if not _confirm_import_action("Do you own this video or have permission to download and process it?"):
        print("Cancelled: rights/permission confirmation was not given.")
        return 1
    if not _confirm_import_action("Approve uploading the downloaded file to Google Drive AUTOCLIP_INFINITY/INPUT?"):
        print("Cancelled before any GitHub dispatch.")
        return 1

    cfg = get_config()
    if cfg["github_repo"] != DEFAULT_REPO:
        print(f"ERROR: YouTube importer is locked to {DEFAULT_REPO}; refusing repo override.")
        return 1

    workflow = "youtube-url-import-launcher.yml"
    inputs = {
        "video_url": url,
        "import_id": import_id,
        "confirm_import": "true",
        "confirm_rights": "true",
        "confirm_drive_upload": "true",
    }
    print(f"Dispatching {workflow} on main (import_id={import_id})...")
    ok, err = github_trigger_workflow(
        cfg["github_token"], DEFAULT_REPO, workflow, "main", inputs,
    )
    if not ok:
        print(f"ERROR: GitHub dispatch failed: {err}")
        return 1

    record_job(
        import_id,
        source_url=url,
        status="import_dispatched",
        workflow=workflow,
        workflow_ref="main",
        drive_input="gdrive:INPUT",
        pipeline_started=False,
    )
    print("OK: import workflow dispatched. Download/upload runs in GitHub Actions, not this Codespace.")
    print(f"Track it in GitHub Actions: https://github.com/{DEFAULT_REPO}/actions/workflows/{workflow}")
    print("The clipping pipeline is NOT started automatically.")
    return 0


def cmd_status(args) -> int:
    cfg = get_config()
    runs = github_list_runs(
        cfg["github_token"], cfg["github_repo"], DEFAULT_WORKFLOW, per_page=10
    )

    if args.job_id:
        job = get_job(args.job_id)
        if not job:
            print(f"No local record for job {args.job_id}")
        else:
            print(f"Job: {args.job_id}")
            print(f"  video: {job.get('video', '?')}")
            print(f"  status (local): {job.get('status', '?')}")
            print(f"  triggered_at: {job.get('created_at', '?')[:19]}")
            if job.get("drive_output"):
                print(f"  drive_output: {job['drive_output']}")

    print(f"\nRecent GitHub runs ({len(runs)}):")
    if not runs:
        print("  (none — or GITHUB_TOKEN invalid)")
        return 0
    for r in runs[:5]:
        run_id = r.get("id", "?")
        st = r.get("status", "?")
        conclusion = r.get("conclusion") or "-"
        created = r.get("created_at", "?")[:19]
        display = r.get("display_title", "?")
        print(f"  [{run_id}] {st}/{conclusion}  {created}  {display}")
    return 0


def cmd_fetch(args) -> int:
    job_id = args.job_id
    if not _validate_job_id(job_id):
        print(f"ERROR: invalid job_id: {job_id}")
        return 1

    cfg = get_config()
    drive_src = f"{cfg['drive_remote']}/OUTPUT/{job_id}/PIPELINE"
    if args.output:
        local_dst = Path(args.output).expanduser().resolve()
    else:
        local_dst = (
            Path.home() / "storage/shared/AUTOCLIP/OUTPUT" / job_id / "PIPELINE"
        ).resolve()

    print(f"Downloading {drive_src} -> {local_dst}")
    ok, err = rclone_download(drive_src, local_dst)
    if not ok:
        print(f"ERROR: download failed: {err}")
        return 1

    record_job(job_id, status="fetched", local_output=str(local_dst))
    print(f"OK: fetched to {local_dst}")
    return 0


def cmd_list(args) -> int:
    jobs = load_jobs()
    if not jobs:
        print("No local jobs recorded yet.")
        return 0
    print(f"Local jobs ({len(jobs)}):")
    for jid, j in sorted(
        jobs.items(), key=lambda kv: kv[1].get("created_at", ""), reverse=True
    ):
        print(
            f"  {jid}  status={j.get('status', '?')}  "
            f"video={j.get('video', '?')}  "
            f"created={j.get('created_at', '?')[:19]}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="autoclip",
        description="AUTOCLIP INFINITY cloud orchestration CLI",
    )
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("submit", help="Upload video + trigger cloud pipeline")
    sp.add_argument("video", help="Path to local video file")
    sp.add_argument("--job-id", help="Custom job ID (default: AUTO-YYYYMMDD-HHMMSS)")
    sp.add_argument("--language", default=DEFAULT_LANGUAGE, help="Whisper language (default: id)")
    sp.add_argument(
        "--confirm-source-upload", action="store_true",
        help="Explicitly allow uploading the source video to Google Drive INPUT",
    )
    sp.add_argument(
        "--confirm-processing", action="store_true",
        help="Explicitly allow cloud video processing",
    )
    sp.add_argument(
        "--confirm-drive-upload", action="store_true",
        help="Explicitly allow generated results to be written to Google Drive OUTPUT",
    )
    sp.set_defaults(func=cmd_submit)

    iu = sub.add_parser("import-url", help="Import one authorized YouTube video to Drive INPUT via cloud runner")
    iu.add_argument("video_url", help="One HTTPS YouTube video URL")
    iu.add_argument("--import-id", help="Unique import ID (generated automatically if omitted)")
    iu.set_defaults(func=cmd_import_url)

    st = sub.add_parser("status", help="Check job status + recent GitHub runs")
    st.add_argument("job_id", nargs="?", help="Job ID (optional)")
    st.set_defaults(func=cmd_status)

    ft = sub.add_parser("fetch", help="Download pipeline output from Drive")
    ft.add_argument("job_id", help="Job ID to fetch")
    ft.add_argument("--output", help="Local output dir override")
    ft.set_defaults(func=cmd_fetch)

    ls = sub.add_parser("list", help="List local job records")
    ls.set_defaults(func=cmd_list)

    return p


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 1
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
