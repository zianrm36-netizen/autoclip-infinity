"""Cerebras adapter (OpenAI-compatible)."""
from __future__ import annotations

from .openai_compat import OpenAICompatAdapter


class CerebrasAdapter(OpenAICompatAdapter):
    name = "cerebras"
    base_url = "https://api.cerebras.ai/v1"
    default_model = "llama3.1-8b"
    api_key_env = "CEREBRAS_API_KEY"
