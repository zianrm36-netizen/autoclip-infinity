"""Integrity-checked, resumable cache for expensive pipeline stages.

A cached result is reusable only for the same job, source, transcript and stage version.
Cache files are treated as untrusted workflow artifacts and are never read through symlinks.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
_STAGE_NAME = re.compile(r"^[a-z0-9_-]{1,64}$")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


class StageCache:
    def __init__(
        self,
        *,
        save_dir: Path | str | None,
        restore_dir: Path | str | None = None,
        identity: dict[str, Any],
    ) -> None:
        self.save_dir = Path(save_dir) if save_dir is not None else None
        selected_restore = restore_dir if restore_dir is not None else save_dir
        self.restore_dir = Path(selected_restore) if selected_restore is not None else None
        self.identity = dict(identity)

    @property
    def enabled(self) -> bool:
        return self.save_dir is not None or self.restore_dir is not None

    @staticmethod
    def _path(root: Path | None, stage: str) -> Path | None:
        if root is None:
            return None
        if not isinstance(stage, str) or not _STAGE_NAME.fullmatch(stage):
            raise ValueError("invalid pipeline stage cache name")
        return root / f"{stage}.json"

    def load(self, stage: str, stage_version: str) -> Any | None:
        path = self._path(self.restore_dir, stage)
        if path is None:
            return None
        try:
            if path.is_symlink() or not path.is_file():
                return None
            envelope = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(envelope, dict) or envelope.get("schema_version") != SCHEMA_VERSION:
                return None
            expected = {"identity": self.identity, "stage": stage, "stage_version": stage_version}
            if any(envelope.get(key) != value for key, value in expected.items()):
                return None
            payload = envelope.get("payload")
            if envelope.get("payload_sha256") != _digest(payload):
                return None
            return payload
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def save(self, stage: str, stage_version: str, payload: Any) -> Path | None:
        path = self._path(self.save_dir, stage)
        if path is None:
            return None
        envelope = {
            "schema_version": SCHEMA_VERSION,
            "identity": self.identity,
            "stage": stage,
            "stage_version": stage_version,
            "payload_sha256": _digest(payload),
            "payload": payload,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(envelope, indent=2, ensure_ascii=False, sort_keys=True) + "\\n"
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{stage}-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return path
