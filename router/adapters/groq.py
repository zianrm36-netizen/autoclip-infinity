"""Groq adapter (OpenAI-compatible)."""
from __future__ import annotations

from .openai_compat import OpenAICompatAdapter


class GroqAdapter(OpenAICompatAdapter):
    name = "groq"
    base_url = "https://api.groq.com/openai/v1"
    default_model = "openai/gpt-oss-20b"
    api_key_env = "GROQ_API_KEY"
