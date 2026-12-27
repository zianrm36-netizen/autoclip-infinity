"""Validate a tightly-scoped owner command from a GitHub Issues event.

The relay accepts only issues opened by the repository owner and dispatches the
existing staging workflow. Issue text is parsed as JSON data; it is never run
as shell code.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

OWNER = "zianrm36-netizen"
REPOSITORY = "zianrm36-netizen/autoclip-infinity"
ISSUE_TITLE = "[AUTOCLIP RELAY] Dispatch staging pipeline"
PREFLIGHT_SENTINEL = "__RELAY_PREFLIGHT_ONLY__"
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
LANGUAGES = {"id", "en", "ms"}
EXPECTED_KEYS = {
    "command",
    "job_id",
    "video_file",
    "language",
    "confirm_processing",
    "confirm_drive_upload",
}


class RelayValidationError(ValueError):
    """Raised when an issue is not a valid, authorized relay command."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RelayValidationError(message)


def validate_event(event: dict[str, Any]) -> dict[str, str]:
    """Return normalized workflow inputs or reject the event closed."""
    _require(event.get("action") == "opened", "Only newly opened issues are accepted.")
    repository = event.get("repository") or {}
    _require(repository.get("full_name") == REPOSITORY, "Unexpected repository.")

    sender = event.get("sender") or {}
    issue = event.get("issue") or {}
    author = issue.get("user") or {}
    _require(sender.get("login") == OWNER, "Event sender is not the repository owner.")
    _require(author.get("login") == OWNER, "Issue author is not the repository owner.")
    _require(not issue.get("pull_request"), "Pull requests are not relay commands.")
    _require(issue.get("title") == ISSUE_TITLE, "Issue title does not match relay command.")

    body = issue.get("body")
    _require(isinstance(body, str) and body.strip(), "Issue body must contain JSON.")
    try:
        command = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RelayValidationError("Issue body must be one raw JSON object.") from exc

    _require(isinstance(command, dict), "Command must be a JSON object.")
    _require(set(command) == EXPECTED_KEYS, "Command keys do not match the strict schema.")
    _require(command.get("command") in {"preflight", "process"}, "Unsupported command.")

    job_id = command.get("job_id")
    video_file = command.get("video_file")
    language = command.get("language")
    confirm_processing = command.get("confirm_processing")
    confirm_drive_upload = command.get("confirm_drive_upload")

    _require(isinstance(job_id, str) and JOB_ID_RE.fullmatch(job_id) is not None,
             "Invalid job_id.")
    _require(isinstance(video_file, str) and bool(video_file.strip()),
             "video_file must be a non-empty exact filename.")
    _require(video_file == video_file.strip(), "video_file must not have surrounding whitespace.")
    _require(len(video_file) <= 255, "video_file exceeds the filename length limit.")
    _require(not any(ord(char) < 32 or ord(char) == 127 for char in video_file),
             "video_file must not contain control characters.")
    _require(Path(video_file).name == video_file and video_file not in {".", ".."},
             "Only a filename is accepted; paths are forbidden.")
    _require(isinstance(language, str) and language in LANGUAGES, "Unsupported language.")
    _require(type(confirm_processing) is bool, "confirm_processing must be a JSON boolean.")
    _require(type(confirm_drive_upload) is bool, "confirm_drive_upload must be a JSON boolean.")

    if command["command"] == "preflight":
        _require(video_file == PREFLIGHT_SENTINEL, "Preflight requires the sentinel filename.")
        _require(confirm_processing is False and confirm_drive_upload is False,
                 "Preflight must keep both consent flags false.")
    else:
        _require(confirm_processing is True,
                 "Process command requires explicit confirm_processing=true.")

    return {
        "job_id": job_id,
        "video_file": video_file,
        "language": language,
        "confirm_processing": str(confirm_processing).lower(),
        "confirm_drive_upload": str(confirm_drive_upload).lower(),
    }


def main() -> int:
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not event_path or not output_path:
        print("Relay requires GITHUB_EVENT_PATH and GITHUB_OUTPUT.", file=sys.stderr)
        return 2
    try:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
        values = validate_event(event)
    except (OSError, json.JSONDecodeError, RelayValidationError) as exc:
        print(f"Relay rejected event: {exc}", file=sys.stderr)
        return 1

    with Path(output_path).open("a", encoding="utf-8") as output:
        for key, value in values.items():
            output.write(f"{key}={value}\n")
    print("RELAY_COMMAND_VALIDATED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
