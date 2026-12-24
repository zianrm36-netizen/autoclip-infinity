"""Local-only staged upload policy simulator.

This module models safety decisions; it does not perform filesystem, rclone,
Google Drive, network, or production Cloud Runner operations. Its promotion
modes are fault-injection scenarios, not claims about Google Drive semantics.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import Enum


class State(str, Enum):
    ABSENT = "absent"
    UPLOADING = "uploading"
    UPLOADED_UNVERIFIED = "uploaded_unverified"
    VERIFIED = "verified"
    MANIFEST_PUBLISHED = "manifest_published"
    PROMOTION_STARTED = "promotion_started"
    FINAL_VERIFIED = "final_verified"
    UNRESOLVED = "unresolved"


class SafetyError(RuntimeError):
    pass


def validate_component(value: str, label: str) -> str:
    if (not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", value)
            or value in {".", ".."}):
        raise ValueError(f"Invalid {label}")
    return value


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class MemoryBackend:
    """Disposable in-memory backend; paths map to immutable byte payloads."""
    files: dict[str, bytes] = field(default_factory=dict)

    def put_new(self, path: str, data: bytes) -> None:
        if path in self.files:
            raise SafetyError(f"Refusing to overwrite existing object: {path}")
        self.files[path] = bytes(data)

    def under(self, prefix: str) -> dict[str, bytes]:
        marker = prefix.rstrip("/") + "/"
        return {p[len(marker):]: b for p, b in self.files.items() if p.startswith(marker)}

    def prefix_exists(self, prefix: str) -> bool:
        return bool(self.under(prefix))


@dataclass
class StagedAttempt:
    backend: MemoryBackend
    job_id: str
    task_id: str
    attempt_id: str
    expected: dict[str, bytes]
    state: State = State.ABSENT
    manifest_bytes: bytes | None = None

    def __post_init__(self):
        for value, label in ((self.job_id, "job_id"), (self.task_id, "task_id"),
                             (self.attempt_id, "attempt_id")):
            validate_component(value, label)
        if not self.expected:
            raise ValueError("Expected inventory must not be empty")
        for path, data in self.expected.items():
            if (not isinstance(path, str) or not path or path.startswith("/")
                    or "\\\\" in path or any(part in {"", ".", ".."} for part in path.split("/"))
                    or path == "_SUCCESS.json" or not isinstance(data, bytes)):
                raise ValueError("Unsafe expected inventory entry")
        if len(self.expected) != len(set(self.expected)):
            raise ValueError("Duplicate expected inventory path")

    @property
    def staging_prefix(self) -> str:
        return f"OUTPUT/.staging/{self.job_id}/{self.task_id}-{self.attempt_id}/PIPELINE"

    @property
    def final_prefix(self) -> str:
        return f"OUTPUT/{self.job_id}/PIPELINE"

    def check_capacity(self, available_bytes: int, reserve_bytes: int = 0) -> int:
        """Return required bytes or fail before any simulated remote write."""
        if (isinstance(available_bytes, bool) or not isinstance(available_bytes, int)
                or isinstance(reserve_bytes, bool) or not isinstance(reserve_bytes, int)
                or available_bytes < 0 or reserve_bytes < 0):
            raise ValueError("Capacity values must be non-negative integers")
        required = sum(len(data) for data in self.expected.values()) + reserve_bytes
        if available_bytes < required:
            raise SafetyError("Insufficient capacity; staging upload blocked")
        return required

    def begin(self) -> None:
        if self.state is not State.ABSENT:
            raise SafetyError("Attempt has already been started")
        if self.backend.prefix_exists(self.staging_prefix):
            raise SafetyError("Staging path already exists; never reuse it")
        self.state = State.UPLOADING

    def upload(self, path: str, data: bytes) -> None:
        if self.state is not State.UPLOADING:
            raise SafetyError("Upload is not allowed in the current state")
        if path not in self.expected or data != self.expected[path]:
            raise SafetyError("Unexpected or altered staging payload")
        self.backend.put_new(f"{self.staging_prefix}/{path}", data)

    def finish_upload(self) -> None:
        if self.state is not State.UPLOADING:
            raise SafetyError("No active upload")
        self.state = State.UPLOADED_UNVERIFIED

    def verify_staging(self) -> None:
        if self.state is not State.UPLOADED_UNVERIFIED:
            raise SafetyError("Staging is not ready for verification")
        actual = self.backend.under(self.staging_prefix)
        expected = {
            path: data for path, data in self.expected.items()
        }
        if set(actual) != set(expected):
            raise SafetyError("Staging inventory mismatch")
        for path, data in expected.items():
            remote = actual[path]
            if len(remote) != len(data) or sha256(remote) != sha256(data):
                raise SafetyError(f"Staging size/checksum mismatch: {path}")
        self.state = State.VERIFIED

    def publish_manifest(self) -> None:
        if self.state is not State.VERIFIED:
            raise SafetyError("Manifest cannot be published before verification")
        manifest = {
            "schema_version": 1,
            "job_id": self.job_id,
            "task_id": self.task_id,
            "attempt_id": self.attempt_id,
            "files": [
                {"path": p, "size": len(data), "sha256": sha256(data)}
                for p, data in sorted(self.expected.items())
            ],
        }
        payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        self.backend.put_new(f"{self.staging_prefix}/_SUCCESS.json", payload)
        self.manifest_bytes = payload
        if self.backend.files.get(f"{self.staging_prefix}/_SUCCESS.json") != payload:
            self.state = State.UNRESOLVED
            raise SafetyError("Manifest read-back mismatch")
        self.state = State.MANIFEST_PUBLISHED

    def promote(self, outcome: str = "complete") -> None:
        """Inject a fake backend outcome; never represents a real Drive move."""
        if self.state is not State.MANIFEST_PUBLISHED:
            raise SafetyError("Promotion requires a verified, published manifest")
        if self.backend.prefix_exists(self.final_prefix):
            self.state = State.UNRESOLVED
            raise SafetyError("Final path already exists; refusing overwrite")
        if outcome not in {"complete", "fail_before", "partial", "lost_response"}:
            raise ValueError("Unknown simulated promotion outcome")
        marker_path = f"{self.staging_prefix}/_SUCCESS.json"
        if (self.manifest_bytes is None
                or self.backend.files.get(marker_path) != self.manifest_bytes):
            self.state = State.UNRESOLVED
            raise SafetyError("Staging manifest read-back mismatch; refusing promotion")
        self.state = State.PROMOTION_STARTED
        staged = self.backend.under(self.staging_prefix)
        if outcome == "fail_before":
            self.state = State.UNRESOLVED
            return
        entries = list(staged.items())
        if outcome == "partial":
            entries = entries[:1]
        for relpath, data in entries:
            self.backend.put_new(f"{self.final_prefix}/{relpath}", data)
        if outcome == "partial":
            self.state = State.UNRESOLVED
        elif outcome == "lost_response":
            self.state = State.UNRESOLVED
        else:
            self.reconcile_final()

    def reconcile_final(self) -> bool:
        actual = self.backend.under(self.final_prefix)
        expected = dict(self.expected)
        expected["_SUCCESS.json"] = self.manifest_bytes or b""
        if set(actual) != set(expected):
            self.state = State.UNRESOLVED
            return False
        for path, data in expected.items():
            if actual[path] != data:
                self.state = State.UNRESOLVED
                return False
        self.state = State.FINAL_VERIFIED
        return True
