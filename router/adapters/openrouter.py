"""OpenRouter adapter (OpenAI-compatible, :free models)."""
from __future__ import annotations

from .openai_compat import OpenAICompatAdapter


class OpenRouterAdapter(OpenAICompatAdapter):
    name = "openrouter"
    base_url = "https://openrouter.ai/api/v1"
    default_model = "meta-llama/llama-3.1-8b-instruct:free"
    api_key_env = "OPENROUTER_API_KEY"
    extra_headers = {
        "HTTP-Referer": "https://github.com/zianrm36-netizen/autoclip-infinity",
        "X-Title": "AUTOCLIP INFINITY",
    }
