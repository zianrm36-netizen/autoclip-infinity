"""OpenAI-compatible chat completions adapter base."""
from __future__ import annotations

import os
import time
from typing import Any

import requests

from .base import AdapterResponse, ProviderAdapter, error_response, ok_response


class OpenAICompatAdapter(ProviderAdapter):
    """Base for providers exposing OpenAI-compatible /chat/completions."""

    base_url: str = ""
    default_model: str = ""
    api_key_env: str = ""
    extra_headers: dict[str, str] = {}

    def _headers(self) -> dict[str, str]:
        key = os.environ.get(self.api_key_env, "")
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        if self.extra_headers:
            headers.update(self.extra_headers)
        return headers

    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": model or self.default_model,
            "messages": messages,
            "max_tokens": 4096,
        }
        started = time.time()
        try:
            resp = requests.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=timeout_s,
            )
        except requests.Timeout:
            return error_response(
                None, "timeout", latency_ms=int((time.time() - started) * 1000)
            )
        except requests.RequestException as exc:
            return error_response(
                None,
                f"network_error: {type(exc).__name__}",
                latency_ms=int((time.time() - started) * 1000),
            )

        latency_ms = int((time.time() - started) * 1000)
        if resp.status_code == 200:
            try:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                return ok_response(content, latency_ms=latency_ms, raw=data)
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                return error_response(
                    200, f"parse_error: {exc}", latency_ms=latency_ms
                )

        retry_after = None
        ra_hdr = resp.headers.get("Retry-After")
        if ra_hdr is not None:
            try:
                retry_after = float(ra_hdr)
            except (TypeError, ValueError):
                retry_after = None

        return error_response(
            resp.status_code,
            self._reason_from_status(resp.status_code),
            retry_after_s=retry_after,
            latency_ms=latency_ms,
        )

    @staticmethod
    def _reason_from_status(status: int) -> str:
        if status == 429:
            return "rate_limit"
        if status == 401:
            return "auth_error"
        if status == 402:
            return "insufficient_credits"
        if status == 403:
            return "forbidden"
        if status == 404:
            return "model_not_found"
        if 500 <= status < 600:
            return "server_error"
        if 400 <= status < 500:
            return "bad_request"
        return f"http_{status}"
