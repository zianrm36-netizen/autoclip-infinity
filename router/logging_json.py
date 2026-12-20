"""JSON structured logging (from docs/FAILOVER_DESIGN.md logging schema)."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from typing import Any


def log_event(event: str, **fields: Any) -> None:
    """Emit one JSON line to stdout. Never logs secrets or full prompts."""
    payload: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
    }
    payload.update(fields)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def now_ms() -> int:
    return int(time.time() * 1000)
