"""State persistence — save/load provider states to JSON."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .state import ProviderState

SCHEMA_VERSION = 1


def save_state(path: Path | str, states: dict[str, ProviderState]) -> None:
    """Atomically write state to JSON (tmp + replace)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "states": {name: st.to_dict() for name, st in states.items()},
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2))
    tmp.replace(path)


def load_state(path: Path | str) -> dict[str, ProviderState]:
    """Load state from JSON. Returns {} if missing or corrupt."""
    path = Path(path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (ValueError, OSError):
        return {}
    states_raw = data.get("states", {})
    if not isinstance(states_raw, dict):
        return {}
    out: dict[str, ProviderState] = {}
    for name, st_data in states_raw.items():
        try:
            out[name] = ProviderState.from_dict(st_data)
        except (KeyError, ValueError, TypeError):
            continue
    return out
