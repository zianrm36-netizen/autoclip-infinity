#!/usr/bin/env python3
"""AUTOCLIP INFINITY - lease-aware secure bridge agent."""
import argparse
import fcntl
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request

from cloud_runner import is_retryable_failure

DEFAULT_BASE_URL = "https://autoclip-bridge.zianrm36.workers.dev"
ALLOWED_BASE_URLS = {
    DEFAULT_BASE_URL,
    "https://autoclip-bridge-staging.zianrm36.workers.dev",
}
BASE_URL = os.environ.get("BRIDGE_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")


def bridge_base_url():
    """Allow only the known production or isolated staging Bridge endpoints."""
    if BASE_URL not in ALLOWED_BASE_URLS:
        raise FatalAgentError(
            "BRIDGE_BASE_URL must match an approved AUTOCLIP Bridge endpoint"
        )
    return BASE_URL
SECRET_FILE = pathlib.Path.home() / ".bridge_shared_secret"
AGENT_ID_FILE = pathlib.Path.home() / ".autoclip_agent_id"
LOG_DIR = pathlib.Path.home() / ".autoclip_agent_logs"
CLI = pathlib.Path(__file__).resolve().parent / "autoclip_cli.py"
INPUT_DIR = pathlib.Path.home() / "storage/shared/AUTOCLIP/INPUT"
OUTPUT_DIR = pathlib.Path.home() / "storage/shared/AUTOCLIP/OUTPUT"
USER_AGENT = "AUTOCLIP-Bridge-Agent/2.0"
HEARTBEAT_INTERVAL = 60


class WorkerShutdownError(RuntimeError):
    pass


class AgentAlreadyRunningError(RuntimeError):
    pass


class FatalAgentError(RuntimeError):
    pass


def acquire_instance_lock(path=None):
    lock_path = pathlib.Path(
        path or (pathlib.Path.home() / ".autoclip_bridge_agent.lock")
    )
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise AgentAlreadyRunningError(
            "Another AUTOCLIP Bridge Agent instance is already running"
        )

    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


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
    try:
        secret = SECRET_FILE.read_text().strip()
    except OSError:
        raise FatalAgentError("Bridge secret file cannot be read") from None
    if not secret:
        raise FatalAgentError("Bridge secret is empty")

    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        bridge_base_url() + path,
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
        if exc.code in (401, 403):
            raise FatalAgentError(
                f"Bridge authentication/authorization failed: HTTP {exc.code}"
            ) from None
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
        allowed = {
            "video", "job_id", "language",
            "confirm_source_upload", "confirm_processing",
            "confirm_drive_upload",
        }
        if set(payload) - allowed:
            raise ValueError("Unsupported submit parameter")
        required_consents = (
            "confirm_source_upload",
            "confirm_processing",
            "confirm_drive_upload",
        )
        if any(payload.get(key) is not True for key in required_consents):
            raise ValueError(
                "Submit task requires explicit source-upload, processing, "
                "and Drive-output consent"
            )
        video = inside(payload.get("video", ""), INPUT_DIR)
        if not video.is_file():
            raise ValueError("Video file does not exist in AUTOCLIP/INPUT")
        args = [
            "submit", str(video),
            "--confirm-source-upload",
            "--confirm-processing",
            "--confirm-drive-upload",
        ]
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
    stop_event=None,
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
            if stop_event is not None and stop_event.is_set():
                stop_process(process)
                raise WorkerShutdownError("Worker shutdown requested")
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
                except FatalAgentError:
                    stop_process(process)
                    raise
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


def report_result_with_retry(
    task_id, token, status, error=None, request_fn=request, retries=3,
    retryable=False,
):
    """Submit a task result safely, reconciling acknowledgements lost in transit."""
    if status not in {"succeeded", "failed"}:
        raise ValueError("Unsupported task result status")
    if retries < 1:
        raise ValueError("retries must be at least 1")

    body = {"status": status, "lease_token": token}
    if status == "succeeded":
        body["result"] = {"returncode": 0}
    else:
        body["error"] = str(error or "task_failed")[:300]
        body["retryable"] = bool(retryable)

    for attempt in range(retries):
        try:
            return request_fn(
                "POST", f"/v1/agent/tasks/{task_id}/result", body
            )
        except FatalAgentError:
            raise
        except Exception as exc:
            # The Bridge may have committed the result even when its response
            # was lost. Never blindly repeat a terminal transition.
            try:
                current = request_fn("GET", f"/v1/tasks/{task_id}")
            except FatalAgentError:
                raise
            except Exception as status_exc:
                # If the task state cannot be verified, fail closed. A second
                # terminal POST could duplicate a result already committed by
                # the Bridge before its acknowledgement was lost.
                raise RuntimeError(
                    "Unable to verify Bridge task state; refusing to retry "
                    f"the {status} result for {task_id}"
                ) from status_exc

            current_task = current.get("task") if isinstance(current, dict) else None
            current_status = (
                current_task.get("status")
                if isinstance(current_task, dict)
                else None
            )
            if current_status == status:
                print(
                    "Task result confirmed by Bridge status after uncertain response.",
                    flush=True,
                )
                return current
            if current_status != "running":
                raise RuntimeError(
                    "Bridge task entered an unexpected state while reporting "
                    f"{status}: {current_status!r}"
                )

            match = re.search(r"\bBridge HTTP (\d{3})\b", str(exc))
            retryable = (
                isinstance(exc, (TimeoutError, ConnectionError, urllib.error.URLError))
                or (
                    match is not None
                    and (
                        int(match.group(1)) in {408, 425, 429}
                        or 500 <= int(match.group(1)) <= 599
                    )
                )
            )
            if not retryable or attempt + 1 == retries:
                raise RuntimeError(
                    f"Unable to confirm task {status} result for {task_id}"
                ) from exc
            time.sleep(min(2 ** attempt, 8))

    raise RuntimeError(f"Unable to confirm task {status} result for {task_id}")


def run_once(agent_id, request_fn=request, stop_event=None):
    response = request_fn("POST", "/v1/agent/poll", {"agent_id": agent_id})
    task = response.get("task")
    if not task:
        print("Queue empty. Nothing to do.")
        return 0, False, False

    task_id = task.get("id")
    token = task.get("lease_token")
    if not isinstance(task_id, str) or not isinstance(token, str):
        raise RuntimeError("Claim response is missing task ID or lease token")

    print("Task received:", task_id)
    status = "failed"
    error = "task_failed"
    retryable = False

    try:
        args = build_command(task)
        print("[2/3] Running approved AUTOCLIP action...")
        log_path = LOG_DIR / (re.sub(r"[^A-Za-z0-9._-]", "_", task_id) + ".log")
        returncode = run_with_heartbeat(
            [sys.executable, str(CLI), *args],
            task_id,
            token,
            lambda tid, lease: request_fn(
                "POST",
                f"/v1/agent/tasks/{tid}/heartbeat",
                {"lease_token": lease},
            ),
            log_path=log_path,
            stop_event=stop_event,
        )
        status = "succeeded" if returncode == 0 else "failed"
        error = "command_failed" if returncode != 0 else None
        if returncode != 0:
            try:
                log_output = log_path.read_text(errors="replace")
            except OSError:
                log_output = ""
            failure = subprocess.CalledProcessError(
                returncode, [sys.executable, str(CLI), *args],
                output=log_output,
            )
            retryable = is_retryable_failure(failure)

    except FatalAgentError:
        raise
    except LeaseLostError:
        print("LEASE LOST: process stopped; result will NOT be submitted.")
        return 2, True, False
    except WorkerShutdownError:
        print("SHUTDOWN: process stopped; server lease will recover the task.")
        return 0, True, True
    except Exception as exc:
        error = type(exc).__name__ + ": " + str(exc)[:200]
        retryable = is_retryable_failure(exc)

    print("[3/3] Reporting minimal task result...")
    report = report_result_with_retry(
        task_id, token, status, error=error, request_fn=request_fn,
        retryable=retryable,
    )
    print("Task status:", report.get("task", {}).get("status", status))
    return (0 if status == "succeeded" else 1), True, False


def run_worker(
    agent_id,
    continuous=False,
    stop_event=None,
    request_fn=request,
    sleep_fn=time.sleep,
    min_poll_interval=5,
    max_poll_interval=60,
):
    interval = min_poll_interval

    while stop_event is None or not stop_event.is_set():
        try:
            code, had_task, should_stop = run_once(
                agent_id,
                request_fn=request_fn,
                stop_event=stop_event,
            )
        except FatalAgentError as exc:
            print("FATAL AGENT ERROR:", str(exc), file=sys.stderr)
            return 2
        except Exception as exc:
            if not continuous:
                raise
            print("WORKER ERROR:", type(exc).__name__, str(exc)[:200], file=sys.stderr)
            had_task = False
            should_stop = False
            code = 1

        if should_stop:
            return 0
        if not continuous:
            return code

        if had_task:
            interval = min_poll_interval
            continue

        print(f"No task or temporary error. Next poll in {interval}s.")
        if stop_event is not None:
            if stop_event.wait(interval):
                break
        else:
            sleep_fn(interval)
        interval = min(max_poll_interval, max(min_poll_interval, interval * 2))

    print("Worker stopped.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="AUTOCLIP Bridge Agent")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--continuous",
        action="store_true",
        help="Keep polling and processing tasks until shutdown",
    )
    mode.add_argument(
        "--once",
        action="store_true",
        help="Process at most one task (default)",
    )
    args = parser.parse_args(argv)

    if not SECRET_FILE.is_file():
        raise RuntimeError("Bridge secret file is missing")
    if not CLI.is_file():
        raise RuntimeError("AUTOCLIP CLI file is missing")

    lock_handle = acquire_instance_lock()
    previous_handlers = {}

    try:
        agent_id = get_agent_id()
        print("Agent identity:", agent_id)

        stop_event = threading.Event()

        def request_shutdown(signum, frame):
            print(f"Shutdown signal received: {signum}")
            stop_event.set()

        try:
            if args.continuous:
                for sig in (signal.SIGINT, signal.SIGTERM):
                    previous_handlers[sig] = signal.signal(
                        sig, request_shutdown
                    )

            if args.continuous:
                print("AUTOCLIP Bridge Agent: CONTINUOUS mode")
            else:
                print("AUTOCLIP Bridge Agent: ONE-SHOT mode")

            return run_worker(
                agent_id,
                continuous=args.continuous,
                stop_event=stop_event if args.continuous else None,
            )
        finally:
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)
    finally:
        lock_handle.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("AGENT ERROR:", str(exc), file=sys.stderr)
        sys.exit(1)
