"""Validation contract for AI Producer editing blueprints.

Blueprints are advisory data only. They never authorize rendering or Drive writes.
"""
from __future__ import annotations

import math
from typing import Any

SCHEMA_VERSION = 1
CATEGORIES = {"HOOK", "ATTENTION", "REVEAL", "PAYOFF", "CTA"}
TEXT_PLACEMENTS = {
    "top", "upper_third", "center", "lower_third", "bottom", "dynamic_safe_area"
}
MAX_CLIPS = 5
MAX_TEXT = 250


class BlueprintValidationError(ValueError):
    """Raised when an AI-generated editing blueprint violates its contract."""


def _text(value: Any, field: str, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise BlueprintValidationError(f"{field} harus berupa teks")
    value = value.strip()
    if required and not value:
        raise BlueprintValidationError(f"{field} tidak boleh kosong")
    if len(value) > MAX_TEXT:
        raise BlueprintValidationError(f"{field} melebihi batas {MAX_TEXT} karakter")
    return value


def _text_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 10:
        raise BlueprintValidationError(f"{field} harus berupa list maksimal 10 item")
    result, seen = [], set()
    for index, item in enumerate(value):
        normalized = _text(item, f"{field}[{index}]")
        if len(normalized) > 120:
            raise BlueprintValidationError(f"{field}[{index}] melebihi 120 karakter")
        if not any(char.isalnum() for char in normalized):
            raise BlueprintValidationError(f"{field}[{index}] harus mengandung huruf atau angka")
        key = normalized.casefold()
        if key not in seen:
            result.append(normalized)
            seen.add(key)
    return result


def validate_campaign_rules(raw_rules: Any) -> dict[str, Any]:
    if raw_rules is None:
        raw_rules = {}
    if not isinstance(raw_rules, dict):
        raise BlueprintValidationError("campaign_rules harus berupa object")
    must_include = _text_list(raw_rules.get("must_include"), "campaign_rules.must_include")
    must_avoid = _text_list(raw_rules.get("must_avoid"), "campaign_rules.must_avoid")
    visual_requirements = _text_list(raw_rules.get("visual_requirements"), "campaign_rules.visual_requirements")
    required_hashtags = _text_list(raw_rules.get("required_hashtags"), "campaign_rules.required_hashtags")
    if any(
        not tag.startswith("#") or not 2 <= len(tag) <= 42
        or not tag[1:].replace("_", "").isalnum()
        for tag in required_hashtags
    ):
        raise BlueprintValidationError("required_hashtags harus berupa hashtag #tag maksimal 40 karakter")
    required_cta = _text(raw_rules.get("required_cta", ""), "campaign_rules.required_cta", required=False)
    if len(required_cta) > 120:
        raise BlueprintValidationError("required_cta melebihi 120 karakter")
    if required_cta and not any(char.isalnum() for char in required_cta):
        raise BlueprintValidationError("required_cta harus mengandung huruf atau angka")
    platform = raw_rules.get("platform")
    if platform is not None and platform not in {"tiktok", "instagram_reels", "youtube_shorts", "generic"}:
        raise BlueprintValidationError("campaign_rules.platform tidak didukung")
    for required in must_include:
        for prohibited in must_avoid:
            if required.casefold() in prohibited.casefold() or prohibited.casefold() in required.casefold():
                raise BlueprintValidationError("campaign_rules must_include and must_avoid conflict")
    if required_cta and any(
        prohibited.casefold() in required_cta.casefold() for prohibited in must_avoid
    ):
        raise BlueprintValidationError("campaign_rules required_cta conflicts with must_avoid")
    if any(
        prohibited.casefold() in tag.casefold()
        for tag in required_hashtags for prohibited in must_avoid
    ):
        raise BlueprintValidationError("campaign_rules required_hashtags conflict with must_avoid")
    max_duration = raw_rules.get("max_clip_duration_seconds")
    if max_duration is not None and (
        isinstance(max_duration, bool) or not isinstance(max_duration, int) or not 25 <= max_duration <= 60
    ):
        raise BlueprintValidationError("max_clip_duration_seconds harus integer 25-60")
    return {
        "must_include": must_include,
        "must_avoid": must_avoid,
        "visual_requirements": visual_requirements,
        "required_cta": required_cta,
        "required_hashtags": required_hashtags,
        "platform": platform,
        "max_clip_duration_seconds": max_duration,
    }



def validate_blueprint(raw: Any) -> dict[str, Any]:
    """Validate and normalize a bounded, non-executable editing blueprint."""
    if not isinstance(raw, dict):
        raise BlueprintValidationError("blueprint harus berupa object")
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise BlueprintValidationError("schema_version blueprint tidak didukung")

    campaign_rules = validate_campaign_rules(raw.get("campaign_rules", {}))
    result = {
        "schema_version": SCHEMA_VERSION,
        "campaign_type": _text(raw.get("campaign_type"), "campaign_type"),
        "target_audience": _text(raw.get("target_audience"), "target_audience"),
        "objective": _text(raw.get("objective"), "objective"),
        "creative_concept": _text(raw.get("creative_concept"), "creative_concept"),
        "campaign_rules": campaign_rules,
    }
    clips = raw.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= MAX_CLIPS:
        raise BlueprintValidationError(f"clips harus berisi 1 sampai {MAX_CLIPS} item")

    normalized = []
    for index, clip in enumerate(clips):
        prefix = f"clips[{index}]"
        if not isinstance(clip, dict):
            raise BlueprintValidationError(f"{prefix} harus berupa object")
        category = clip.get("category")
        if category not in CATEGORIES:
            raise BlueprintValidationError(f"{prefix}.category tidak valid")
        placement = clip.get("text_placement")
        if placement not in TEXT_PLACEMENTS:
            raise BlueprintValidationError(f"{prefix}.text_placement tidak valid")

        start, end = clip.get("start_seconds"), clip.get("end_seconds")
        if start is None and end is None:
            pass
        elif (
            isinstance(start, bool) or isinstance(end, bool)
            or not isinstance(start, (int, float))
            or not isinstance(end, (int, float))
            or not math.isfinite(float(start))
            or not math.isfinite(float(end))
            or start < 0 or end <= start or end - start > 90
        ):
            raise BlueprintValidationError(f"{prefix} memiliki rentang waktu tidak valid")
        else:
            start, end = round(float(start), 3), round(float(end), 3)

        normalized.append({
            "clip_id": _text(clip.get("clip_id", f"CLIP_{index + 1:02d}"), f"{prefix}.clip_id"),
            "category": category,
            "start_seconds": start,
            "end_seconds": end,
            "hook": _text(clip.get("hook"), f"{prefix}.hook"),
            "story_beat": _text(clip.get("story_beat"), f"{prefix}.story_beat"),
            "on_screen_text": _text(clip.get("on_screen_text"), f"{prefix}.on_screen_text"),
            "text_placement": placement,
            "visual_direction": _text(clip.get("visual_direction"), f"{prefix}.visual_direction"),
            "subtitle_style": _text(clip.get("subtitle_style"), f"{prefix}.subtitle_style"),
            "cta": _text(clip.get("cta", ""), f"{prefix}.cta", required=False),
            "evidence": _text(clip.get("evidence", ""), f"{prefix}.evidence", required=False),
        })

    result["clips"] = normalized
    result["render_profile"] = {
        "aspect_ratio": "9:16",
        "resolution": "720x1280",
        "note": "Rekomendasi saja; belum dieksekusi oleh renderer.",
    }
    result["execution_authorized"] = False
    result["drive_write_authorized"] = False
    return result


def format_blueprint(blueprint: dict[str, Any]) -> str:
    """Format validated blueprint for the existing Termux chat text view."""
    lines = [
        f"EDITING BLUEPRINT — {blueprint['campaign_type']}",
        f"Audiens: {blueprint['target_audience']}",
        f"Tujuan: {blueprint['objective']}",
        f"Konsep: {blueprint['creative_concept']}",
    ]
    rules = blueprint.get("campaign_rules", {})
    if any((rules.get("must_include"), rules.get("must_avoid"), rules.get("visual_requirements"),
            rules.get("required_cta"), rules.get("required_hashtags"), rules.get("max_clip_duration_seconds"))):
        lines.extend([
            "",
            "ATURAN CAMPAIGN (WAJIB)",
            f"Wajib: {', '.join(rules.get('must_include', [])) or '—'}",
            f"Dilarang: {', '.join(rules.get('must_avoid', [])) or '—'}",
            f"Visual: {', '.join(rules.get('visual_requirements', [])) or '—'}",
            f"CTA wajib: {rules.get('required_cta') or '—'}",
            f"Hashtag: {' '.join(rules.get('required_hashtags', [])) or '—'}",
            f"Platform: {rules.get('platform') or '—'}",
            f"Durasi maksimum: {rules.get('max_clip_duration_seconds') or '—'}",
        ])
    for clip in blueprint["clips"]:
        timing = (
            f"{clip['start_seconds']}–{clip['end_seconds']} detik"
            if clip["start_seconds"] is not None else "timestamp perlu ditentukan dari video/transkrip"
        )
        lines.extend([
            "",
            f"{clip['clip_id']} · {clip['category']} · {timing}",
            f"Hook: {clip['hook']}",
            f"Alur: {clip['story_beat']}",
            f"Teks layar: {clip['on_screen_text']}",
            f"Posisi teks: {clip['text_placement']}",
            f"Arah visual: {clip['visual_direction']}",
            f"Subtitle: {clip['subtitle_style']}",
            f"CTA: {clip['cta'] or 'Tidak diperlukan'}",
            f"Bukti konteks: {clip['evidence'] or 'Belum ada kutipan sumber; sistem akan mencari bukti dari transkrip.'}",
        ])
    lines.extend([
        "",
        "Format target: 9:16 · 720x1280",
        "Status: rekomendasi saja — render dan upload belum diizinkan.",
    ])
    return "\n".join(lines)
