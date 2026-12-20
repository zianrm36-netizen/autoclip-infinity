"""AI Router — failover across free AI providers."""
from .config import RouterConfig
from .core import AIClipRouter, backoff_s, classify_response
from .errors import AllProvidersExhausted, ProviderCallError, RouterError, RouterFatal
from .state import ProviderState, ProviderStatus

__all__ = [
    "RouterConfig",
    "AIClipRouter",
    "classify_response",
    "backoff_s",
    "RouterError",
    "RouterFatal",
    "AllProvidersExhausted",
    "ProviderCallError",
    "ProviderState",
    "ProviderStatus",
]
