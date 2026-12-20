"""Google Gemini adapter (custom API — not OpenAI-compatible)."""
from __future__ import annotations

import os
import time
from typing import Any

import requests

from .base import AdapterResponse, ProviderAdapter, error_response, ok_response


class GeminiAdapter(ProviderAdapter):
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta"
    default_model = "gemini-3.5-flash-lite"
    api_key_env = "GEMINI_API_KEY"

    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        model_name = model or self.default_model
        key = os.environ.get(self.api_key_env, "")
        url = f"{self.base_url}/models/{model_name}:generateContent"

        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system_parts.append(content)
            else:
                gem_role = "model" if role == "assistant" else "user"
                contents.append({"role": gem_role, "parts": [{"text": content}]})

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
            },
        }
        if system_parts:
            payload["systemInstruction"] = {
                "parts": [{"text": "\n\n".join(system_parts)}]
            }

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": key,
        }

        started = time.time()
        try:
            resp = requests.post(
                url,
                headers=headers,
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
                parts = data["candidates"][0]["content"]["parts"]
                content = "".join(p.get("text", "") for p in parts)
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
        if status == 403:
            return "forbidden"
        if status == 404:
            return "model_not_found"
        if 500 <= status < 600:
            return "server_error"
        if 400 <= status < 500:
            return "bad_request"
        return f"http_{status}"
