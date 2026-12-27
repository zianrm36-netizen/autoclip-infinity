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
EVIDENCE_MAX_CHARS = 1000


def build_prompt(candidates: list[dict[str, Any]]) -> str:
    """Build single batch verification prompt."""
    lines = [
        "Verify subtitle candidates for a video clipping pipeline.",
        "Each item is a complete proposed clip; assess the whole mini-story, not only its first sentence.",
        "For story candidates, inspect Hook, Attention, Reveal, and Payoff together and verify that their sequence is coherent and transcript-grounded.",
        "The candidate category labels the opening stage, not the genre of the whole clip; do not reject a complete product-review story as a category mismatch merely because its opening is labeled HOOK.",
        "For product reviews, a concise selection challenge or comparative question is a valid HOOK when the clip then provides product context, a grounded demonstration, and a spoken verdict. A product-name opening may provide context when a concrete differentiator follows immediately and the same clip contains a grounded demonstration or verdict; a bare product name alone is not a valid hook.",
        "A feature -> demonstration -> verdict sequence is one cohesive product-review mini-story when every stage refers to the same named product, even if the visuals move from presenter to sample photos or include a brief relevant reaction.",
        "Do not call a single-product feature/demo/result sequence mixed categories merely because it contains specifications, sample images, and a spoken verdict; reject it only when stages switch to a different product or unrelated subject.",
        "Judge semantic meaning, not keyword overlap or generic narration.",
        "Visual frames are sparse samples. Use them only as corroboration; a generic wide shot of people watching or discussing results does not contradict spoken product-review evidence.",
        "Reject visual alignment only when the sampled frame clearly contradicts the candidate's claimed subject or action.",
        "A high confidence score means you are confident in your judgment; it does NOT mean the candidate is valid.",
        "Set verified=true only when the evidence clearly demonstrates the category.",
        "Set verified=false when evidence is generic, unrelated, ambiguous, or does not support the category.",
        "The reason must briefly explain the category evidence or why it does not qualify.",
        "",
        "Categories:",
    ]
    for cat, desc in CATEGORY_DESCRIPTIONS.items():
        lines.append(f"- {cat}: {desc}")
    lines.append("")
    lines.append("Candidates:")
    for i, c in enumerate(candidates):
        cat = c.get("category", "?")
        clip_type = c.get("tipe", c.get("type", "story"))
        reason = str(c.get("ai_discovery_reason", c.get("reason", "")))[:240]
        text = (c.get("evidence", "") or "")[:EVIDENCE_MAX_CHARS]
        lines.append(f"[{i}] {cat} | type={clip_type} | full transcript evidence: {text}")
        if reason:
            lines.append(f"    editorial_reason: {reason}")
        stages = c.get("segmen") or c.get("stages")
        if isinstance(stages, dict):
            for stage_name in ("hook", "attention", "reveal", "payoff", "moment"):
                stage = stages.get(stage_name)
                if not isinstance(stage, dict):
                    continue
                stage_text = stage.get("teks", stage.get("text", ""))
                if not isinstance(stage_text, str) or not stage_text.strip():
                    continue
                stage_start = stage.get("start", stage.get("start_seconds", "?"))
                stage_end = stage.get("end", stage.get("end_seconds", "?"))
                lines.append(
                    f"    {stage_name.upper()} [{stage_start}-{stage_end}s]: {stage_text[:350]}"
                )
        visual = c.get("visual_context", [])
        if isinstance(visual, list) and visual:
            for scene in visual[:3]:
                if not isinstance(scene, dict):
                    continue
                description = str(scene.get("description", ""))[:250]
                action = str(scene.get("action", ""))[:120]
                stamp = scene.get("timestamp_seconds")
                lines.append(f"    visual_frame@{stamp}s: {description}; action: {action}")
    lines.append("")
    lines.append("Return ONLY JSON (no markdown, no prose):")
    lines.append('{"results":[{"index":0,"verified":true,"confidence":8,"reason":"evidence supports category"}]}')
    lines.append(
        "Output contract: return exactly one JSON object with a top-level results array. "
        "Include one item for every candidate, in candidate order. Each item must contain "
        "integer index, boolean verified, integer confidence from 0 to 10, and a short reason. "
        "Do not return a bare object, markdown, or prose."
    )
    lines.append(
        "Rules: confidence 0-10 measures certainty in the judgment, not validity. "
        "verified=true only when the assigned category is semantically supported. "
        "A confident rejection must use verified=false even with high confidence. "
        "reason must be specific and non-empty (max 60 chars)."
    )
    return "\n".join(lines)


def parse_response(
    text: str, expected_count: int | None = None
) -> dict[int, dict[str, Any]]:
    """Parse verifier output without weakening the explicit verified/confidence contract."""
    if not text or not text.strip():
        raise ValueError("empty response")
    cleaned = text.strip()
    if cleaned.startswith(chr(96) * 3):
        cleaned = re.sub(r"^" + re.escape(chr(96) * 3) + r"(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*" + re.escape(chr(96) * 3) + r"$", "", cleaned)
    decoder = json.JSONDecoder()
    last_error: json.JSONDecodeError | None = None
    data: dict[str, Any] | None = None
    for match in re.finditer("{", cleaned):
        try:
            candidate, _end = decoder.raw_decode(cleaned[match.start():])
        except json.JSONDecodeError as exc:
            last_error = exc
            continue
        if not isinstance(candidate, dict):
            continue
        if isinstance(candidate.get("results"), list):
            data = candidate
            break
        if data is None:
            data = candidate

    if data is None:
        if last_error is not None:
            raise ValueError(f"invalid JSON: {last_error}") from last_error
        if "{" not in cleaned:
            raise ValueError("no JSON object found")
        raise ValueError("results field missing or not a list")

    items = data.get("results")
    if isinstance(items, dict):
        normalized_items = []
        for key, value in items.items():
            if isinstance(value, dict):
                item = dict(value)
                if "index" not in item and str(key).isdigit():
                    item["index"] = int(key)
                normalized_items.append(item)
        items = normalized_items
    if not isinstance(items, list):
        for alias in ("verification_results", "verifications", "candidates", "items"):
            if isinstance(data.get(alias), list):
                items = data[alias]
                break
    if not isinstance(items, list):
        nested = data.get("result", data.get("verification"))
        if isinstance(nested, dict):
            if isinstance(nested.get("results"), list):
                items = nested["results"]
            elif isinstance(nested.get("verified"), bool):
                items = [nested]
    if not isinstance(items, list) and expected_count == 1 and isinstance(data.get("verified"), bool):
        items = [data]
    if not isinstance(items, list):
        raise ValueError("results field missing or not a list")

    parsed: dict[int, dict[str, Any]] = {}
    for position, original in enumerate(items):
        if not isinstance(original, dict):
            raise ValueError(f"result at position {position} must be an object")
        item = dict(original)
        if "index" not in item and "candidate_index" in item:
            item["index"] = item["candidate_index"]
        if "verified" not in item and isinstance(item.get("is_verified"), bool):
            item["verified"] = item["is_verified"]
        if "reason" not in item:
            item["reason"] = item.get("explanation", item.get("rationale", ""))
        if "index" not in item and expected_count is not None and len(items) == expected_count:
            item["index"] = position
        if "index" not in item and expected_count == 1 and len(items) == 1:
            item["index"] = 0

        idx = item.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
            raise ValueError(f"result at position {position} has an invalid index")
        if idx in parsed:
            raise ValueError(f"duplicate result index: {idx}")
        verified = item.get("verified")
        if not isinstance(verified, bool):
            raise ValueError(f"result {idx} verified must be a boolean")
        confidence = item.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, int):
            raise ValueError(f"result {idx} confidence must be an integer")
        if not 0 <= confidence <= 10:
            raise ValueError(f"result {idx} confidence must be between 0 and 10")
        reason = item.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError(f"result {idx} reason must be a string")
        parsed[idx] = {"verified": verified, "confidence": confidence, "reason": reason[:120]}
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
    if (
        isinstance(min_confidence, bool)
        or not isinstance(min_confidence, int)
        or not 0 <= min_confidence <= 10
    ):
        raise ValueError("min_confidence must be an integer between 0 and 10")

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
    parsed: dict[int, dict[str, Any]] | None = None
    last_failure = "empty_response"
    for attempt in range(2):
        active_prompt = prompt
        if attempt == 1:
            active_prompt += (
                "\n\nFORMAT REPAIR REQUIRED: the previous response did not satisfy the verifier schema. "
                "Return exactly one JSON object and no markdown/prose. The top-level key must be results, "
                "whose value is an array with exactly one object per candidate. Each object must contain "
                "index (integer), verified (boolean), confidence (integer 0-10), and reason (string). "
                "Do not omit any candidate and do not return a bare verified object."
            )
        try:
            resp = router.route_call([{"role": "user", "content": active_prompt}])
        except Exception as exc:
            last_failure = f"router_error: {type(exc).__name__}: {str(exc)[:150]}"
            continue
        if not getattr(resp, "ok", False):
            last_failure = f"router_fail: {getattr(resp, 'reason', '') or 'unknown'}"
            continue
        content = getattr(resp, "content", "") or ""
        if not content.strip():
            last_failure = "empty_response"
            continue
        try:
            parsed = parse_response(content, expected_count=len(candidates))
        except (ValueError, json.JSONDecodeError) as exc:
            last_failure = f"parse_error: {str(exc)[:150]}"
            parsed = None
            continue
        if not parsed:
            last_failure = "parse_error: no valid entries"
            parsed = None
            continue
        if any(index >= len(candidates) for index in parsed):
            last_failure = "parse_error: result index out of range"
            parsed = None
            continue
        expected_indices = set(range(len(candidates)))
        returned_indices = set(parsed)
        if returned_indices != expected_indices:
            missing = sorted(expected_indices - returned_indices)
            last_failure = f"incomplete_response: missing candidate indices {missing[:20]}"
            parsed = None
            continue
        break

    if parsed is None:
        return _fallback(candidates, min_confidence, last_failure)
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
