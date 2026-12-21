#!/usr/bin/env python3
"""AUTOCLIP INFINITY - lease-aware secure bridge agent."""
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import uuid
import urllib.error
import urllib.request

BASE_URL = "https://autoclip-bridge.zianrm36.workers.dev"
SECRET_FILE = pathlib.Path.home() / ".bridge_shared_secret"
AGENT_ID_FILE = pathlib.Path.home() / ".autoclip_agent_id"
LOG_DIR = pathlib.Path.home() / ".autoclip_agent_logs"
CLI = pathlib.Path(__file__).resolve().parent / "autoclip_cli.py"
INPUT_DIR = pathlib.Path.home() / "storage/shared/AUTOCLIP/INPUT"
OUTPUT_DIR = pathlib.Path.home() / "storage/shared/AUTOCLIP/OUTPUT"
USER_AGENT = "AUTOCLIP-Bridge-Agent/2.0"
HEARTBEAT_INTERVAL = 60


class LeaseLostError(RuntimeError):
    pass


def get_agent_id(path=AGENT_ID_FILE):
    path = pathlib.Path(path)
    if path.exists():
        value = path.read_text().strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", value):
            raise ValueError("Stored agent identity is invalid")
        return value

    value = "agent-" + uuid.uuid4().hex
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(value + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return value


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
        raise RuntimeError(f"Bridge HTTP {exc.code}") from None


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
            raise ValueError("Process requires a video filename")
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


def stop_process(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except Exception:
        process.kill()
        process.wait()


def run_with_heartbeat(
    command, task_id, lease_token, heartbeat,
    heartbeat_interval=HEARTBEAT_INTERVAL,
    popen_factory=subprocess.Popen,
    monotonic=time.monotonic,
    sleep=time.sleep,
    log_path=None,
    max_runtime=3600,
):
    log_handle = None
    try:
        if log_path:
            path = pathlib.Path(log_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            log_handle = path.open("ab")
            stdout_target = log_handle
        else:
            stdout_target = subprocess.DEVNULL

        process = popen_factory(
            command,
            stdout=stdout_target,
            stderr=subprocess.STDOUT,
        )
        start_time = monotonic()
        last_heartbeat = start_time

        while True:
            returncode = process.poll()
            if returncode is not None:
                return returncode

            now = monotonic()
            if now - start_time >= max_runtime:
                stop_process(process)
                raise TimeoutError("Task exceeded maximum runtime")
            if now - last_heartbeat >= heartbeat_interval:
                try:
                    heartbeat(task_id, lease_token)
                except Exception as exc:
                    stop_process(process)
                    raise LeaseLostError("Task lease lost; process stopped") from exc
                last_heartbeat = now

            sleep(1)
    finally:
        if log_handle:
            log_handle.close()


def send_result(task_id, token, status, error=None):
    body = {"status": status, "lease_token": token}
    if status == "succeeded":
        body["result"] = {"returncode": 0}
    else:
        body["error"] = str(error or "task_failed")[:300]
    return request("POST", f"/v1/agent/tasks/{task_id}/result", body)


def main():
    if not SECRET_FILE.is_file():
        raise RuntimeError("Bridge secret file is missing")
    if not CLI.is_file():
        raise RuntimeError("AUTOCLIP CLI file is missing")

    agent_id = get_agent_id()
    print("Agent identity:", agent_id)
    print("[1/3] Polling bridge queue...")

    response = request("POST", "/v1/agent/poll", {"agent_id": agent_id})
    task = response.get("task")
    if not task:
        print("Queue empty. Nothing to do.")
        return 0

    task_id = task.get("id")
    token = task.get("lease_token")
    if not isinstance(task_id, str) or not isinstance(token, str):
        raise RuntimeError("Claim response is missing task ID or lease token")

    print("Task received:", task_id)
    status = "failed"
    error = "task_failed"

    try:
        args = build_command(task)
        print("[2/3] Running approved AUTOCLIP action...")
        log_path = LOG_DIR / (re.sub(r"[^A-Za-z0-9._-]", "_", task_id) + ".log")
        returncode = run_with_heartbeat(
            [sys.executable, str(CLI), *args],
            task_id,
            token,
            lambda tid, lease: request(
                "POST",
                f"/v1/agent/tasks/{tid}/heartbeat",
                {"lease_token": lease},
            ),
            log_path=log_path,
        )
        status = "succeeded" if returncode == 0 else "failed"
        error = "command_failed" if returncode != 0 else None

    except LeaseLostError:
        print("LEASE LOST: process stopped; result will NOT be submitted.")
        return 2
    except Exception as exc:
        error = type(exc).__name__ + ": " + str(exc)[:200]

    print("[3/3] Reporting minimal task result...")
    report = send_result(task_id, token, status, error)
    print("Task status:", report.get("task", {}).get("status", status))
    return 0 if status == "succeeded" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("AGENT ERROR:", str(exc), file=sys.stderr)
        sys.exit(1)
