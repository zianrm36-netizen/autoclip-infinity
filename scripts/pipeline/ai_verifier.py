"""AI verification layer — verify story analyzer candidates via AI Router."""
from __future__ import annotations

import json
import re
from typing import Any

CATEGORY_DESCRIPTIONS = {
    "HOOK": "attention-grabbing opening, makes viewer curious",
    "ATTENTION": "problem, damage, or issue needing attention",
    "REVEAL": "process explanation, technique, or method",
    "PAYOFF": "result, outcome, or payoff of the work",
    "CTA": "call to action, asking viewers to engage",
}
DEFAULT_MIN_CONFIDENCE = 7
EVIDENCE_MAX_CHARS = 200


def build_prompt(candidates: list[dict[str, Any]]) -> str:
    """Build single batch verification prompt."""
    lines = [
        "Verify subtitle candidates for a video clipping pipeline.",
        "For each candidate, judge if the assigned category is correct.",
        "",
        "Categories:",
    ]
    for cat, desc in CATEGORY_DESCRIPTIONS.items():
        lines.append(f"- {cat}: {desc}")
    lines.append("")
    lines.append("Candidates:")
    for i, c in enumerate(candidates):
        cat = c.get("category", "?")
        text = (c.get("evidence", "") or "")[:EVIDENCE_MAX_CHARS]
        lines.append(f"[{i}] {cat} | {text}")
    lines.append("")
    lines.append("Return ONLY JSON (no markdown, no prose):")
    lines.append('{"results":[{"index":0,"verified":true,"confidence":8,"reason":"short"}]}')
    lines.append("Rules: confidence 0-10 (10=certain). verified=true if confidence>=7. reason<=60 chars.")
    return "\n".join(lines)


def parse_response(text: str) -> dict[int, dict[str, Any]]:
    """Parse AI response. Returns {index: {verified, confidence, reason}}. Raises ValueError."""
    if not text or not text.strip():
        raise ValueError("empty response")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object found")
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    items = data.get("results")
    if not isinstance(items, list):
        raise ValueError("results field missing or not a list")
    parsed: dict[int, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item["index"])
        except (KeyError, TypeError, ValueError):
            continue
        try:
            conf = int(item.get("confidence", 0))
        except (TypeError, ValueError):
            conf = 0
        parsed[idx] = {
            "verified": bool(item.get("verified", False)),
            "confidence": conf,
            "reason": str(item.get("reason", ""))[:120],
        }
    return parsed


def _find_provider_used(router: Any) -> str | None:
    try:
        states = router.states
        if not states:
            return None
        best_name, best_state = max(states.items(), key=lambda kv: kv[1].last_success_ts)
        return best_name if best_state.last_success_ts > 0 else None
    except Exception:
        return None


def _fallback(candidates: list[dict[str, Any]], min_confidence: int, reason: str) -> dict[str, Any]:
    enriched = [
        dict(c, ai_verified=False, ai_confidence=None, ai_reason="")
        for c in candidates
    ]
    return {
        "ai_verified": False,
        "ai_provider_used": None,
        "ai_confidence_threshold": min_confidence,
        "candidates_before": len(candidates),
        "candidates_after": len(enriched),
        "verified_candidates": enriched,
        "rejected_candidates": [],
        "fallback_reason": reason,
    }


def verify_candidates(
    candidates: list[dict[str, Any]],
    router: Any,
    min_confidence: int = DEFAULT_MIN_CONFIDENCE,
) -> dict[str, Any]:
    """Verify candidates via router. Fallback to heuristic on any failure."""
    if not candidates:
        return {
            "ai_verified": True,
            "ai_provider_used": None,
            "ai_confidence_threshold": min_confidence,
            "candidates_before": 0,
            "candidates_after": 0,
            "verified_candidates": [],
            "rejected_candidates": [],
            "fallback_reason": None,
        }

    prompt = build_prompt(candidates)

    try:
        resp = router.route_call([{"role": "user", "content": prompt}])
    except Exception as exc:
        return _fallback(candidates, min_confidence, f"router_error: {type(exc).__name__}: {str(exc)[:150]}")

    if not resp.ok:
        return _fallback(candidates, min_confidence, f"router_fail: {resp.reason or 'unknown'}")

    content = resp.content or ""
    if not content.strip():
        return _fallback(candidates, min_confidence, "empty_response")

    try:
        parsed = parse_response(content)
    except (ValueError, json.JSONDecodeError) as exc:
        import sys as _sys
        _sys.stderr.write(f"[ai_verifier DEBUG] parse_error content[:400]={content[:400]!r}\n")
        return _fallback(candidates, min_confidence, f"parse_error: {str(exc)[:150]}")

    if not parsed:
        return _fallback(candidates, min_confidence, "parse_error: no valid entries")

    provider_used = _find_provider_used(router)

    verified_list = []
    rejected_list = []
    for i, c in enumerate(candidates):
        v = parsed.get(i)
        if v is None:
            rejected_list.append({
                "candidate": c,
                "ai_confidence": None,
                "ai_reason": "missing_in_ai_response",
            })
            continue
        enriched = dict(c, ai_verified=v["verified"], ai_confidence=v["confidence"], ai_reason=v["reason"])
        if v["verified"] and v["confidence"] >= min_confidence:
            verified_list.append(enriched)
        else:
            rejected_list.append({
                "candidate": c,
                "ai_confidence": v["confidence"],
                "ai_reason": v["reason"],
            })

    return {
        "ai_verified": True,
        "ai_provider_used": provider_used,
        "ai_confidence_threshold": min_confidence,
        "candidates_before": len(candidates),
        "candidates_after": len(verified_list),
        "verified_candidates": verified_list,
        "rejected_candidates": rejected_list,
        "fallback_reason": None,
    }
