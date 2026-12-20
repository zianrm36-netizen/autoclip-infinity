#!/usr/bin/env python3
"""Smoke test — verify all 4 providers work with keys from .env.

Usage: python3 scripts/router_smoke.py
Reads .env manually (no python-dotenv dep) → loads keys → calls each provider.
NEVER prints keys — only status, model, latency, content preview.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Load .env manually (simple parser, no deps)
def load_env(path: Path) -> int:
    if not path.exists():
        return 0
    count = 0
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ[k.strip()] = v.strip()
        count += 1
    return count

# Ensure repo root on path
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from router.adapters import build_adapters  # noqa: E402


def main() -> int:
    env_path = REPO / ".env"
    loaded = load_env(env_path)
    if loaded == 0:
        # Cloud mode fallback: keys come from process env (GitHub Secrets)
        present = [k for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY")
                   if os.environ.get(k)]
        if not present:
            print("ERROR: no .env and no provider keys in env. Copy .env.example -> .env or inject env vars.")
            return 2
        print(f".env not found; using {len(present)} env var(s) from process environment: {present}")
    else:
        print(f".env loaded: {loaded} var(s) from {env_path}")

    adapters = build_adapters()
    messages = [{"role": "user", "content": "Reply with just: OK"}]
    all_ok = True
    for name, adapter in adapters.items():
        key_env = getattr(adapter, "api_key_env", "")
        key_set = bool(os.environ.get(key_env, ""))
        print(f"\n=== {name} (key {key_env}: {'SET' if key_set else 'MISSING'}) ===")
        if not key_set:
            print(f"  SKIP — {key_env} not set in .env")
            all_ok = False
            continue
        resp = adapter.call(messages, timeout_s=30.0)
        status = "OK" if resp.ok else "FAIL"
        print(f"  status={status} http={resp.http_status} latency={resp.latency_ms}ms reason={resp.reason!r}")
        if resp.ok:
            preview = (resp.content or "")[:80].replace("\n", " ")
            print(f"  content: {preview!r}")
        else:
            all_ok = False

    print("\n=== RESULT ===")
    print("ALL PROVIDERS OK" if all_ok else "SOME PROVIDERS FAILED — check .env / quotas")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
