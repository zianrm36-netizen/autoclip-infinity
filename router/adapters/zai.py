"""Z.AI Standard API adapter (OpenAI-compatible GLM chat completions)."""
from __future__ import annotations

import os
from typing import Any

from .openai_compat import OpenAICompatAdapter
from .base import AdapterResponse


class ZAIAdapter(OpenAICompatAdapter):
    name = "zai"
    base_url = "https://api.z.ai/api/paas/v4"
    default_model = "glm-5.3-flash"
    api_key_env = "ZAI_API_KEY"

    def call(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        timeout_s: float = 20.0,
    ) -> AdapterResponse:
        selected_model = model or os.environ.get("ZAI_MODEL", self.default_model)
        return super().call(messages, model=selected_model, timeout_s=timeout_s)
