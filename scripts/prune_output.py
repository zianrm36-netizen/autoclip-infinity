#!/usr/bin/env python3
"""Fail-safe OUTPUT pruning planner. DRY-RUN ONLY."""

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

REMOTE = "gdrive:AUTOCLIP_INFINITY/OUTPUT"
WORKFLOW = "cloud-full-pipeline.yml"
KEEP = os.environ.get("KEEP", "5")
TOKEN = os.environ.get("GH_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")

COMPLETED = {
    "completed",
    "completed_partial",
    "completed_no_candidates",
    "completed_no_verified_candidates",
}


def command(*args):
    result = subprocess.run(
        args, capture_output=True, text=True, check=True
    )
    return result.stdout


def github_runs():
    if not TOKEN or not REPO:
        raise RuntimeError("GitHub credentials/context unavailable")

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", REPO):
        raise RuntimeError("Invalid GitHub repository")

    runs = {}
    page = 1

    while True:
        url = (
            f"https://api.github.com/repos/{REPO}/actions/workflows/"
            f"{WORKFLOW}/runs?per_page=100&page={page}"
        )
        request = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)

        if not isinstance(data, dict):
            raise RuntimeError("GitHub API response is not an object")

        batch = data.get("workflow_runs")
        total = data.get("total_count")
        if (
            not isinstance(batch, list)
            or isinstance(total, bool)
            or not isinstance(total, int)
            or total < 0
        ):
            raise RuntimeError("Invalid GitHub API response")

        for run in batch:
            if not isinstance(run, dict):
                raise RuntimeError("Invalid workflow run entry")

            raw_id = run.get("id")
            status = run.get("status")
            conclusion = run.get("conclusion")
            raw_attempt = run.get("run_attempt")

            if (
                isinstance(raw_id, bool)
                or not isinstance(raw_id, int)
                or raw_id <= 0
                or status not in ("queued", "in_progress", "completed")
                or isinstance(raw_attempt, bool)
                or not isinstance(raw_attempt, int)
                or raw_attempt <= 0
            ):
                raise RuntimeError("Incomplete workflow run metadata")

            run_id = str(raw_id)
            if run_id in runs:
                raise RuntimeError("Duplicate workflow run ID")

            if status == "completed" and not isinstance(conclusion, str):
                raise RuntimeError("Missing workflow run conclusion")

            runs[run_id] = (status, conclusion, str(raw_attempt))

        if len(runs) >= total:
            if len(runs) != total:
                raise RuntimeError("GitHub run count mismatch")
            break

        if not batch:
            raise RuntimeError("GitHub pagination incomplete")

        page += 1

    return runs

def read_report(path, expected_job_id):
    raw = command("rclone", "cat", path)
    report = json.loads(raw)
    if not isinstance(report, dict):
        raise RuntimeError("Report is not an object")

    raw_job_id = report.get("job_id")
    if not isinstance(raw_job_id, str):
        raise RuntimeError("Invalid report job_id")
    if (
        raw_job_id in (".", "..")
        or not re.fullmatch(r"[A-Za-z0-9._-]+", raw_job_id)
        or raw_job_id != expected_job_id
    ):
        raise RuntimeError("job_id does not match folder")

    status = report.get("status")
    run_id = str(report.get("github_run_id", ""))
    attempt = str(report.get("github_run_attempt", ""))
    finished = report.get("finished_at")

    if status not in COMPLETED:
        raise RuntimeError("Report is not completed")
    if not re.fullmatch(r"[0-9]+", run_id) or int(run_id) <= 0:
        raise RuntimeError("Invalid github_run_id")
    if not re.fullmatch(r"[0-9]+", attempt) or int(attempt) <= 0:
        raise RuntimeError("Invalid github_run_attempt")
    if not isinstance(finished, str) or not finished:
        raise RuntimeError("Missing finished_at")

    timestamp = datetime.fromisoformat(
        finished.replace("Z", "+00:00")
    )
    if timestamp.tzinfo is None:
        raise RuntimeError("finished_at has no timezone")

    return run_id, attempt, timestamp


def main():
    try:
        keep = int(KEEP)
    except (TypeError, ValueError):
        raise RuntimeError("KEEP must be an integer")
    if keep < 0:
        raise RuntimeError("KEEP cannot be negative")

    runs = github_runs()
    folders = command(
        "rclone", "lsf", REMOTE, "--dirs-only"
    ).splitlines()

    eligible = []
    protected = []

    for folder in folders:
        folder = folder.strip().rstrip("/")
        if (
            folder in ("", ".", "..")
            or not re.fullmatch(r"[A-Za-z0-9._-]+", folder)
        ):
            protected.append((folder, "invalid folder name"))
            continue

        try:
            modes = command(
                "rclone", "lsf", f"{REMOTE}/{folder}", "--dirs-only"
            ).splitlines()
            modes = [m.strip().rstrip("/") for m in modes]

            if not modes or any(m not in ("ANALYSIS", "PIPELINE") for m in modes):
                raise RuntimeError("Unknown or missing mode directory")

            timestamps = []
            for mode in modes:
                path = f"{REMOTE}/{folder}/{mode}/pipeline_report.json"
                run_id, attempt, finished = read_report(path, folder)

                run = runs.get(run_id)
                if run is None:
                    raise RuntimeError(f"Run {run_id} not found in GitHub")
                if run[0] != "completed" or run[1] != "success" or run[2] != attempt:
                    raise RuntimeError(f"GitHub run {run_id} is not successful")

                timestamps.append(finished)

            eligible.append((max(timestamps), folder))

        except Exception as exc:
            protected.append((folder, str(exc)))

    eligible.sort(reverse=True)
    candidates = eligible[keep:]

    print("=== AUTOCLIP OUTPUT PRUNE / DRY-RUN ===")
    print(f"Folders found: {len(folders)}")
    print(f"Eligible completed jobs: {len(eligible)}")
    print(f"Protected folders: {len(protected)}")
    print(f"Keeping newest: {keep}")
    print()

    for _, folder in eligible[:keep]:
        print(f"KEEP: {folder}")

    for folder, reason in protected:
        print(f"PROTECT: {folder} ({reason})")

    for _, folder in candidates:
        print(f"WOULD PRUNE: {folder}")

    print()
    print("DRY-RUN ONLY: no files or folders were deleted.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"PRUNING SKIPPED SAFELY: {exc}", file=sys.stderr)
        sys.exit(0)
