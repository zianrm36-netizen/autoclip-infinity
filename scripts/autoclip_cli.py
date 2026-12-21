#!/usr/bin/env python3
"""AUTOCLIP INFINITY CLI — submit, status, fetch, list cloud pipeline jobs."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

DEFAULT_REPO = "zianrm36-netizen/autoclip-infinity"
DEFAULT_WORKFLOW = "cloud-full-pipeline.yml"
DEFAULT_REF = "main"
DEFAULT_LANGUAGE = "id"
DRIVE_REMOTE = "gdrive:AUTOCLIP_INFINITY"
JOBS_FILE = Path.home() / ".autoclip_jobs.json"
REPO_ROOT = Path(__file__).resolve().parent.parent

def _active_ref():
    try:
        r = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "branch", "--show-current"],
            capture_output=True, text=True, timeout=5
        )
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "main"
    except (OSError, subprocess.TimeoutExpired):
        return "main"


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


def _load_jobs_strict() -> dict[str, Any]:
    """Load job history without hiding corruption or read errors."""
    if not JOBS_FILE.exists():
        return {}
    try:
        data = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise RuntimeError(f"cannot read local job history: {exc}") from exc
    if not isinstance(data, dict) or any(
        not isinstance(key, str) or not isinstance(value, dict)
        for key, value in data.items()
    ):
        raise RuntimeError("local job history has an invalid structure")
    return data


def _check_drive_job_exists(drive_remote: str, job_id: str) -> tuple[bool | None, str]:
    """Return (True, '') if OUTPUT/job_id exists, (False, '') if absent."""
    output_root = f"{drive_remote.rstrip('/')}/OUTPUT"
    try:
        result = subprocess.run(
            ["rclone", "lsf", "--dirs-only", output_root],
            capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        return None, "Drive job check timed out"
    except FileNotFoundError:
        return None, "rclone not found in PATH"
    except OSError as exc:
        return None, f"Drive job check failed: {exc}"
    if result.returncode != 0:
        return None, (result.stderr or "Drive job check failed")[:300]
    folders = {line.strip().rstrip("/") for line in result.stdout.splitlines()}
    return job_id in folders, ""


def get_config() -> dict[str, str]:
    """Load config from env. Validates required vars."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "ERROR: GITHUB_TOKEN not set. Add to .env (GitHub PAT with 'workflow' scope)."
        )
    return {
        "github_token": token,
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
    """Upload local file to Drive target. Returns (ok, message)."""
    if not local_path.exists():
        return False, f"local file not found: {local_path}"
    try:
        result = subprocess.run(
            ["rclone", "copyto", str(local_path), drive_target],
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
    """Validate job_id chars (must match workflow SAFE_ID regex)."""
    import re
    return bool(re.match(r"^[A-Za-z0-9._-]+$", job_id))


def _generate_job_id() -> str:
    """Generate a collision-resistant job ID."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"AUTO-{stamp}-{uuid.uuid4().hex[:8]}"


def cmd_submit(args) -> int:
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
    }
    ok, err = github_trigger_workflow(
        cfg["github_token"], cfg["github_repo"], DEFAULT_WORKFLOW, _active_ref(), inputs,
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


def positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer")
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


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
    sp.set_defaults(func=cmd_submit)

    st = sub.add_parser("status", help="Check job status + recent GitHub runs")
    st.add_argument("job_id", nargs="?", help="Job ID (optional)")
    st.set_defaults(func=cmd_status)

    ft = sub.add_parser("fetch", help="Download pipeline output from Drive")
    ft.add_argument("job_id", help="Job ID to fetch")
    ft.add_argument("--output", help="Local output dir override")
    ft.set_defaults(func=cmd_fetch)

    ls = sub.add_parser("list", help="List local job records")
    ls.set_defaults(func=cmd_list)

    proc = sub.add_parser("process", help="One-command: analyze -> edit -> render (hybrid URL/file)")
    proc.add_argument("input", help="Video URL or local file path")
    proc.add_argument("--job-id", help="Custom job ID (default: AUTO-YYYYMMDD-HHMMSS)")
    proc.add_argument("--language", default=DEFAULT_LANGUAGE)
    proc.add_argument("--max-clips", type=positive_int, default=5)
    proc.add_argument("--no-edit", action="store_true", help="Skip edit menu")
    proc.add_argument("--keep-input", choices=("0", "1"), default="0", help="0=delete INPUT after render, 1=keep")
    proc.set_defaults(func=cmd_process)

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
    except OSError as exc:
        print(f"ERROR: file operation failed: {exc}", file=sys.stderr)
        return 1



# ===== M9.2: process helpers (URL/file hybrid, wait, fetch) =====

WORK_DIR = Path.home() / ".autoclip_work"


def _parse_iso(ts_str: str):
    """Parse GitHub ISO timestamp into datetime."""
    return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))


def _detect_input(input_str: str) -> tuple:
    """Return ('url', value) or ('file', resolved_path)."""
    s = input_str.strip()
    if s.startswith(("http://", "https://")):
        return ("url", s)
    return ("file", str(Path(s).expanduser().resolve()))


def _trigger_and_wait_workflow(token, repo, workflow, inputs,
                               max_wait_s=1200, poll_s=20):
    """Trigger workflow and wait for the exact new run."""
    ref = _active_ref()
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"
    str_inputs = {k: str(v) for k, v in inputs.items()}
    trigger_ts = datetime.now(timezone.utc)
    job_id = str_inputs.get("job_id")
    mode = str_inputs.get("mode")
    expected_title = f"AUTOCLIP-{job_id}-{mode}" if job_id and mode else None

    try:
        r = requests.post(url, headers=_gh_headers(token),
                          json={"ref": ref, "inputs": str_inputs}, timeout=20)
    except requests.RequestException as e:
        return None, f"trigger network error: {type(e).__name__}"
    if r.status_code not in (200, 204):
        return None, f"trigger failed: HTTP {r.status_code} {r.text[:200]}"

    run_id = None
    find_deadline = time.time() + 90
    while time.time() < find_deadline:
        try:
            r = requests.get(
                f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?event=workflow_dispatch&per_page=30",
                headers=_gh_headers(token), timeout=20)
        except requests.RequestException:
            time.sleep(5)
            continue

        if r.status_code == 200:
            runs = r.json().get("workflow_runs", [])
            matching = []
            for item in runs:
                if item.get("event") != "workflow_dispatch":
                    continue
                if item.get("head_branch") != ref:
                    continue
                if _parse_iso(item["created_at"]) < trigger_ts - timedelta(seconds=5):
                    continue
                if expected_title and item.get("display_title") != expected_title:
                    continue
                matching.append(item)

            if matching:
                matching.sort(key=lambda x: x["created_at"], reverse=True)
                run_id = matching[0]["id"]
                break
        time.sleep(5)

    if run_id is None:
        return None, "triggered run not found within 90s"

    deadline = time.time() + max_wait_s
    while time.time() < deadline:
        try:
            r = requests.get(
                f"https://api.github.com/repos/{repo}/actions/runs/{run_id}",
                headers=_gh_headers(token), timeout=20)
        except requests.RequestException:
            time.sleep(poll_s)
            continue
        if r.status_code == 200:
            run = r.json()
            if run["status"] == "completed":
                return run, ""
        time.sleep(poll_s)
    return None, f"run {run_id} not completed within {max_wait_s}s"

def _rclone_download_single(drive_src: str, local_dst: Path):
    """Download single file via rclone copyto."""
    local_dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(["rclone", "copyto", drive_src, str(local_dst)],
                           capture_output=True, text=True, timeout=180)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:200]
    if r.returncode != 0:
        return False, (r.stderr or "rclone failed")[:200]
    return True, ""


def _rclone_upload_single(local_src: Path, drive_dst: str):
    """Upload single file via rclone copyto."""
    if not local_src.exists():
        return False, f"not found: {local_src}"
    try:
        r = subprocess.run(["rclone", "copyto", str(local_src), drive_dst],
                           capture_output=True, text=True, timeout=180)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:200]
    if r.returncode != 0:
        return False, (r.stderr or "rclone failed")[:200]
    return True, ""


# ===== M9.3: interactive edit menu =====

def _build_edit_list(verified_data: dict) -> list:
    """Combine verified + rejected candidates into unified edit list."""
    combined = []
    for c in verified_data.get("verified_candidates", []):
        combined.append({
            "category": c.get("category", "?"),
            "start_seconds": float(c.get("start_seconds", 0)),
            "end_seconds": float(c.get("end_seconds", 0)),
            "duration_seconds": float(c.get("duration_seconds", 0)),
            "rule_score": c.get("rule_score", 0),
            "evidence": c.get("evidence", ""),
            "ai_verified": c.get("ai_verified", False),
            "ai_confidence": c.get("ai_confidence"),
            "ai_reason": c.get("ai_reason", ""),
            "subtitle_indices": c.get("subtitle_indices", []),
            "matched_phrases": c.get("matched_phrases", []),
            "matched_keywords": c.get("matched_keywords", []),
            "keep": True,
            "was_verified": True,
        })
    for r in verified_data.get("rejected_candidates", []):
        c = r.get("candidate", {})
        combined.append({
            "category": c.get("category", "?"),
            "start_seconds": float(c.get("start_seconds", 0)),
            "end_seconds": float(c.get("end_seconds", 0)),
            "duration_seconds": float(c.get("duration_seconds", 0)),
            "rule_score": c.get("rule_score", 0),
            "evidence": c.get("evidence", ""),
            "ai_verified": False,
            "ai_confidence": r.get("ai_confidence"),
            "ai_reason": r.get("ai_reason", ""),
            "subtitle_indices": c.get("subtitle_indices", []),
            "matched_phrases": c.get("matched_phrases", []),
            "matched_keywords": c.get("matched_keywords", []),
            "keep": False,
            "was_verified": False,
        })
    combined.sort(key=lambda c: c["start_seconds"])
    return combined


def _run_edit_menu(verified_data: dict) -> dict | None:
    """Interactive edit menu (stdlib only). Returns edited data or None (cancel)."""
    combined = _build_edit_list(verified_data)
    if not combined:
        print("No candidates to edit.")
        return verified_data

    def render_view():
        print()
        print("=" * 70)
        print(f"Candidates ({len(combined)} total)")
        print("=" * 70)
        for i, c in enumerate(combined, 1):
            mark = "[x]" if c["keep"] else "[ ]"
            cat = c.get("category", "?")
            s = c.get("start_seconds", 0)
            e = c.get("end_seconds", 0)
            text = (c.get("evidence", "") or "")[:45].replace("\n", " ")
            src = "AI" if c.get("was_verified") else "rej"
            print(f"{i:3d} {mark} {cat:9s} {s:7.2f}-{e:7.2f}s [{src}] {text}")
        print("=" * 70)

    def show_help():
        print()
        print("Commands:")
        print("  toggle <n>                Keep/reject candidate n")
        print("  edit <n>                  Edit start/end/category/text")
        print("  add <s> <e> <cat> <text>  Add manual clip")
        print("  remove <n>                Remove candidate n")
        print("  show                      Redraw view")
        print("  save                      Save changes + proceed")
        print("  cancel                    Abort (no changes)")
        print("  help                      Show this help")

    show_help()
    render_view()

    while True:
        try:
            raw = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            return None
        if not raw:
            continue
        parts = raw.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        if cmd in ("cancel", "quit", "q", "exit"):
            print("Cancelled — no changes saved.")
            return None
        if cmd == "help":
            show_help(); continue
        if cmd == "show":
            render_view(); continue
        if cmd == "toggle":
            try:
                n = int(arg)
                c = combined[n - 1]
                c["keep"] = not c["keep"]
                print(f"  #{n} {c.get('category')}: {'KEPT' if c['keep'] else 'REJECTED'}")
            except (ValueError, IndexError):
                print("  Usage: toggle <n>")
            continue
        if cmd == "edit":
            try:
                n = int(arg)
                c = combined[n - 1]
            except (ValueError, IndexError):
                print("  Usage: edit <n>"); continue
            def _get(prompt, default):
                try:
                    v = input(f"  {prompt} [{default}]: ").strip()
                except (EOFError, KeyboardInterrupt):
                    return default
                return v if v else default
            try:
                s_val = float(_get("Start", c.get("start_seconds", 0)))
                e_val = float(_get("End", c.get("end_seconds", 0)))
                if e_val <= s_val:
                    print("  ERROR: end must be > start"); continue
                cat = _get("Category", c.get("category", "HOOK")).upper()
                text = _get("Text", c.get("evidence", ""))
                c["start_seconds"] = s_val
                c["end_seconds"] = e_val
                c["duration_seconds"] = round(e_val - s_val, 3)
                c["category"] = cat
                c["evidence"] = text
                print(f"  OK: #{n} updated")
            except ValueError:
                print("  ERROR: invalid numbers")
            continue
        if cmd == "add":
            parts2 = arg.split(maxsplit=3)
            try:
                if len(parts2) < 4:
                    raise ValueError
                s_val = float(parts2[0])
                e_val = float(parts2[1])
                cat = parts2[2].upper()
                text = parts2[3]
                if e_val <= s_val:
                    print("  ERROR: end must be > start"); continue
                combined.append({
                    "category": cat,
                    "start_seconds": s_val,
                    "end_seconds": e_val,
                    "duration_seconds": round(e_val - s_val, 3),
                    "rule_score": 0,
                    "evidence": text,
                    "ai_verified": False,
                    "ai_confidence": None,
                    "ai_reason": "manual",
                    "subtitle_indices": [],
                    "matched_phrases": [],
                    "matched_keywords": [],
                    "keep": True,
                    "was_verified": False,
                })
                print(f"  OK: added at #{len(combined)}")
            except (ValueError, IndexError):
                print("  Usage: add <start> <end> <cat> <text>")
            continue
        if cmd == "remove":
            try:
                n = int(arg)
                combined.pop(n - 1)
                print(f"  OK: removed #{n} (now {len(combined)} candidates)")
            except (ValueError, IndexError):
                print("  Usage: remove <n>")
            continue
        if cmd == "save":
            kept = [
                {k: v for k, v in c.items() if k not in ("keep", "was_verified")}
                for c in combined if c["keep"]
            ]
            new_data = dict(verified_data)
            rejected = [
                {
                    "candidate": {
                        k: v for k, v in c.items()
                        if k not in ("keep", "was_verified")
                    },
                    "ai_confidence": c.get("ai_confidence"),
                    "ai_reason": c.get("ai_reason", ""),
                }
                for c in combined if not c["keep"]
            ]
            new_data["verified_candidates"] = kept
            new_data["candidates_after"] = len(kept)
            new_data["rejected_candidates"] = rejected
            new_data["edited"] = True
            print(f"  OK: saved {len(kept)} kept candidates")
            return new_data
        print(f"  Unknown command: {cmd}. Type 'help'.")


# ===== M9.3B: process command (one-command orchestrator) =====

def cmd_process(args) -> int:
    """One-command: analyze -> edit -> render. Hybrid URL/file input."""
    input_type, input_value = _detect_input(args.input)
    job_id = args.job_id or _generate_job_id()
    if not _validate_job_id(job_id):
        print(f"ERROR: invalid job_id: {job_id}")
        return 1

    if input_type != "url":
        video_path = Path(input_value)
        if not video_path.is_file():
            print(f"ERROR: file not found: {video_path}")
            return 1

    cfg = get_config()
    token = cfg["github_token"]
    repo = cfg["github_repo"]
    drive_remote = cfg["drive_remote"]

    # Fail closed: never reuse a local ID or proceed when Drive cannot be checked.
    try:
        known_jobs = _load_jobs_strict()
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1
    if job_id in known_jobs:
        print(f"ERROR: job_id already exists in local history: {job_id}")
        return 1

    exists, check_error = _check_drive_job_exists(drive_remote, job_id)
    if exists is None:
        print(f"ERROR: cannot verify Drive job ID: {check_error}")
        return 1
    if exists:
        print(f"ERROR: job_id already exists in Drive OUTPUT: {job_id}")
        return 1

    safe_id = job_id
    video_file_param = ""
    video_url_param = input_value if input_type == "url" else ""
    video_label = (
        f"URL:{video_url_param[:60]}" if input_type == "url"
        else Path(input_value).name
    )
    record_job(job_id, video=video_label, status="processing", stage="starting")

    if input_type == "url":
        video_url_param = input_value
        print(f"[input] URL: {input_value}")
    else:
        video_path = Path(input_value)
        if not video_path.exists():
            print(f"ERROR: file not found: {video_path}")
            return 1
        print(f"[1/5] Uploading {video_path.name} -> Drive INPUT")
        ok, err = rclone_upload(video_path, f"{drive_remote}/INPUT/{video_path.name}")
        if not ok:
            print(f"ERROR: upload failed: {err}")
            return 1
        video_file_param = video_path.name
        print(f"      OK: {video_path.name} ({video_path.stat().st_size} bytes)")

    print(f"\n[2/5] Triggering analyze workflow (job_id={job_id})")
    analyze_inputs = {
        "mode": "analyze",
        "job_id": job_id,
        "video_url": video_url_param,
        "video_file": video_file_param,
        "language": args.language,
    }
    print("      Cloud analyze running (Whisper + Story Analyzer + AI verify)...")
    run, err = _trigger_and_wait_workflow(
        token, repo, DEFAULT_WORKFLOW, analyze_inputs,
        max_wait_s=1800, poll_s=30,
    )
    if run is None:
        record_job(job_id, status="analyze_failed", error=err)
        print(f"ERROR: {err}")
        return 1
    if run.get("conclusion") != "success":
        error = f"analyze failed: {run.get('conclusion')}"
        record_job(job_id, status="analyze_failed", error=error, analyze_run_id=run.get("id"))
        print(f"ERROR: {error}")
        print(f"       Run URL: {run.get('html_url', '?')}")
        return 1
    print(f"      OK: analyze complete (run {run['id']})")

    print(f"\n[3/5] Fetching verified candidates")
    local_work = WORK_DIR / job_id
    local_work.mkdir(parents=True, exist_ok=True)
    local_verified = local_work / "verified_candidates.json"
    ok, err = _rclone_download_single(
        f"{drive_remote}/OUTPUT/{safe_id}/ANALYSIS/verified_candidates.json",
        local_verified,
    )
    if not ok:
        record_job(job_id, status="candidate_fetch_failed", error=err)
        print(f"ERROR: fetch failed: {err}")
        return 1
    try:
        verified_data = json.loads(local_verified.read_text())
    except (ValueError, OSError) as e:
        record_job(job_id, status="candidate_parse_failed", error=str(e))
        print(f"ERROR: parse failed: {e}")
        return 1
    total_c = verified_data.get("candidates_before", "?")
    verified_c = verified_data.get("candidates_after", "?")
    print(f"      Candidates: {total_c} total, {verified_c} verified")

    if args.no_edit:
        print(f"\n[4/5] Skipping edit (--no-edit)")
        edited_data = verified_data
    else:
        print(f"\n[4/5] Edit menu")
        edited_data = _run_edit_menu(verified_data)
        if edited_data is None:
            print("Edit cancelled — aborting")
            record_job(job_id, status="edit_cancelled")
            return 0
        backup_path = local_work / "verified_candidates.json.orig"
        if not backup_path.exists():
            backup_path.write_text(json.dumps(verified_data, indent=2))
        local_verified.write_text(json.dumps(edited_data, indent=2))
        print(f"      OK: edited ({edited_data.get('candidates_after', 0)} kept)")

        print(f"\n[5/5] Uploading edited candidates -> Drive")
        ok, err = _rclone_upload_single(
            local_verified,
            f"{drive_remote}/OUTPUT/{safe_id}/ANALYSIS/verified_candidates.json",
        )
        if not ok:
            record_job(job_id, status="candidate_upload_failed", error=err)
            print(f"ERROR: upload failed: {err}")
            return 1
        print(f"      OK: uploaded")

    print(f"\n[render] Triggering render workflow (max_clips={args.max_clips})")
    render_video_file = f"{safe_id}.mp4" if input_type == "url" else video_file_param
    render_inputs = {
        "mode": "render",
        "job_id": job_id,
        "video_file": render_video_file,
        "video_url": "",
        "language": args.language,
        "max_clips": str(args.max_clips),
        "keep_input": args.keep_input,
    }
    print("      Cloud render running (ffmpeg)...")
    run, err = _trigger_and_wait_workflow(
        token, repo, DEFAULT_WORKFLOW, render_inputs,
        max_wait_s=1200, poll_s=30,
    )
    if run is None:
        record_job(job_id, status="render_failed", error=err)
        print(f"ERROR: {err}")
        return 1
    if run.get("conclusion") != "success":
        error = f"render failed: {run.get('conclusion')}"
        record_job(job_id, status="render_failed", error=error, render_run_id=run.get("id"))
        print(f"ERROR: {error}")
        print(f"       Run URL: {run.get('html_url', '?')}")
        return 1
    print(f"      OK: render complete (run {run['id']})")

    print(f"\n[fetch] Downloading PIPELINE output")
    local_out = Path.home() / "storage/shared/AUTOCLIP/OUTPUT" / job_id / "PIPELINE"
    local_out.mkdir(parents=True, exist_ok=True)
    ok, err = rclone_download(f"{drive_remote}/OUTPUT/{safe_id}/PIPELINE", local_out)
    if not ok:
        print(f"ERROR: fetch clips failed: {err}")
        record_job(
            job_id,
            video=video_file_param or f"URL:{video_url_param[:60]}",
            status="fetch_failed",
            error=err,
            drive_output=f"{drive_remote}/OUTPUT/{safe_id}/PIPELINE",
            local_output=str(local_out),
        )
        return 1

    print(f"      OK: clips in {local_out}")
    record_job(
        job_id,
        video=video_file_param or f"URL:{video_url_param[:60]}",
        status="completed",
        drive_output=f"{drive_remote}/OUTPUT/{safe_id}/PIPELINE",
        local_output=str(local_out),
    )
    print(f"\nDONE! Job {job_id}")
    print(f"  Clips: {local_out / 'clips'}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
