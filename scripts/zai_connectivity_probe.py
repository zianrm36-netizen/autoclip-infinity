"""One-shot direct connectivity probe for the Z.AI Standard API.

Makes exactly one non-streaming request. Never prints credentials or raw error bodies.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from router.zai_models import ZAI_DEFAULT_TEXT_MODEL, ZAI_TEXT_MODELS  # noqa: E402

ENDPOINT = "https://api.z.ai/api/paas/v4/chat/completions"
DEFAULT_MODEL = ZAI_DEFAULT_TEXT_MODEL

# Z.AI documents an inner business code in addition to the HTTP status.
# Keep messages locally-authored: never echo provider text into Actions logs.
ERRORS = {
    "1000": ("authentication_failed", "Z.AI rejected the API credential."),
    "1001": ("authentication_header_missing", "Z.AI did not receive the expected authentication header."),
    "1003": ("credential_expired", "The Z.AI credential has expired; replace it in GitHub Actions secrets."),
    "1005": ("two_factor_required", "Z.AI requires an account verification step."),
    "1113": ("insufficient_balance_or_package", "Z.AI reports insufficient balance or no applicable API usage package. Check the Standard API billing balance/package; do not retry."),
    "1211": ("unknown_model", "Z.AI does not recognize this model ID."),
    "1220": ("model_access_forbidden", "The Z.AI account/key does not have permission for this resource."),
    "1302": ("request_rate_limited", "Z.AI request-rate limit reached. Pause calls and reduce concurrency before a later retry."),
    "1305": ("provider_overloaded", "Z.AI is temporarily overloaded. Defer and retry later with bounded backoff."),
    "1308": ("usage_window_exhausted", "Z.AI usage window is exhausted. Check the provider reset time before retrying."),
    "1309": ("coding_plan_expired", "The Z.AI Coding Plan package has expired."),
    "1310": ("weekly_monthly_limit_exhausted", "Z.AI weekly/monthly usage allowance is exhausted."),
    "1311": ("model_not_in_plan", "The selected model is not included in the current subscription plan."),
    "1313": ("provider_fair_use_restriction", "Z.AI has restricted request frequency under its Fair Usage Policy; contact provider support."),
    "1314": ("enterprise_package_expired", "The Z.AI enterprise package has expired."),
    "1315": ("wrong_key_product_type", "This API key is restricted to enterprise Coding Plan scenarios; use the matching product key."),
    "1316": ("five_hour_limit_and_balance", "Z.AI five-hour usage limit is reached and extra usage balance is insufficient."),
    "1317": ("seven_day_limit_and_balance", "Z.AI seven-day usage limit is reached and extra usage balance is insufficient."),
    "1318": ("five_hour_spend_limit", "Z.AI five-hour usage limit is reached and the monthly spend limit blocks extra usage."),
    "1319": ("seven_day_spend_limit", "Z.AI seven-day usage limit is reached and the monthly spend limit blocks extra usage."),
    "1320": ("five_hour_spend_limit", "Z.AI five-hour usage limit is reached and extra usage is blocked by the spend limit."),
    "1321": ("seven_day_spend_limit", "Z.AI seven-day usage limit is reached and extra usage is blocked by the spend limit."),
}


def _write_result(path: str, result: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _safe_provider_error(body: bytes, status_code: int, model: str, latency_ms: int) -> dict:
    code = None
    try:
        parsed = json.loads(body.decode("utf-8"))
        error = parsed.get("error", {}) if isinstance(parsed, dict) else {}
        raw_code = error.get("code") if isinstance(error, dict) else None
        if raw_code is None and isinstance(parsed, dict):
            raw_code = parsed.get("code")
        if raw_code is not None and re.fullmatch(r"\d{3,4}", str(raw_code)):
            code = str(raw_code)
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError):
        pass

    category, message = ERRORS.get(
        code,
        ({
            401: ("authentication_failed", "Z.AI rejected authentication."),
            402: ("insufficient_credits_or_billing", "Z.AI reports insufficient credits or billing."),
            403: ("access_forbidden", "Z.AI denied access to this resource."),
            404: ("model_or_endpoint_not_found", "The Z.AI model or endpoint was not found."),
            429: ("unclassified_http_429", "Z.AI returned HTTP 429 without a recognized business code. Check provider status/account limits; no automatic retry was made."),
        }.get(status_code, ("provider_http_error", "Z.AI rejected the connectivity probe.")))
    )
    result = {
        "status": "failed",
        "provider": "zai",
        "model": model,
        "http_status": status_code,
        "category": category,
        "latency_ms": latency_ms,
        "message": message,
    }
    if code is not None:
        result["provider_error_code"] = code
    return result


def probe() -> tuple[int, dict]:
    api_key = os.environ.get("ZAI_API_KEY", "").strip()
    if not api_key:
        return 2, {
            "status": "not_configured",
            "provider": "zai",
            "message": "ZAI_API_KEY is not available to this workflow.",
        }

    model = os.environ.get("ZAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    if model not in ZAI_TEXT_MODELS:
        return 2, {
            "status": "not_configured",
            "provider": "zai",
            "category": "model_not_in_free_allowlist",
            "message": "Connectivity probe only permits the approved free Z.AI text models.",
        }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: ZAI_OK"}],
        "max_tokens": 256,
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
        # Exactly one call: no retry loop and no provider fallback.
        with urlopen(request, timeout=45) as response:
            status_code = response.status
            body = response.read(128 * 1024)
    except HTTPError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        return 1, _safe_provider_error(exc.read(128 * 1024), exc.code, model, latency_ms)
    except URLError as exc:
        reason_type = type(exc.reason).__name__
        return 1, {
            "status": "failed", "provider": "zai", "model": model,
            "category": "network_error", "network_error_type": reason_type,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "message": "Could not reach the Z.AI endpoint.",
        }
    except TimeoutError:
        return 1, {
            "status": "failed", "provider": "zai", "model": model,
            "category": "timeout",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "message": "Z.AI connectivity probe timed out.",
        }

    latency_ms = int((time.monotonic() - started) * 1000)
    try:
        data = json.loads(body.decode("utf-8"))
        choices = data.get("choices", []) if isinstance(data, dict) else []
        choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        message = choice.get("message", {}) if isinstance(choice, dict) else {}
        raw_content = message.get("content") if isinstance(message, dict) else None
        if isinstance(raw_content, str):
            reply = raw_content
        elif isinstance(raw_content, list):
            reply = "".join(
                part.get("text", "") for part in raw_content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
        else:
            reply = ""
        finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
        usage = data.get("usage", {}) if isinstance(data, dict) else {}
        usage = usage if isinstance(usage, dict) else {}
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError):
        return 1, {
            "status": "failed", "provider": "zai", "model": model,
            "http_status": status_code, "category": "invalid_response",
            "latency_ms": latency_ms,
            "message": "Z.AI returned HTTP success but an unexpected response shape.",
        }

    if status_code != 200 or not isinstance(reply, str) or not reply.strip():
        return 1, {
            "status": "failed", "provider": "zai", "model": model,
            "http_status": status_code, "category": "empty_or_unsuccessful_response",
            "latency_ms": latency_ms, "finish_reason": finish_reason,
            "completion_tokens": usage.get("completion_tokens"),
            "message": "Z.AI returned HTTP success but no usable final answer text.",
        }

    return 0, {
        "status": "ok", "provider": "zai", "model": model,
        "http_status": status_code, "latency_ms": latency_ms,
        "finish_reason": finish_reason,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reply_preview": reply.strip()[:80],
        "message": "Direct Z.AI Standard API connectivity verified.",
    }


def main() -> int:
    output_path = sys.argv[1] if len(sys.argv) > 1 else "zai-connectivity-result.json"
    exit_code, result = probe()
    _write_result(output_path, result)
    print(json.dumps(result, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
