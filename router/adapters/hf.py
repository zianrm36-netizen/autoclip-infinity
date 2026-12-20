"""Hugging Face Inference adapter (custom, text generation style)."""
from __future__ import annotations

import os
import time
from typing import Any

import requests

from .base import AdapterResponse, ProviderAdapter, error_response, ok_response


class HFAdapter(ProviderAdapter):
    name = "hf"
    base_url = "https://api-inference.huggingface.co/models"
    default_model = "mistralai/Mistral-7B-Instruct-v0.3"
    api_key_env = "HF_API_TOKEN"

    @staticmethod
    def _flatten_messages(messages: list[dict[str, Any]]) -> str:
        """Convert chat messages into a single instruction prompt."""
        parts: list[str] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                parts.append(f"[SYSTEM]\n{content}")
            elif role == "assistant":
                parts.append(f"[ASSISTANT]\n{content}")
            else:
                parts.append(f"[USER]\n{content}")
        parts.append("[ASSISTANT]")
        return "\n\n".join(parts)

    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        model_name = model or self.default_model
        key = os.environ.get(self.api_key_env, "")
        url = f"{self.base_url}/{model_name}"

        prompt = self._flatten_messages(messages)
        payload = {
            "inputs": prompt,
            "parameters": {
                "max_new_tokens": 512,
                "return_full_text": False,
            },
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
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
                if isinstance(data, list) and data:
                    first = data[0]
                    content = first.get("generated_text", "")
                elif isinstance(data, dict):
                    content = data.get("generated_text", "")
                else:
                    return error_response(
                        200, f"parse_error: unexpected shape {type(data).__name__}",
                        latency_ms=latency_ms,
                    )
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

        reason = self._reason_from_status(resp.status_code)
        if resp.status_code == 503:
            reason = "model_loading"

        return error_response(
            resp.status_code,
            reason,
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
