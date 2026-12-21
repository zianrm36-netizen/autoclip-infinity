#!/usr/bin/env python3
"""AUTOCLIP INFINITY - secure one-task bridge agent."""
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

BASE_URL = "https://autoclip-bridge.zianrm36.workers.dev"
SECRET_FILE = pathlib.Path.home() / ".bridge_shared_secret"
CLI = pathlib.Path(__file__).resolve().parent / "autoclip_cli.py"
INPUT_DIR = pathlib.Path.home() / "storage/shared/AUTOCLIP/INPUT"
OUTPUT_DIR = pathlib.Path.home() / "storage/shared/AUTOCLIP/OUTPUT"

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 "
    "Chrome/120.0.0.0 Mobile Safari/537.36"
)

def request(method, path, body=None):
    secret = SECRET_FILE.read_text().strip()
    if not secret:
        raise RuntimeError("Bridge secret is empty")

    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers={
            "Authorization": "Bearer " + secret,
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Bridge HTTP {exc.code}: {detail}") from None

def inside(path, root):
    candidate = pathlib.Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    base = root.resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError("Path is outside the permitted AUTOCLIP folder")
    return resolved

def build_command(task):
    action = task.get("action")
    payload = task.get("payload")

    if not isinstance(payload, dict):
        raise ValueError("Invalid task payload")

    if action == "submit":
        if set(payload) - {"video", "job_id", "language"}:
            raise ValueError("Unsupported submit parameter")
        video = inside(payload.get("video", ""), INPUT_DIR)
        if not video.is_file():
            raise ValueError("Video file does not exist in AUTOCLIP/INPUT")
        args = ["submit", str(video)]
        if payload.get("job_id"):
            args += ["--job-id", str(payload["job_id"])]
        if payload.get("language"):
            args += ["--language", str(payload["language"])]
        return args

    if action == "process":
        if set(payload) - {"video", "job_id", "language", "max_clips"}:
            raise ValueError("Unsupported process parameter")

        video_value = payload.get("video")
        if not isinstance(video_value, str) or not video_value.strip():
            raise ValueError("Process requires a video filename in AUTOCLIP/INPUT")
        if "://" in video_value:
            raise ValueError("URL input is disabled for bridge process")

        video = inside(video_value, INPUT_DIR)
        if not video.is_file():
            raise ValueError("Video file does not exist in AUTOCLIP/INPUT")

        args = ["process", str(video), "--no-edit", "--keep-input", "1"]

        job_id = payload.get("job_id")
        if job_id is not None:
            job_id = str(job_id)
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", job_id):
                raise ValueError("Invalid job ID")
            args += ["--job-id", job_id]

        language = payload.get("language")
        if language is not None:
            language = str(language)
            if not re.fullmatch(r"[A-Za-z0-9_-]{2,12}", language):
                raise ValueError("Invalid language")
            args += ["--language", language]

        max_clips = payload.get("max_clips", 5)
        if isinstance(max_clips, bool) or not isinstance(max_clips, int) or not 1 <= max_clips <= 5:
            raise ValueError("max_clips must be an integer from 1 to 5")
        args += ["--max-clips", str(max_clips)]
        return args

    if action == "status":
        if set(payload) - {"job_id"}:
            raise ValueError("Unsupported status parameter")
        args = ["status"]
        if payload.get("job_id"):
            jid = str(payload["job_id"])
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", jid):
                raise ValueError("Invalid job ID")
            args.append(jid)
        return args

    if action == "fetch":
        if set(payload) - {"job_id", "output"}:
            raise ValueError("Unsupported fetch parameter")
        jid = str(payload.get("job_id", ""))
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", jid):
            raise ValueError("Invalid job ID")
        args = ["fetch", jid]
        if payload.get("output"):
            destination = inside(payload["output"], OUTPUT_DIR)
            args += ["--output", str(destination)]
        return args

    if action == "list":
        if payload:
            raise ValueError("list does not accept parameters")
        return ["list"]

    raise ValueError("Unsupported task action")

def main():
    if not SECRET_FILE.is_file():
        raise RuntimeError("Bridge secret file is missing")
    if not CLI.is_file():
        raise RuntimeError("AUTOCLIP CLI file is missing")

    print("[1/3] Polling bridge queue...")
    response = request("POST", "/v1/agent/poll", {})
    task = response.get("task")

    if not task:
        print("Queue empty. Nothing to do.")
        return 0

    task_id = task.get("id")
    print("Task received:", task_id)
    print("Action:", task.get("action"))

    try:
        args = build_command(task)
        print("[2/3] Running approved AUTOCLIP action...")
        completed = subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            timeout=3600,
            cwd=str(CLI.parent.parent),
        )

        secret = SECRET_FILE.read_text().strip()
        stdout = completed.stdout.replace(secret, "[REDACTED]")[-6000:]
        stderr = completed.stderr.replace(secret, "[REDACTED]")[-3000:]

        result = {
            "returncode": completed.returncode,
            "stdout": stdout,
            "stderr": stderr,
        }
        status = "succeeded" if completed.returncode == 0 else "failed"
        error = None if status == "succeeded" else (
            stderr or stdout or "AUTOCLIP command failed"
        )

    except Exception as exc:
        status = "failed"
        result = None
        error = str(exc)[:2000]

    print("[3/3] Reporting task result...")
    body = {"status": status}
    if status == "succeeded":
        body["result"] = result
    else:
        body["error"] = error

    report = request(
        "POST",
        f"/v1/agent/tasks/{task_id}/result",
        body,
    )
    print("Task status:", report.get("task", {}).get("status", status))
    if result:
        print(result["stdout"])
        if result["stderr"]:
            print("STDERR:", result["stderr"])
    elif error:
        print("ERROR:", error)

    return 0 if status == "succeeded" else 1

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("AGENT ERROR:", str(exc), file=sys.stderr)
        sys.exit(1)
