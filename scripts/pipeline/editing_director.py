"""AI editing-direction stage: converts transcript + visual evidence into safe overlays."""
from __future__ import annotations

import json
import re
from typing import Any

from router.errors import AllProvidersExhausted

PLACEMENTS = {"top", "upper_third", "center", "lower_third", "bottom", "dynamic_safe_area"}
MAX_OVERLAY_CHARS = 90


def _clean_text(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} harus berupa teks")
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value).strip()
    if not value or len(value) > MAX_OVERLAY_CHARS:
        raise ValueError(f"{field} kosong atau melebihi batas")
    return value


def parse_directions(content: str, candidate_count: int) -> list[dict[str, str]]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError("respons editing director bukan JSON valid") from exc
    items = data.get("directions") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != candidate_count:
        raise ValueError("jumlah editing directions tidak sesuai kandidat")
    result = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("direction harus berupa object")
        index = item.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < candidate_count or index in seen:
            raise ValueError("index direction tidak valid atau duplikat")
        placement = item.get("text_placement")
        if placement not in PLACEMENTS:
            raise ValueError("posisi teks tidak didukung")
        seen.add(index)
        result.append({
            "index": index,
            "on_screen_text": _clean_text(item.get("on_screen_text"), "on_screen_text"),
            "text_placement": placement,
            "visual_direction": _clean_text(item.get("visual_direction"), "visual_direction"),
            "subtitle_style": _clean_text(item.get("subtitle_style"), "subtitle_style"),
        })
    return sorted(result, key=lambda item: item["index"])


def direct_candidates(
    candidates: list[dict[str, Any]], router: Any,
    campaign_strategy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return enriched candidate copies; never authorizes execution or uploads."""
    if not candidates:
        return {"status": "skipped", "candidates": []}
    compact = []
    for index, candidate in enumerate(candidates[:5]):
        compact.append({
            "index": index,
            "category": candidate.get("category"),
            "start_seconds": candidate.get("start_seconds"),
            "end_seconds": candidate.get("end_seconds"),
            "transcript_evidence": str(candidate.get("evidence", ""))[:220],
            "visual_context": candidate.get("visual_context", [])[:3],
        })
    prompt = (
        "Bertindak sebagai sutradara video vertikal 9:16. Buat arahan editing ringkas "
        "berdasarkan bukti transkrip dan frame visual yang disediakan. Jangan mengarang "
        "objek atau kejadian. Teks layar harus singkat, natural dalam Bahasa Indonesia, "
        "tidak menutupi subjek, dan maksimal 90 karakter. Posisi hanya top, upper_third, "
        "center, lower_third, bottom, dynamic_safe_area. Jangan menulis instruksi shell "
        "atau FFmpeg. Kembalikan JSON saja: {directions:[{index,on_screen_text,"
        "text_placement,visual_direction,subtitle_style}]}. Harus tepat satu item per "
        "kandidat dan index sesuai input. Data kandidat:\n"
        + "Campaign strategy (gunakan hanya jika tersedia; jangan menambah klaim):\\n"
        + json.dumps(campaign_strategy or {}, ensure_ascii=False)
        + "\\nCandidate evidence:\\n"
        + json.dumps(compact, ensure_ascii=False)
    )
    try:
        response = router.route_call([{"role": "user", "content": prompt}])
        if not response.ok or not isinstance(response.content, str):
            raise ValueError("provider tidak memberi jawaban")
        directions = parse_directions(response.content, len(compact))
        enriched = [dict(candidate) for candidate in candidates]
        for direction in directions:
            index = direction.pop("index")
            enriched[index].update(direction)
        return {
            "status": "success",
            "directions": directions,
            "candidates": enriched,
            "execution_authorized": False,
            "drive_write_authorized": False,
        }
    except Exception:
        return {
            "status": "unavailable",
            "directions": [],
            "candidates": [dict(candidate) for candidate in candidates],
            "execution_authorized": False,
            "drive_write_authorized": False,
        }
