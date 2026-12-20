"""Adapter registry — build adapters dict from provider names."""
from __future__ import annotations

from .base import ProviderAdapter
from .cerebras import CerebrasAdapter
from .gemini import GeminiAdapter
from .groq import GroqAdapter
from .hf import HFAdapter
from .openrouter import OpenRouterAdapter

ADAPTER_CLASSES: dict[str, type[ProviderAdapter]] = {
    "groq": GroqAdapter,
    "gemini": GeminiAdapter,
    "cerebras": CerebrasAdapter,
    "openrouter": OpenRouterAdapter,
    "hf": HFAdapter,
}


def build_adapters(order: list[str] | None = None) -> dict[str, ProviderAdapter]:
    """Instantiate adapters for the given provider names (all 5 if None)."""
    names = order if order is not None else list(ADAPTER_CLASSES.keys())
    adapters: dict[str, ProviderAdapter] = {}
    for name in names:
        cls = ADAPTER_CLASSES.get(name)
        if cls is None:
            raise ValueError(f"unknown provider: {name}")
        adapters[name] = cls()
    return adapters


def build_router(order: list[str] | None = None):
    """Build AIClipRouter wired with adapters from registry.

    Config from env (AI_ROUTER_ORDER etc); if order given, overrides.
    """
    from ..config import RouterConfig
    from ..core import AIClipRouter

    cfg = RouterConfig.from_env()
    if order is not None:
        cfg.order = list(order)
    adapters = build_adapters(cfg.order)
    return AIClipRouter(adapters, cfg)
