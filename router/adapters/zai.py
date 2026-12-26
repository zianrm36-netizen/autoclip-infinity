"""Z.AI Standard API adapter restricted to the approved free Flash models."""
from __future__ import annotations

import os
from typing import Any

from .openai_compat import OpenAICompatAdapter
from .base import AdapterResponse, error_response
from ..zai_models import (
    ZAI_ALLOWED_MODELS,
    ZAI_DEFAULT_TEXT_MODEL,
    ZAI_TEXT_FALLBACK_MODEL,
    ZAI_TEXT_MODELS,
    ZAI_VISION_MODEL,
)


def _contains_image(messages: list[dict[str, Any]]) -> bool:
    """Recognize OpenAI-compatible image_url or typed image content parts."""
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") in {"image_url", "image"} or "image_url" in part:
                return True
    return False


class ZAIAdapter(OpenAICompatAdapter):
    name = "zai"
    base_url = "https://api.z.ai/api/paas/v4"
    default_model = ZAI_DEFAULT_TEXT_MODEL
    api_key_env = "ZAI_API_KEY"

    @staticmethod
    def _can_fallback(response: AdapterResponse) -> bool:
        # Never cycle models for authentication, billing, or permission failures.
        if response.http_status in (401, 402, 403):
            return False
        # Transient provider/network failures and HTTP-200 empty answers are bounded
        # to one alternate free text model.
        return (
            response.http_status is None
            or response.http_status == 200
            or response.http_status == 429
            or (response.http_status is not None and response.http_status >= 500)
        )

    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        has_image = _contains_image(messages)
        if model:
            selected_model = model
        elif has_image:
            selected_model = os.environ.get("ZAI_VISION_MODEL", ZAI_VISION_MODEL)
        else:
            selected_model = os.environ.get("ZAI_MODEL", self.default_model)

        # Fail closed before any network request: no paid/unapproved model IDs.
        if selected_model not in ZAI_ALLOWED_MODELS:
            return error_response(None, "unsupported_model_not_in_free_allowlist")
        if has_image and selected_model != ZAI_VISION_MODEL:
            return error_response(None, "vision_requests_require_glm_4_6v_flash")
        if not has_image and selected_model == ZAI_VISION_MODEL:
            return error_response(None, "glm_4_6v_flash_reserved_for_vision")

        first = super().call(messages, model=selected_model, timeout_s=timeout_s)
        if has_image or not self._can_fallback(first):
            return first

        fallback_model = (
            ZAI_TEXT_FALLBACK_MODEL
            if selected_model == ZAI_DEFAULT_TEXT_MODEL
            else ZAI_DEFAULT_TEXT_MODEL
        )
        if fallback_model not in ZAI_TEXT_MODELS:
            return first

        second = super().call(messages, model=fallback_model, timeout_s=timeout_s)
        if second.ok:
            second.reason = f"fallback_from_{selected_model}"
            second.latency_ms += first.latency_ms
            return second

        second.reason = (
            f"primary_{selected_model}_{first.reason or first.http_status};"
            f"fallback_{fallback_model}_{second.reason or second.http_status}"
        )
        second.latency_ms += first.latency_ms
        return second
