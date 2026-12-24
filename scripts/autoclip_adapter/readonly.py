"""Read-only service layer for the AUTOCLIP chat adapter.

This module deliberately has no HTTP server, Drive SDK, Bridge client, or secrets.
Production integrations must inject narrowly scoped providers at the server boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Protocol


VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
VIDEO_MIME_PREFIX = "video/"
MAX_INPUT_ITEMS = 100
SECRET_KEY_PARTS = ("token", "secret", "password", "authorization", "credential", "lease", "api_key", "private_key")
SECRET_VALUE_PATTERNS = (
    re.compile(r"(?i)bearer\s+[a-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)(?:gh[pousr]_[a-z0-9]{20,}|sk-[a-z0-9_-]{16,})"),
)


class AdapterError(Exception):
    """Safe, caller-displayable adapter error."""

    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class AdapterContext:
    """Identity established by the authenticated host, never by model input."""

    user_id: str


class DriveReader(Protocol):
    def list_direct_children(
        self, parent_id: str, *, page_size: int
    ) -> dict[str, Any]:
        """List one page of direct children from the exact parent folder.

        Expected shape: {"items": [...], "next_page": bool}. Provider must not
        perform global Drive search or recurse into child folders.
        """


class JobReader(Protocol):
    def get_task_by_job_id(self, job_id: str) -> dict[str, Any] | None: ...
    def user_can_access_job(self, user_id: str, job_id: str) -> bool: ...
    def list_job_artifacts(self, job_id: str) -> list[dict[str, Any]]: ...
    def get_job_report(self, job_id: str) -> dict[str, Any] | None: ...


def _require_context(context: AdapterContext) -> str:
    if not isinstance(context, AdapterContext):\n        raise AdapterError("unauthorized", 401)\n    user_id = context.user_id.strip() if isinstance(context.user_id, str) else ""
    if not user_id:
        raise AdapterError("unauthorized", 401)
    return user_id


def _is_video(item: dict[str, Any]) -> bool:
    name = item.get("name")
    mime = item.get("mime_type")
    if not isinstance(name, str) or not name or name in {".", ".."}:
        return False
    if "/" in name or "\\" in name or name.startswith("."):
        return False
    extension = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return extension in VIDEO_EXTENSIONS and (
        isinstance(mime, str) and mime.lower().startswith(VIDEO_MIME_PREFIX)
    )


def _safe_text(value: Any, limit: int = 240) -> str:
    if not isinstance(value, str):
        return ""
    text = value.replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def _redact(value: Any, depth: int = 0) -> Any:
    if depth > 8:
        return "[omitted]"
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, child in value.items():
            key_text = str(key)
            if any(part in key_text.lower() for part in SECRET_KEY_PARTS):
                continue
            safe[key_text[:80]] = _redact(child, depth + 1)
        return safe
    if isinstance(value, list):
        return [_redact(child, depth + 1) for child in value[:100]]
    if isinstance(value, str):
        result = value[:4000]
        for pattern in SECRET_VALUE_PATTERNS:
            result = pattern.sub("[REDACTED]", result)
        return result
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return "[omitted]"


class ReadOnlyAutoClipAdapter:
    """Root-scoped read-only operations; write operations are intentionally absent."""

    def __init__(
        self,
        *,
        input_folder_id: str,
        output_folder_id: str,
        drive: DriveReader,
        jobs: JobReader,
    ) -> None:
        if not input_folder_id or not output_folder_id:
            raise ValueError("configured_folder_ids_required")
        self._input_folder_id = input_folder_id
        self._output_folder_id = output_folder_id
        self._drive = drive
        self._jobs = jobs

    def list_drive_inputs(self, context: AdapterContext) -> dict[str, Any]:
        _require_context(context)
        page = self._drive.list_direct_children(
            self._input_folder_id, page_size=MAX_INPUT_ITEMS
        )
        raw_items = page.get("items", []) if isinstance(page, dict) else []
        if not isinstance(raw_items, list):
            raise AdapterError("invalid_drive_response", 502)

        items = []
        for item in raw_items[:MAX_INPUT_ITEMS]:
            if not isinstance(item, dict):
                continue
            # Defense in depth: provider query and returned parent must both scope
            # each candidate to the pinned INPUT folder.
            parents = item.get("parent_ids")
            if not isinstance(parents, list) or self._input_folder_id not in parents:
                continue
            if item.get("is_folder") is True or item.get("is_shortcut") is True:
                continue
            if not _is_video(item):
                continue
            size = item.get("size_bytes")
            if not isinstance(size, int) or size < 0:
                continue
            source_id = _safe_text(item.get("id"), 160)
            if not source_id:
                continue
            items.append({
                "source_id": source_id,
                "name": _safe_text(item.get("name"), 240),
                "mime_type": _safe_text(item.get("mime_type"), 100).lower(),
                "size_bytes": size,
                "modified_time": _safe_text(item.get("modified_time"), 40),
            })

        return {
            "items": items,
            "eligible_count": len(items),
            "truncated": bool(page.get("next_page")) or len(raw_items) > MAX_INPUT_ITEMS,
        }

    def _authorized_task(self, context: AdapterContext, job_id: str) -> dict[str, Any]:
        user_id = _require_context(context)
        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", job_id):
            raise AdapterError("invalid_job_id")
        if not self._jobs.user_can_access_job(user_id, job_id):
            raise AdapterError("not_found", 404)
        task = self._jobs.get_task_by_job_id(job_id)
        if not isinstance(task, dict):
            raise AdapterError("not_found", 404)
        return task

    def get_job_status(self, context: AdapterContext, job_id: str) -> dict[str, Any]:
        task = self._authorized_task(context, job_id)
        status = task.get("status")
        mapping = {
            "queued": "queued",
            "running": "running",
            "succeeded": "completed",
            "completed": "completed",
            "failed": "failed",
        }
        if status not in mapping:
            raise AdapterError("unknown_job_state", 502)
        result = {
            "job_id": job_id,
            "status": mapping[status],
            "created_at": _safe_text(task.get("created_at"), 40),
            "updated_at": _safe_text(task.get("updated_at"), 40),
        }
        stage = task.get("stage")
        if isinstance(stage, str) and stage:
            result["stage"] = _safe_text(stage, 80)
        if status == "failed":
            result["error_summary"] = _safe_text(task.get("safe_error"), 300)
        return result

    def list_job_results(self, context: AdapterContext, job_id: str) -> dict[str, Any]:
        self._authorized_task(context, job_id)
        artifacts = self._jobs.list_job_artifacts(job_id)
        safe_items = []
        for item in artifacts:
            if not isinstance(item, dict):
                continue
            # Provider must resolve output folder server-side. Require exact
            # OUTPUT/{job_id} parent and never return arbitrary download URLs.
            if item.get("parent_job_id") != job_id:
                continue
            if item.get("output_root_id") != self._output_folder_id:
                continue
            safe_items.append({
                "artifact_id": _safe_text(item.get("id"), 160),
                "name": _safe_text(item.get("name"), 240),
                "mime_type": _safe_text(item.get("mime_type"), 100).lower(),
                "size_bytes": item.get("size_bytes") if isinstance(item.get("size_bytes"), int) and item.get("size_bytes") >= 0 else None,
            })
        return {"job_id": job_id, "items": safe_items}

    def get_job_report(self, context: AdapterContext, job_id: str) -> dict[str, Any]:
        self._authorized_task(context, job_id)
        report = self._jobs.get_job_report(job_id)
        if report is None:
            return {"job_id": job_id, "status": "not_ready"}
        if not isinstance(report, dict) or report.get("job_id") != job_id:
            raise AdapterError("invalid_report", 502)
        return {"job_id": job_id, "status": "ready", "report": _redact(report)}
