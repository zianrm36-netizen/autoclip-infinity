"""Z.AI Standard API adapter restricted to the approved free Flash models."""
from __future__ import annotations

import os
from typing import Any

from .openai_compat import OpenAICompatAdapter
from .base import AdapterResponse, error_response
from ..zai_models import (
    ZAI_ALLOWED_MODELS,
    ZAI_DEFAULT_TEXT_MODEL,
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

        return super().call(messages, model=selected_model, timeout_s=timeout_s)
