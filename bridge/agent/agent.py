#!/usr/bin/env python3
"""Safe, allowlisted AUTOCLIP Ubuntu development agent.

This agent never executes commands supplied by a Bridge task. It only runs
fixed diagnostic/git/test commands against the configured repository.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path

VERSION = "0.2.0"
AGENT_PREFIX = "ubuntu-dev-"
MAX_OUTPUT = 8000
TEST_COMMANDS = {
    "all": [],  # handled as an explicit sequence below
    "router": [sys.executable, "-m", "unittest", "discover", "-s", "router/tests", "-t", ".", "-b"],
    "harp": [sys.executable, "-m", "unittest", "discover", "-s", "scripts/harp_v3", "-t", ".", "-b"],
    "pipeline": [sys.executable, "-m", "unittest", "discover", "-s", "scripts/pipeline", "-t", ".", "-b"],
    "cli": [sys.executable, "-m", "unittest", "-b", "scripts/test_autoclip_cli.py"],
    "bridge": ["node", "--test"],
    "agent": [sys.executable, "-m", "unittest", "bridge.agent.test_agent", "-v"],
}


class AgentError(RuntimeError):
    pass


class BridgeClient:
    def __init__(self, base_url: str, secret: str, timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.secret = secret
        self.timeout = timeout

    def request(self, path: str, payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path,
            data=body,
            headers={
                "Authorization": "Bearer " + self.secret,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                data = response.read(16001)
        except urllib.error.HTTPError as exc:
            # Do not reflect arbitrary server bodies into logs or task results.
            exc.close()
            raise AgentError(f"Bridge HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise AgentError(f"Bridge connection failed: {exc}") from exc
        if len(data) > 16000:
            raise AgentError("Bridge response exceeded the size limit")
        try:
            parsed = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentError("Bridge returned invalid JSON") from exc
        if not isinstance(parsed, dict) or parsed.get("ok") is not True:
            raise AgentError("Bridge rejected the request or returned an invalid response")
        return parsed


def run_fixed(command: list[str], cwd: Path, timeout: int = 240) -> dict:
    """Run only a locally defined command; never accept command strings remotely."""
    try:
        # Never expose Bridge credentials or other obvious secrets to test code.
        child_env = {
            key: value for key, value in os.environ.items()
            if not any(marker in key.upper() for marker in (
                "TOKEN", "SECRET", "PASSWORD", "API_KEY", "APIKEY", "ACCESS_KEY", "PRIVATE_KEY", "CREDENTIAL"
            ))
        }
        child_env["PYTHONUNBUFFERED"] = "1"
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
            env=child_env,
        )
        output = completed.stdout or ""
        return {
            "exit_code": completed.returncode,
            "output": output[-MAX_OUTPUT:],
            "truncated": len(output) > MAX_OUTPUT,
        }
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        return {"exit_code": 124, "output": str(output)[-MAX_OUTPUT:] + "\n[timeout]", "truncated": True}


def execute_task(task: dict, repo: Path) -> dict:
    action = task.get("action")
    payload = task.get("payload") or {}
    if not isinstance(payload, dict):
        raise AgentError("Task payload must be an object")

    if action == "agent_diagnostics":
        if payload:
            raise AgentError("Diagnostics task does not accept parameters")
        return {
            "agent_version": VERSION,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "repo_path_configured": True,
        }

    if action == "repo_status":
        if payload:
            raise AgentError("Repo status task does not accept parameters")
        result = run_fixed(["git", "status", "--short", "--branch"], repo, timeout=20)
        if result["exit_code"] != 0:
            raise AgentError(result["output"] or "git status failed")
        return result

    if action == "run_tests":
        suite = payload.get("suite")
        if set(payload) != {"suite"} or suite not in TEST_COMMANDS:
            raise AgentError("Unsupported test suite")
        if suite == "all":
            combined = []
            for name in ("router", "harp", "pipeline", "cli", "bridge", "agent"):
                subtask = {"action": "run_tests", "payload": {"suite": name}}
                combined.append({"suite": name, **execute_task(subtask, repo)})
            return {"suites": combined}
        command = TEST_COMMANDS[suite]
        if suite == "bridge":
            # Avoid shell expansion: enumerate test files from a fixed directory.
            test_dir = repo / "bridge" / "tests"
            files = sorted(str(p) for p in test_dir.glob("*.test.mjs"))
            if not files:
                raise AgentError("No Bridge test files found")
            command = ["node", "--test", *files]
        result = run_fixed(command, repo, timeout=600)
        if result["exit_code"] != 0:
            raise AgentError(json.dumps(result, ensure_ascii=False))
        return {"suite": suite, **result}

    raise AgentError("Unsupported task action")


def heartbeat_loop(client: BridgeClient, task_id: str, lease_token: str, stop: threading.Event):
    while not stop.wait(60):
        try:
            client.request(
                f"/v1/agent/tasks/{task_id}/heartbeat",
                {"lease_token": lease_token},
            )
        except Exception:
            # Result submission will report lease loss if the lease cannot be renewed.
            return


def process_task(client: BridgeClient, task: dict, repo: Path) -> None:
    task_id = task.get("id")
    lease_token = task.get("lease_token")
    if (
        not isinstance(task_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", task_id, re.I)
        or not isinstance(lease_token, str)
        or not re.fullmatch(r"[0-9a-f-]{36}", lease_token, re.I)
    ):
        raise AgentError("Claimed task is missing a valid task ID or lease")
    stop = threading.Event()
    heartbeat = threading.Thread(
        target=heartbeat_loop, args=(client, task_id, lease_token, stop), daemon=True
    )
    heartbeat.start()
    try:
        result = execute_task(task, repo)
        body = {"lease_token": lease_token, "status": "succeeded", "result": result}
    except Exception as exc:
        body = {"lease_token": lease_token, "status": "failed", "error": str(exc)[:2000]}
    finally:
        stop.set()
        heartbeat.join(timeout=2)
    client.request(f"/v1/agent/tasks/{task_id}/result", body)


def main() -> int:
    parser = argparse.ArgumentParser(description="AUTOCLIP safe Ubuntu Bridge agent")
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument("--poll-interval", type=int, default=15)
    args = parser.parse_args()

    base_url = os.environ.get("AUTCLIP_BRIDGE_URL", "").strip()
    secret = os.environ.get("AUTCLIP_BRIDGE_SECRET", "")
    repo_value = os.environ.get("AUTCLIP_REPO_PATH", "").strip()
    parsed_url = urlsplit(base_url)
    if (
        parsed_url.scheme != "https" or not parsed_url.hostname
        or parsed_url.username or parsed_url.password
        or parsed_url.query or parsed_url.fragment
        or not secret or not repo_value
    ):
        print("Set a valid HTTPS AUTCLIP_BRIDGE_URL, AUTCLIP_BRIDGE_SECRET, and AUTCLIP_REPO_PATH.", file=sys.stderr)
        return 2

    repo = Path(repo_value).expanduser().resolve()
    if not (repo / ".git").exists():
        print("AUTCLIP_REPO_PATH must point to an existing Git repository.", file=sys.stderr)
        return 2

    agent_id = os.environ.get("AUTCLIP_AGENT_ID", "ubuntu-dev-01")
    if not agent_id.startswith(AGENT_PREFIX) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", agent_id):
        print(f"AUTCLIP_AGENT_ID must be a valid ID starting with {AGENT_PREFIX}", file=sys.stderr)
        return 2

    client = BridgeClient(base_url, secret)
    while True:
        try:
            response = client.request("/v1/agent/poll", {"agent_id": agent_id})
            task = response.get("task")
            if task:
                process_task(client, task, repo)
            elif args.once:
                return 0
        except Exception as exc:
            print(f"agent warning: {exc}", file=sys.stderr)
            if args.once:
                return 1
        if args.once:
            return 0
        time.sleep(max(5, min(args.poll_interval, 300)))


if __name__ == "__main__":
    raise SystemExit(main())
