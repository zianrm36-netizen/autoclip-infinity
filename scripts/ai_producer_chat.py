#!/usr/bin/env python3
"""Bounded AI Producer chat entrypoint for a manual GitHub Actions workflow."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from router.adapters.registry import build_adapters
from router.config import RouterConfig
from router.core import AIClipRouter
from router.errors import AllProvidersExhausted

MAX_MESSAGES = 12
MAX_TOTAL_CHARS = 12000
MAX_MESSAGE_CHARS = 4000
PROVIDER_KEYS = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
SYSTEM_PROMPT = (
    "Kamu adalah AI Producer AUTOCLIP INFINITY. Jawab dalam Bahasa Indonesia yang "
    "natural, ringkas, ramah, dan praktis. Kamu adalah partner diskusi kreatif, "
    "belum memiliki akses langsung ke file video, Google Drive, atau mesin rendering. "
    "Jangan mengaku sudah melihat atau menganalisis video yang belum diberikan. "
    "Bantu pengguna membahas campaign, niche, target audiens, hook, storytelling, "
    "payoff, CTA, dan ide editing. Jangan menjalankan atau mengklaim menjalankan "
    "render, upload, workflow produksi, deployment, atau perubahan repository. "
    "Jangan menyarankan layanan berbayar; prioritaskan opsi gratis. Jika konteks "
    "video belum tersedia, tanyakan bahan atau informasi yang diperlukan."
)


def validate_conversation(raw: str) -> list[dict[str, str]]:
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("conversation_json bukan JSON valid") from exc
    if not isinstance(parsed, list):
        raise ValueError("conversation_json harus berupa array")
    messages: list[dict[str, str]] = []
    for item in parsed[-MAX_MESSAGES:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        content = content.strip()
        if content:
            messages.append({"role": role, "content": content[:MAX_MESSAGE_CHARS]})
    if not messages or messages[-1]["role"] != "user":
        raise ValueError("Percakapan harus diakhiri pesan pengguna")
    while messages and len(json.dumps(messages, ensure_ascii=False)) > MAX_TOTAL_CHARS:
        messages.pop(0)
    if not messages or messages[-1]["role"] != "user":
        raise ValueError("Konteks percakapan melebihi batas")
    return messages


def configured_provider_order() -> list[str]:
    configured = [name for name, env_name in PROVIDER_KEYS.items() if os.environ.get(env_name)]
    requested = [
        part.strip()
        for part in os.environ.get("AI_ROUTER_ORDER", "groq,gemini,openrouter").split(",")
        if part.strip()
    ]
    return [name for name in requested if name in configured and name in PROVIDER_KEYS]


def create_router() -> AIClipRouter | None:
    order = configured_provider_order()
    if not order:
        return None
    config = RouterConfig.from_env()
    config.order = order
    config.max_retries = 0
    adapters = build_adapters(order)
    return AIClipRouter(adapters, config)


def extract_reply(content: str) -> str:
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
    try:
        parsed: Any = json.loads(cleaned)
    except json.JSONDecodeError:
        return cleaned
    if isinstance(parsed, dict):
        for key in ("reply", "message", "content", "answer"):
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return cleaned


def generate_reply(raw_conversation: str, router_factory=create_router) -> dict[str, str]:
    try:
        conversation = validate_conversation(raw_conversation)
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}
    router = router_factory()
    if router is None:
        return {
            "status": "unavailable",
            "message": (
                "Belum ada API key provider gratis yang tersedia di GitHub Secrets. "
                "Tidak ada provider berbayar yang akan dipanggil."
            ),
        }
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *conversation]
    try:
        response = router.route_call(messages)
    except AllProvidersExhausted:
        return {
            "status": "unavailable",
            "message": (
                "Semua provider AI gratis sedang tidak tersedia atau kuotanya habis. "
                "Coba lagi nanti; tidak ada fallback berbayar."
            ),
        }
    except Exception as exc:
        return {"status": "error", "message": f"AI Router gagal ({type(exc).__name__})."}
    if not response.ok or not isinstance(response.content, str) or not response.content.strip():
        return {
            "status": "unavailable",
            "message": "AI Router belum menerima jawaban dari provider gratis. Coba lagi nanti.",
        }
    return {"status": "ok", "reply": extract_reply(response.content)[:8000]}


def write_result(path: Path, payload: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    if len(sys.argv) != 2:
        return 2
    output = Path(sys.argv[1])
    payload = generate_reply(os.environ.get("AI_PRODUCER_CONVERSATION_JSON", ""))
    write_result(output, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
