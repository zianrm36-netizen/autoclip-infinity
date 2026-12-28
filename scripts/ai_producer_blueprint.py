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
MAX_TEXT = 500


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


def validate_blueprint(raw: Any) -> dict[str, Any]:
    """Validate and normalize a bounded, non-executable editing blueprint."""
    if not isinstance(raw, dict):
        raise BlueprintValidationError("blueprint harus berupa object")
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise BlueprintValidationError("schema_version blueprint tidak didukung")

    result = {
        "schema_version": SCHEMA_VERSION,
        "campaign_type": _text(raw.get("campaign_type"), "campaign_type"),
        "target_audience": _text(raw.get("target_audience"), "target_audience"),
        "objective": _text(raw.get("objective"), "objective"),
        "creative_concept": _text(raw.get("creative_concept"), "creative_concept"),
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
