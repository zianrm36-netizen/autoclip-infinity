"""JSON structured logging (from docs/FAILOVER_DESIGN.md logging schema)."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_log_file_path: Path | None = None


def set_log_file(path: Path | str | None) -> Path | None:
    """Configure optional log file. Pass None/'' to disable."""
    global _log_file_path
    if path is None or (isinstance(path, str) and not path.strip()):
        _log_file_path = None
    else:
        _log_file_path = Path(path)
    return _log_file_path


def get_log_file() -> Path | None:
    return _log_file_path


def _append_file(line: str) -> None:
    if _log_file_path is None:
        return
    try:
        _log_file_path.parent.mkdir(parents=True, exist_ok=True)
        with _log_file_path.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        # Logging must never crash the router.
        pass


def log_event(event: str, **fields: Any) -> None:
    """Emit one JSON line to stdout (and optional file). Never logs secrets."""
    payload: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
    }
    payload.update(fields)
    line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
    sys.stdout.write(line)
    sys.stdout.flush()
    _append_file(line)


def now_ms() -> int:
    return int(time.time() * 1000)
