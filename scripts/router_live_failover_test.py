#!/usr/bin/env python3
"""M3.4 Real-world failover live test.

Real HTTP calls to Groq, Gemini, OpenRouter with valid keys from .env.
Simulates outages by pointing adapters to unreachable URLs (fast ConnectionRefused).
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def load_env():
    env_path = REPO / ".env"
    if not env_path.exists():
        print(f"ERROR: {env_path} not found")
        sys.exit(2)
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ[k.strip()] = v.strip()


def kill_provider(adapter, dead_url="http://127.0.0.1:1/v1"):
    cls = type(adapter)
    return type(cls.__name__ + "Dead", (cls,), {"base_url": dead_url})()


def main():
    load_env()
    from router import AIClipRouter, AllProvidersExhausted, RouterConfig
    from router.adapters import build_adapters

    msgs = [{"role": "user", "content": "Reply with just: OK"}]
    cfg = RouterConfig(order=["groq", "gemini", "openrouter"], max_retries=0, timeout_s=10.0)
    pass_count = 0
    fail_count = 0

    # T1: all healthy — first provider handles call
    print("\n=== T1: all healthy — first provider handles call ===")
    adapters = build_adapters()
    router = AIClipRouter(adapters, cfg)
    try:
        resp = router.route_call(msgs)
        groq_used = router.states["groq"].last_success_ts > 0
        print(f"  ok={resp.ok}, groq_used={groq_used}, content={(resp.content or '')[:40]!r}")
        if resp.ok and groq_used:
            pass_count += 1
            print("  PASS")
        else:
            fail_count += 1
            print("  FAIL")
    except Exception as e:
        print(f"  exception: {e}")
        fail_count += 1
        print("  FAIL")

    # T2: groq down (dead URL) -> cascade
    print("\n=== T2: groq down (dead URL) -> cascade ===")
    adapters2 = build_adapters()
    adapters2["groq"] = kill_provider(adapters2["groq"])
    router2 = AIClipRouter(adapters2, cfg)
    try:
        resp2 = router2.route_call(msgs)
        groq_st = router2.states["groq"].status.value
        gemini_used = router2.states["gemini"].last_success_ts > 0
        print(f"  ok={resp2.ok}, groq_status={groq_st}, gemini_used={gemini_used}")
        if resp2.ok and groq_st != "HEALTHY" and gemini_used:
            pass_count += 1
            print("  PASS")
        else:
            fail_count += 1
            print("  FAIL")
    except Exception as e:
        print(f"  exception: {e}")
        fail_count += 1
        print("  FAIL")

    # T3: all down -> AllProvidersExhausted
    print("\n=== T3: all providers down -> AllProvidersExhausted ===")
    adapters3 = build_adapters()
    for name in list(adapters3.keys()):
        adapters3[name] = kill_provider(adapters3[name])
    router3 = AIClipRouter(adapters3, cfg)
    try:
        resp3 = router3.route_call(msgs)
        print(f"  unexpected success: {resp3.ok}")
        fail_count += 1
        print("  FAIL")
    except AllProvidersExhausted as e:
        n = len(e.reasons)
        print(f"  AllProvidersExhausted with {n} reasons")
        if n == 3:
            pass_count += 1
            print("  PASS")
        else:
            fail_count += 1
            print("  FAIL")

    # T4: persistence across restart
    print("\n=== T4: persistence — degraded groq survives restart ===")
    with tempfile.TemporaryDirectory() as td:
        state_file = Path(td) / "state.json"
        adapters4 = build_adapters()
        adapters4["groq"] = kill_provider(adapters4["groq"])
        router4 = AIClipRouter(adapters4, cfg, state_path=state_file)
        router4.route_call(msgs)
        groq_first = router4.states["groq"].status.value
        print(f"  first run: groq={groq_first}")

        adapters5 = build_adapters()
        router5 = AIClipRouter(adapters5, cfg, state_path=state_file)
        groq_second = router5.states["groq"].status.value
        print(f"  after restart: groq={groq_second}")
        if groq_second == groq_first and groq_second != "HEALTHY":
            pass_count += 1
            print("  PASS (state persisted)")
        else:
            fail_count += 1
            print("  FAIL")

    print(f"\n=== SUMMARY: {pass_count} PASS, {fail_count} FAIL ===")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
