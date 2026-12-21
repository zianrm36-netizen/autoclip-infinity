#!/usr/bin/env python3
import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRIDGE_URL = "https://autoclip-bridge.zianrm36.workers.dev"
SECRET_FILE = Path.home() / ".bridge_shared_secret"
REMOTE = "gdrive:AUTOCLIP_INFINITY"

def command(args, cwd=None, timeout=12):
    try:
        p = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True,
            timeout=timeout, check=False
        )
        return p.returncode, p.stdout.strip()
    except Exception:
        return 1, ""

def count_remote(path):
    code, output = command(
        ["rclone", "lsf", path, "--max-depth", "1"], timeout=20
    )
    if code != 0:
        return None
    return len([line for line in output.splitlines() if line.strip()])

def collect():
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "device_alias": "termux-device",
        "agent_version": "1.0.0",
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "termux_version": "unknown",
        "repo_branch": "unknown",
        "git_dirty_count": 0,
        "bridge_health": False,
        "drive_remote_reachable": False,
        "input_count": 0,
        "output_count": 0,
        "disk_free_bytes": shutil.disk_usage(Path.home()).free,
        "unit_test_status": "not_run",
        "syntax_check_status": "not_run",
    }

    # Automatic diagnostics checks
    code, _ = command(
        [sys.executable, "-m", "compileall", "-q", "scripts"],
        cwd=ROOT, timeout=60
    )
    report["syntax_check_status"] = "passed" if code == 0 else "failed"

    code, _ = command(
        [sys.executable, "-m", "unittest", "discover",
         "-s", "scripts", "-p", "test_*.py", "-q"],
        cwd=ROOT, timeout=180
    )
    report["unit_test_status"] = "passed" if code == 0 else "failed"

    # Termux app version is not reliably available from this environment.

    code, value = command(["git", "branch", "--show-current"], cwd=ROOT)
    if code == 0 and re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", value):
        report["repo_branch"] = value

    code, value = command(["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT)
    if code == 0 and re.fullmatch(r"[a-fA-F0-9]{7,64}", value):
        report["git_commit"] = value

    code, value = command(["git", "status", "--porcelain"], cwd=ROOT)
    if code == 0:
        report["git_dirty_count"] = len(value.splitlines())

    code, value = command([
        "curl", "-sS", "-o", "/dev/null",
        "-w", "%{http_code}", "--max-time", "15",
        BRIDGE_URL + "/health"
    ], timeout=18)
    report["bridge_health"] = code == 0 and value == "200"

    input_count = count_remote(REMOTE + "/INPUT")
    output_count = count_remote(REMOTE + "/OUTPUT")
    if input_count is not None and output_count is not None:
        report["drive_remote_reachable"] = True
        report["input_count"] = input_count
        report["output_count"] = output_count

    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--upload", action="store_true")
    args = parser.parse_args()

    report = collect()
    safe_json = json.dumps(report, separators=(",", ":"))
    if len(safe_json.encode("utf-8")) > 16000:
        raise SystemExit("STOP: diagnostic report exceeds size limit")

    if not args.upload:
        print("LOCAL DIAGNOSTIC PREVIEW (NOT UPLOADED)")
        print(json.dumps(report, indent=2))
        print("\nNo secrets or file contents were collected.")
        print("To upload later: python scripts/diagnostics/collector.py --upload")
        return

    if not SECRET_FILE.is_file():
        raise SystemExit("STOP: Bridge secret file not found. Nothing uploaded.")

    secret = SECRET_FILE.read_text().strip()
    if not secret:
        raise SystemExit("STOP: Bridge secret file is empty. Nothing uploaded.")

    body = json.dumps({"report": report}).encode("utf-8")
    request = urllib.request.Request(
        BRIDGE_URL + "/v1/diagnostics",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + secret,
            "User-Agent": "AUTOCLIP-Diagnostics/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SystemExit(
            f"UPLOAD FAILED: HTTP {exc.code}. "
            "Server rejected the diagnostic request."
        )
    except Exception as exc:
        raise SystemExit(
            "UPLOAD FAILED: " + type(exc).__name__ +
            ". Check Worker deployment and connection."
        )

    if not result.get("ok") or not result.get("read_url"):
        raise SystemExit("UPLOAD FAILED: Worker returned an unexpected response.")

    print("DIAGNOSTIC UPLOAD SUCCESS")
    print("REPORT URL:")
    print(result["read_url"])
    print("EXPIRES AT:", result.get("expires_at", "unknown"))

if __name__ == "__main__":
    main()
