"""Validated, portable checkpoints for completed Whisper transcription stages.

Checkpoint files are untrusted workflow artifacts. They are reusable only when
job identity, source digest, language, model, schema, and file digests all match.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

SCHEMA_VERSION = 1
MODEL_NAME = "large-v3-turbo"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_identity(task_id: str, job_id: str, source_sha256: str, language: str) -> None:
    if not isinstance(task_id, str) or not task_id or len(task_id) > 128:
        raise ValueError("Invalid checkpoint task_id")
    if (not isinstance(job_id, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", job_id)):
        raise ValueError("Invalid checkpoint job_id")
    if (not isinstance(source_sha256, str) or len(source_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in source_sha256)):
        raise ValueError("Invalid checkpoint source SHA-256")
    if not isinstance(language, str) or not language or len(language) > 12:
        raise ValueError("Invalid checkpoint language")


def write_transcription_checkpoint(
    checkpoint_root: Path | str,
    task_id: str,
    job_id: str,
    source_sha256: str,
    language: str,
    srt_path: Path | str,
    txt_path: Path | str,
) -> Path:
    """Atomically publish a completed transcription checkpoint for artifact upload."""
    _valid_identity(task_id, job_id, source_sha256, language)
    srt_path, txt_path = Path(srt_path), Path(txt_path)
    if (srt_path.is_symlink() or txt_path.is_symlink()
            or not srt_path.is_file() or not txt_path.is_file()):
        raise ValueError("Transcription checkpoint requires regular, non-symlink SRT and TXT files")
    if srt_path.stat().st_size <= 0 or txt_path.stat().st_size <= 0:
        raise ValueError("Transcription checkpoint files must be non-empty")

    root = Path(checkpoint_root)
    if root.is_symlink():
        raise ValueError("Checkpoint root must not be a symlink")
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Checkpoint root must be a regular directory")
    target = root / job_id
    if target.is_symlink():
        raise ValueError("Checkpoint target must not be a symlink")
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise FileExistsError(f"Checkpoint already exists for job {job_id}")
        target.rmdir()

    # Build a complete directory away from the published path, then expose it
    # with one same-filesystem rename so interrupted writes cannot leave a
    # partially populated checkpoint that blocks later retries.
    with tempfile.TemporaryDirectory(prefix=".checkpoint-", dir=root) as temporary:
        staging = Path(temporary) / "published"
        staging.mkdir()
        shutil.copyfile(srt_path, staging / "transcript.srt")
        shutil.copyfile(txt_path, staging / "transcript.txt")
        metadata = {
            "schema_version": SCHEMA_VERSION,
            "task_id": task_id,
            "job_id": job_id,
            "source_sha256": source_sha256,
            "language": language,
            "model": MODEL_NAME,
            "files": {
                "transcript.srt": {
                    "size": (staging / "transcript.srt").stat().st_size,
                    "sha256": _sha256(staging / "transcript.srt"),
                },
                "transcript.txt": {
                    "size": (staging / "transcript.txt").stat().st_size,
                    "sha256": _sha256(staging / "transcript.txt"),
                },
            },
        }
        (staging / "checkpoint.json").write_text(
            json.dumps(metadata, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(staging, target)
    return target


def restore_transcription_checkpoint(
    checkpoint_root: Path | str,
    task_id: str,
    job_id: str,
    source_sha256: str,
    language: str,
    srt_path: Path | str,
    txt_path: Path | str,
) -> bool:
    """Restore only a fully matching checkpoint; invalid artifacts are ignored."""
    _valid_identity(task_id, job_id, source_sha256, language)
    root = Path(checkpoint_root)
    try:
        if root.is_symlink() or not root.is_dir():
            return False
        source = root / job_id
        metadata_path = source / "checkpoint.json"
        if source.is_symlink() or not source.is_dir() or metadata_path.is_symlink():
            return False
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            return False
        if (
            metadata.get("schema_version") != SCHEMA_VERSION
            or metadata.get("task_id") != task_id
            or metadata.get("job_id") != job_id
            or metadata.get("source_sha256") != source_sha256
            or metadata.get("language") != language
            or metadata.get("model") != MODEL_NAME
        ):
            return False
        entries = metadata.get("files")
        if not isinstance(entries, dict) or set(entries) != {"transcript.srt", "transcript.txt"}:
            return False
        for name in ("transcript.srt", "transcript.txt"):
            path = source / name
            entry = entries[name]
            if not isinstance(entry, dict) or path.is_symlink() or not path.is_file():
                return False
            if (isinstance(entry.get("size"), bool)
                    or not isinstance(entry.get("size"), int)
                    or entry["size"] <= 0
                    or path.stat().st_size != entry["size"]
                    or entry.get("sha256") != _sha256(path)):
                return False

        target_srt, target_txt = Path(srt_path), Path(txt_path)
        target_srt.parent.mkdir(parents=True, exist_ok=True)
        target_txt.parent.mkdir(parents=True, exist_ok=True)
        # Use unpredictable, exclusively-created sibling files. A predictable
        # temporary name could be pre-planted as a symlink and redirect writes.
        for source_path, target_path in (
            (source / "transcript.srt", target_srt),
            (source / "transcript.txt", target_txt),
        ):
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{target_path.name}.checkpoint-",
                dir=target_path.parent,
            )
            temporary = Path(temporary_name)
            try:
                with os.fdopen(fd, "wb") as destination, source_path.open("rb") as origin:
                    shutil.copyfileobj(origin, destination)
                    destination.flush()
                    os.fsync(destination.fileno())
                os.replace(temporary, target_path)
            finally:
                try:
                    temporary.unlink()
                except FileNotFoundError:
                    pass
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False
