"""AI Router — failover across free AI providers."""
from .config import RouterConfig
from .core import AIClipRouter, backoff_s, classify_response
from .logging_json import get_log_file, log_event, set_log_file
from .persistence import load_state, save_state
from .errors import AllProvidersExhausted, ProviderCallError, RouterError, RouterFatal
from .state import ProviderState, ProviderStatus

__all__ = [
    "RouterConfig",
    "AIClipRouter",
    "load_state",
    "set_log_file",
    "get_log_file",
    "log_event",
    "save_state",
    "classify_response",
    "backoff_s",
    "RouterError",
    "RouterFatal",
    "AllProvidersExhausted",
    "ProviderCallError",
    "ProviderState",
    "ProviderStatus",
]
