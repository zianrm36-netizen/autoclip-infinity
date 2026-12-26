"""One-shot direct connectivity probe for the Z.AI Standard API.

Makes exactly one non-streaming request. Never prints credentials or raw error bodies.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ENDPOINT = "https://api.z.ai/api/paas/v4/chat/completions"
DEFAULT_MODEL = "glm-5.4"


def _write_result(path: str, result: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def probe() -> tuple[int, dict]:
    api_key = os.environ.get("ZAI_API_KEY", "").strip()
    if not api_key:
        return 2, {
            "status": "not_configured",
            "provider": "zai",
            "message": "ZAI_API_KEY is not available to this workflow.",
        }

    model = os.environ.get("ZAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: ZAI_OK"}],
        "max_tokens": 12,
        "temperature": 0,
        "stream": False,
    }
    request = Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    started = time.monotonic()
    try:
        # One call only: no retry loop and no provider fallback.
        with urlopen(request, timeout=15) as response:
            status_code = response.status
            body = response.read(128 * 1024)
    except HTTPError as exc:
        status_code = exc.code
        category = {
            401: "authentication_failed",
            402: "insufficient_credits_or_billing",
            403: "access_forbidden",
            404: "model_or_endpoint_not_found",
            429: "rate_limited",
        }.get(status_code, "provider_http_error")
        return 1, {
            "status": "failed",
            "provider": "zai",
            "model": model,
            "http_status": status_code,
            "category": category,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "message": "Z.AI rejected the connectivity probe; response body omitted for safety.",
        }
    except URLError as exc:
        reason_type = type(exc.reason).__name__
        return 1, {
            "status": "failed",
            "provider": "zai",
            "model": model,
            "category": "network_error",
            "network_error_type": reason_type,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "message": "Could not reach the Z.AI endpoint.",
        }
    except TimeoutError:
        return 1, {
            "status": "failed",
            "provider": "zai",
            "model": model,
            "category": "timeout",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "message": "Z.AI connectivity probe timed out.",
        }

    latency_ms = int((time.monotonic() - started) * 1000)
    try:
        data = json.loads(body.decode("utf-8"))
        reply = data["choices"][0]["message"]["content"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError):
        return 1, {
            "status": "failed",
            "provider": "zai",
            "model": model,
            "http_status": status_code,
            "category": "invalid_response",
            "latency_ms": latency_ms,
            "message": "Z.AI returned HTTP success but an unexpected response shape.",
        }

    if status_code != 200 or not isinstance(reply, str) or not reply.strip():
        return 1, {
            "status": "failed",
            "provider": "zai",
            "model": model,
            "http_status": status_code,
            "category": "empty_or_unsuccessful_response",
            "latency_ms": latency_ms,
            "message": "Z.AI did not return a usable text response.",
        }

    return 0, {
        "status": "ok",
        "provider": "zai",
        "model": model,
        "http_status": status_code,
        "latency_ms": latency_ms,
        "reply_preview": reply.strip()[:80],
        "message": "Direct Z.AI Standard API connectivity verified.",
    }


def main() -> int:
    output_path = sys.argv[1] if len(sys.argv) > 1 else "zai-connectivity-result.json"
    exit_code, result = probe()
    _write_result(output_path, result)
    # Safe summary only; never print headers, keys, or provider response bodies on errors.
    print(json.dumps(result, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
