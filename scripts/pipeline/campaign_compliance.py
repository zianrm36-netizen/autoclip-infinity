"""Deterministic phrase/duration enforcement for explicit user campaign rules."""
from __future__ import annotations

import re
from typing import Any


def _normalize(value: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", value.casefold()).split())


def assess_campaign_compliance(
    candidates: list[dict[str, Any]], rules: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Keep only candidates meeting exact phrase exclusions/inclusions and duration constraints."""
    rules = rules if isinstance(rules, dict) else {}
    must_include = rules.get("must_include", [])
    must_avoid = rules.get("must_avoid", [])
    required_cta = rules.get("required_cta", "")
    visual_requirements = rules.get("visual_requirements", [])
    hashtags = rules.get("required_hashtags", [])
    max_duration = rules.get("max_clip_duration_seconds")
    if (
        not isinstance(must_include, list) or not isinstance(must_avoid, list)
        or not isinstance(visual_requirements, list) or not isinstance(hashtags, list)
        or not isinstance(required_cta, str)
    ):
        raise ValueError("campaign rules schema is invalid")
    deterministic_active = any((must_include, must_avoid, required_cta, hashtags, max_duration))
    advisory_active = bool(visual_requirements)
    if not deterministic_active and not advisory_active:
        return candidates, {
            "status": "not_required", "checked": 0, "passed": len(candidates),
            "rejected": 0, "items": [], "caption_text": "",
            "execution_authorized": False, "drive_write_authorized": False,
        }

    include_norm = [_normalize(item) for item in must_include]
    avoid_norm = [_normalize(item) for item in must_avoid]
    cta_norm = _normalize(required_cta) if required_cta.strip() else ""
    compliant: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []

    for index, candidate in enumerate(candidates):
        transcript_parts: list[str] = []
        segments = candidate.get("segmen")
        if isinstance(segments, dict):
            for value in segments.values():
                if isinstance(value, dict) and isinstance(value.get("teks"), str):
                    transcript_parts.append(value["teks"])
        elif isinstance(segments, list):
            transcript_parts.extend(
                value.get("text", "") for value in segments
                if isinstance(value, dict) and isinstance(value.get("text"), str)
            )
        if isinstance(candidate.get("evidence"), str):
            transcript_parts.append(candidate["evidence"])

        overlay_parts: list[str] = []
        if isinstance(candidate.get("on_screen_text"), str):
            overlay_parts.append(candidate["on_screen_text"])
        events = candidate.get("overlay_events")
        if isinstance(events, list):
            overlay_parts.extend(
                item.get("on_screen_text", "") for item in events
                if isinstance(item, dict) and isinstance(item.get("on_screen_text"), str)
            )
        transcript_chunks = [_normalize(part) for part in transcript_parts if part.strip()]
        overlay_chunks = [_normalize(part) for part in overlay_parts if part.strip()]
        evidence_chunks = transcript_chunks + overlay_chunks
        reasons: list[str] = []

        for phrase, normalized in zip(must_include, include_norm):
            if normalized and not any(normalized in chunk for chunk in evidence_chunks):
                reasons.append(f"required_phrase_missing:{phrase[:80]}")
        for phrase, normalized in zip(must_avoid, avoid_norm):
            if normalized and any(normalized in chunk for chunk in evidence_chunks):
                reasons.append(f"prohibited_phrase_present:{phrase[:80]}")
        if cta_norm and not any(cta_norm in chunk for chunk in evidence_chunks):
            reasons.append("required_cta_missing")

        start, end = candidate.get("start_seconds"), candidate.get("end_seconds")
        if max_duration is not None:
            if (
                isinstance(start, bool) or not isinstance(start, (int, float))
                or isinstance(end, bool) or not isinstance(end, (int, float))
                or end <= start or end - start > max_duration
            ):
                reasons.append("clip_duration_exceeds_campaign_limit")

        item_report = {
            "index": index,
            "status": "passed" if not reasons else "rejected",
            "reasons": reasons,
        }
        reports.append(item_report)
        if not reasons:
            compliant.append(candidate)

    passed = len(compliant)
    rejected = len(candidates) - passed
    caption_parts = ([required_cta.strip()] if required_cta.strip() else []) + hashtags
    report = {
        "status": (
            "not_required" if not deterministic_active and not advisory_active
            else "rejected" if candidates and passed == 0
            else "pending_post_render_verification" if advisory_active
            else "passed" if rejected == 0
            else "partial" if passed else "rejected"
        ),
        "checked": len(candidates),
        "passed": passed,
        "rejected": rejected,
        "must_include": must_include,
        "must_avoid": must_avoid,
        "visual_requirements": visual_requirements,
        "visual_requirements_enforcement": (
            "post-render AI QC fail-closed with evidence grounded in sampled frame descriptions"
            if advisory_active else "not_applicable"
        ),
        "required_cta": required_cta,
        "required_hashtags": hashtags,
        "platform": rules.get("platform"),
        "max_clip_duration_seconds": max_duration,
        "caption_text": " ".join(caption_parts),
        "items": reports,
        "execution_authorized": False,
        "drive_write_authorized": False,
    }
    return compliant, report
