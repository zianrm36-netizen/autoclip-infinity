"""Integrity-checked cache for deterministic HARP analysis outputs."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def load_harp_checkpoint(
    path: Path | str,
    *,
    task_id: str,
    job_id: str,
    source_sha256: str,
    transcript_sha256: str,
    analyzer_version: str,
) -> dict | None:
    """Return cached HARP analysis only when identity and payload checksum match."""
    try:
        checkpoint_path = Path(path)
        # Workflow artifacts are untrusted. Never follow a checkpoint symlink
        # into another workspace path, even if its target happens to parse.
        if checkpoint_path.is_symlink() or not checkpoint_path.is_file():
            return None
        envelope = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict) or envelope.get("schema_version") != SCHEMA_VERSION:
            return None
        expected = {
            "task_id": task_id,
            "job_id": job_id,
            "source_sha256": source_sha256,
            "transcript_sha256": transcript_sha256,
            "analyzer_version": analyzer_version,
        }
        if any(envelope.get(key) != value for key, value in expected.items()):
            return None
        payload = envelope.get("payload")
        if not isinstance(payload, dict) or envelope.get("payload_sha256") != _digest(payload):
            return None
        if not isinstance(payload.get("candidates"), list):
            return None
        if not isinstance(payload.get("sequences"), list):
            return None
        if not isinstance(payload.get("story_report"), dict):
            return None
        return payload
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def save_harp_checkpoint(
    path: Path | str,
    payload: dict,
    *,
    task_id: str,
    job_id: str,
    source_sha256: str,
    transcript_sha256: str,
    analyzer_version: str,
) -> Path:
    """Atomically save deterministic HARP analysis, never overwrite a valid cache."""
    if not isinstance(payload, dict):
        raise ValueError("HARP checkpoint payload must be an object")
    if not isinstance(payload.get("candidates"), list):
        raise ValueError("HARP checkpoint candidates must be a list")
    if not isinstance(payload.get("sequences"), list):
        raise ValueError("HARP checkpoint sequences must be a list")
    if not isinstance(payload.get("story_report"), dict):
        raise ValueError("HARP checkpoint story_report must be an object")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    envelope = {
        "schema_version": SCHEMA_VERSION,
        "task_id": task_id,
        "job_id": job_id,
        "source_sha256": source_sha256,
        "transcript_sha256": transcript_sha256,
        "analyzer_version": analyzer_version,
        "payload_sha256": _digest(payload),
        "payload": payload,
    }
    encoded = json.dumps(envelope, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent,
        prefix=".harp-checkpoint-", delete=False,
    ) as stream:
        temporary = Path(stream.name)
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        # Hard-link creation is atomic and refuses to overwrite an existing checkpoint.
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
