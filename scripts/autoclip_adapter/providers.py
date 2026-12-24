"""Server-side, read-only Google Drive and Bridge providers.

All roots and endpoints are pinned by trusted environment configuration. No tool
argument can supply a Drive folder ID, URL, token, or Bridge endpoint.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote, urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    Request,
    build_opener,
)


class ProviderError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _read_response(request: Request, *, limit: int = 2_000_000) -> bytes:
    try:
        with _OPENER.open(request, timeout=20) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ProviderError("provider_response_too_large")
            return data
    except HTTPError as error:
        if error.code == 401:
            raise ProviderError("provider_unauthorized") from None
        if error.code == 404:
            raise ProviderError("provider_not_found") from None
        raise ProviderError("provider_http_error") from None
    except (URLError, TimeoutError, OSError):
        raise ProviderError("provider_unavailable") from None


def _json_bytes(data: bytes) -> dict[str, Any]:
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProviderError("provider_invalid_json") from None
    if not isinstance(value, dict):
        raise ProviderError("provider_invalid_response")
    return value


class GoogleOAuthTokenProvider:
    """Refreshes a Drive API access token in memory; never persists or logs it."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str):
        if not all(isinstance(x, str) and x.strip() for x in (client_id, client_secret, refresh_token)):
            raise ValueError("google_oauth_configuration_required")
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._access_token: str | None = None
        self._expires_at = 0.0

    def invalidate(self) -> None:
        self._access_token = None
        self._expires_at = 0.0

    def get_token(self) -> str:
        if self._access_token and time.time() < self._expires_at - 60:
            return self._access_token
        body = urlencode({
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "refresh_token": self._refresh_token,
            "grant_type": "refresh_token",
        }).encode("utf-8")
        request = Request(
            "https://oauth2.googleapis.com/token",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            method="POST",
        )
        payload = _json_bytes(_read_response(request, limit=64_000))
        token = payload.get("access_token")
        expires = payload.get("expires_in", 3600)
        if not isinstance(token, str) or not token or not isinstance(expires, (int, float)):
            raise ProviderError("google_oauth_refresh_failed")
        self._access_token = token
        self._expires_at = time.time() + max(60, min(float(expires), 86400))
        return token


class GoogleDriveReader:
    API_ROOT = "https://www.googleapis.com/drive/v3"

    def __init__(self, token_provider: GoogleOAuthTokenProvider, input_folder_id: str, output_folder_id: str):
        if not input_folder_id or not output_folder_id:
            raise ValueError("drive_root_ids_required")
        self._tokens = token_provider
        self.input_folder_id = input_folder_id
        self.output_folder_id = output_folder_id

    def _api(self, path: str, params: dict[str, str] | None = None, *, limit: int = 2_000_000) -> bytes:
        if not path.startswith("/") or ".." in path:
            raise ProviderError("invalid_provider_path")
        query = "?" + urlencode(params) if params else ""
        url = self.API_ROOT + path + query
        for attempt in range(2):
            request = Request(
                url,
                headers={"Authorization": "Bearer " + self._tokens.get_token(), "Accept": "application/json"},
                method="GET",
            )
            try:
                return _read_response(request, limit=limit)
            except ProviderError as error:
                if error.code == "provider_unauthorized" and attempt == 0:
                    self._tokens.invalidate()
                    continue
                raise
        raise ProviderError("drive_unavailable")

    @staticmethod
    def _escape_query(value: str) -> str:
        return value.replace("\\", "\\\\").replace("'", "\\'")

    def _list(self, query: str, *, page_size: int = 100) -> dict[str, Any]:
        page_size = max(1, min(int(page_size), 100))
        payload = _json_bytes(self._api("/files", {
            "q": query,
            "pageSize": str(page_size),
            "spaces": "drive",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime,parents,shortcutDetails)",
            "orderBy": "name",
        }, limit=1_000_000))
        files = payload.get("files", [])
        if not isinstance(files, list):
            raise ProviderError("drive_invalid_listing")
        return {"files": files, "next_page": bool(payload.get("nextPageToken"))}

    def list_direct_children(self, parent_id: str, *, page_size: int) -> dict[str, Any]:
        if parent_id not in {self.input_folder_id, self.output_folder_id}:
            raise ProviderError("drive_parent_out_of_scope")
        query = f"'{self._escape_query(parent_id)}' in parents and trashed = false"
        listing = self._list(query, page_size=page_size)
        return {
            "items": [self._normalize_item(x) for x in listing["files"] if isinstance(x, dict)],
            "next_page": listing["next_page"],
        }

    @staticmethod
    def _normalize_item(item: dict[str, Any]) -> dict[str, Any]:
        mime = item.get("mimeType")
        parents = item.get("parents", [])
        size_raw = item.get("size")
        try:
            size = int(size_raw) if size_raw is not None else 0
        except (TypeError, ValueError):
            size = -1
        return {
            "id": item.get("id"),
            "name": item.get("name"),
            "mime_type": mime,
            "size_bytes": size,
            "modified_time": item.get("modifiedTime", ""),
            "parent_ids": parents if isinstance(parents, list) else [],
            "is_folder": mime == "application/vnd.google-apps.folder",
            "is_shortcut": mime == "application/vnd.google-apps.shortcut",
        }

    def _find_child_folder(self, parent_id: str, name: str) -> dict[str, Any] | None:
        query = (
            f"'{self._escape_query(parent_id)}' in parents and "
            f"name = '{self._escape_query(name)}' and "
            "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        listing = self._list(query, page_size=10)
        matches = [
            item for item in listing["files"]
            if isinstance(item, dict)
            and item.get("name") == name
            and item.get("mimeType") == "application/vnd.google-apps.folder"
            and parent_id in item.get("parents", [])
            and isinstance(item.get("id"), str)
        ]
        if len(matches) > 1:
            raise ProviderError("drive_ambiguous_folder")
        return matches[0] if matches else None

    def _pipeline_folder(self, job_id: str) -> dict[str, Any] | None:
        job_folder = self._find_child_folder(self.output_folder_id, job_id)
        if not job_folder:
            return None
        return self._find_child_folder(job_folder["id"], "PIPELINE")

    def list_job_artifacts(self, job_id: str) -> list[dict[str, Any]]:
        pipeline = self._pipeline_folder(job_id)
        if not pipeline:
            return []
        listing = self._list(f"'{self._escape_query(pipeline['id'])}' in parents and trashed = false", page_size=100)
        items: list[dict[str, Any]] = []
        for raw in listing["files"]:
            if not isinstance(raw, dict) or pipeline["id"] not in raw.get("parents", []):
                continue
            normalized = self._normalize_item(raw)
            if normalized["is_folder"] and normalized["name"] == "clips":
                clips = self._list(f"'{self._escape_query(str(normalized['id']))}' in parents and trashed = false", page_size=100)
                for clip in clips["files"]:
                    if isinstance(clip, dict) and normalized["id"] in clip.get("parents", []):
                        items.append(self._artifact(clip, job_id))
            elif not normalized["is_folder"] and not normalized["is_shortcut"]:
                items.append(self._artifact(raw, job_id))
        return items[:200]

    def _artifact(self, item: dict[str, Any], job_id: str) -> dict[str, Any]:
        normalized = self._normalize_item(item)
        return {
            "id": normalized["id"],
            "name": normalized["name"],
            "mime_type": normalized["mime_type"],
            "size_bytes": normalized["size_bytes"],
            "parent_job_id": job_id,
            "output_root_id": self.output_folder_id,
        }

    def get_job_report(self, job_id: str) -> dict[str, Any] | None:
        pipeline = self._pipeline_folder(job_id)
        if not pipeline:
            return None
        query = (
            f"'{self._escape_query(pipeline['id'])}' in parents and "
            "name = 'pipeline_report.json' and trashed = false"
        )
        listing = self._list(query, page_size=5)
        matches = [
            item for item in listing["files"]
            if isinstance(item, dict)
            and item.get("name") == "pipeline_report.json"
            and pipeline["id"] in item.get("parents", [])
            and isinstance(item.get("id"), str)
        ]
        if not matches:
            return None
        if len(matches) != 1:
            raise ProviderError("drive_ambiguous_report")
        report_id = quote(matches[0]["id"], safe="")
        raw = self._api(f"/files/{report_id}", {"alt": "media"}, limit=1_000_000)
        report = _json_bytes(raw)
        return report if report.get("job_id") == job_id else None


class BridgeAccessJobReader:
    def __init__(self, base_url: str, access_client_id: str, access_client_secret: str):
        parsed = urlsplit(base_url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("bridge_https_base_url_required")
        if not access_client_id or not access_client_secret:
            raise ValueError("cloudflare_access_service_token_required")
        self._base_url = base_url.rstrip("/")
        self._client_id = access_client_id
        self._client_secret = access_client_secret

    def get_task_by_job_id(self, job_id: str) -> dict[str, Any] | None:
        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", job_id):
            raise ProviderError("invalid_job_id")
        path = "/v1/dashboard/jobs/" + quote(job_id, safe="")
        request = Request(
            self._base_url + path,
            headers={
                "CF-Access-Client-Id": self._client_id,
                "CF-Access-Client-Secret": self._client_secret,
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            raw = _read_response(request, limit=64_000)
        except ProviderError as error:
            if error.code == "provider_not_found":
                return None
            raise
        payload = _json_bytes(raw)
        if payload.get("ok") is not True or payload.get("job_id") != job_id:
            raise ProviderError("bridge_invalid_job_response")
        task = payload.get("task")
        if not isinstance(task, dict):
            raise ProviderError("bridge_invalid_job_response")
        return task

    def user_can_access_job(self, user_id: str, job_id: str) -> bool:
        # Single-operator boundary. No multi-user ownership is implied.
        return bool(user_id) and user_id == self._allowed_user_id

    def bind_allowed_user(self, user_id: str) -> None:
        self._allowed_user_id = user_id


class ScopedJobReader:
    """Combines the Bridge status source with Drive's exact OUTPUT job artifacts."""

    def __init__(self, bridge: BridgeAccessJobReader, drive: GoogleDriveReader):
        self._bridge = bridge
        self._drive = drive

    def get_task_by_job_id(self, job_id: str) -> dict[str, Any] | None:
        return self._bridge.get_task_by_job_id(job_id)

    def user_can_access_job(self, user_id: str, job_id: str) -> bool:
        return self._bridge.user_can_access_job(user_id, job_id)

    def list_job_artifacts(self, job_id: str) -> list[dict[str, Any]]:
        return self._drive.list_job_artifacts(job_id)

    def get_job_report(self, job_id: str) -> dict[str, Any] | None:
        return self._drive.get_job_report(job_id)


@dataclass(frozen=True)
class RuntimeConfig:
    input_folder_id: str
    output_folder_id: str
    allowed_user_id: str
    request_user_id: str
    bridge_base_url: str
    google_client_id: str
    google_client_secret: str
    google_refresh_token: str
    cloudflare_access_client_id: str
    cloudflare_access_client_secret: str

    @classmethod
    def from_env(cls) -> "RuntimeConfig":
        names = {
            "input_folder_id": "AUTOCLIP_DRIVE_INPUT_FOLDER_ID",
            "output_folder_id": "AUTOCLIP_DRIVE_OUTPUT_FOLDER_ID",
            "allowed_user_id": "AUTOCLIP_ALLOWED_USER_ID",
            "request_user_id": "AUTOCLIP_REQUEST_USER_ID",
            "bridge_base_url": "AUTOCLIP_BRIDGE_BASE_URL",
            "google_client_id": "GOOGLE_OAUTH_CLIENT_ID",
            "google_client_secret": "GOOGLE_OAUTH_CLIENT_SECRET",
            "google_refresh_token": "GOOGLE_OAUTH_REFRESH_TOKEN",
            "cloudflare_access_client_id": "CF_ACCESS_CLIENT_ID",
            "cloudflare_access_client_secret": "CF_ACCESS_CLIENT_SECRET",
        }
        values = {field: os.environ.get(env_name, "").strip() for field, env_name in names.items()}
        missing = [env_name for field, env_name in names.items() if not values[field]]
        if missing:
            raise ValueError("missing_required_environment_configuration")
        return cls(**values)


def build_runtime(config: RuntimeConfig):
    tokens = GoogleOAuthTokenProvider(
        config.google_client_id, config.google_client_secret, config.google_refresh_token
    )
    drive = GoogleDriveReader(tokens, config.input_folder_id, config.output_folder_id)
    bridge = BridgeAccessJobReader(
        config.bridge_base_url,
        config.cloudflare_access_client_id,
        config.cloudflare_access_client_secret,
    )
    bridge.bind_allowed_user(config.allowed_user_id)
    return drive, ScopedJobReader(bridge, drive), config.request_user_id
