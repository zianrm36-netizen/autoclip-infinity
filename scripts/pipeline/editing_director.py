"""Adaptive AI editorial editing directions. Timing comes from validated source evidence."""
from __future__ import annotations

import json
import math
import re
from typing import Any

PLACEMENTS = {"top", "upper_third", "center", "lower_third", "bottom", "dynamic_safe_area"}
SUBTITLE_STYLES = {"default", "bold", "clean", "compact"}
STAGE_ORDER = ("hook", "attention", "reveal", "payoff")
MAX_OVERLAY_CHARS = 90
MAX_STAGE_OVERLAY_SECONDS = 2.5
MAX_SCHEMA_REPAIR_ATTEMPTS = 2
MAX_RESPONSE_CHARS = 18_000


def _safe_error_message(exc: Exception) -> str:
    """Keep actionable exception context while redacting common credential fields."""
    message = re.sub(
        r"(?i)(api[_ -]?key|authorization|bearer|token)(\s*[:=]\s*|\s+)[^\s,;]+",
        r"\1=[REDACTED]",
        str(exc),
    )
    return message[:240]


def _clean_text(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} harus berupa teks")
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    value = " ".join(value.split()).strip()
    if not value or len(value) > MAX_OVERLAY_CHARS:
        raise ValueError(f"{field} kosong atau melebihi batas")
    return value


def _load_json_object(content: str, label: str) -> dict[str, Any]:
    """Accept plain/fenced JSON or a single embedded object; validate schema separately."""
    if not isinstance(content, str) or len(content) > MAX_RESPONSE_CHARS:
        raise ValueError(f"{label} response missing or oversized")
    raw = content.strip()
    fenced = re.fullmatch(r"\`\`\`(?:json)?\s*(.*?)\s*\`\`\`", raw, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(raw[start:end + 1])
            except json.JSONDecodeError as nested:
                raise ValueError(f"{label} response bukan JSON valid") from nested
        else:
            raise ValueError(f"{label} response bukan JSON valid") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} response harus berupa object")
    return data


def parse_directions(content: str, candidate_count: int) -> list[dict[str, str]]:
    """Legacy parser retained for callers that still request one direction per clip."""
    data = _load_json_object(content, "respons editing director")
    items = data.get("directions") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != candidate_count:
        raise ValueError("jumlah editing directions tidak sesuai kandidat")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("direction harus berupa object")
        index = item.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < candidate_count or index in seen:
            raise ValueError("index direction tidak valid atau duplikat")
        placement = item.get("text_placement")
        style = item.get("subtitle_style", "default")
        if placement not in PLACEMENTS or style not in SUBTITLE_STYLES:
            raise ValueError("placement atau subtitle style tidak didukung")
        seen.add(index)
        result.append({
            "index": index,
            "on_screen_text": _clean_text(item.get("on_screen_text"), "on_screen_text"),
            "text_placement": placement,
            "visual_direction": _clean_text(item.get("visual_direction"), "visual_direction"),
            "subtitle_style": style,
        })
    if len(seen) != candidate_count:
        raise ValueError("index direction tidak lengkap")
    return sorted(result, key=lambda item: item["index"])


def _stage_specs(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    """Read stage boundaries exclusively from validated AI editorial candidate data."""
    clip_start, clip_end = candidate.get("start_seconds"), candidate.get("end_seconds")
    if (isinstance(clip_start, bool) or not isinstance(clip_start, (int, float))
            or isinstance(clip_end, bool) or not isinstance(clip_end, (int, float))
            or not math.isfinite(float(clip_start)) or not math.isfinite(float(clip_end))
            or clip_end <= clip_start):
        raise ValueError("candidate timestamps tidak valid")
    segments = candidate.get("segmen")
    if candidate.get("tipe") == "moment":
        if not isinstance(segments, dict):
            raise ValueError("moment tidak memiliki segmen")
        names, values = ("moment",), {"moment": segments.get("hook")}
    elif candidate.get("tipe") in {"harp", "ai_editorial"}:
        if not isinstance(segments, dict):
            raise ValueError("AI editorial candidate tidak memiliki segmen")
        names, values = STAGE_ORDER, segments
    else:
        # Compatibility only for older unit fixtures; production quality gate emits harp/moment.
        names, values = ("clip",), {"clip": None}
    specs = []
    for name in names:
        item = values.get(name)
        if item is None and name == "clip":
            start, end, evidence = float(clip_start), float(clip_end), str(candidate.get("evidence", ""))
        elif not isinstance(item, dict):
            continue
        else:
            start, end, evidence = item.get("start"), item.get("end"), item.get("teks", "")
            if (isinstance(start, bool) or not isinstance(start, (int, float))
                    or isinstance(end, bool) or not isinstance(end, (int, float))
                    or not math.isfinite(float(start)) or not math.isfinite(float(end))
                    or end <= start or not isinstance(evidence, str) or not evidence.strip()):
                continue
            start, end = max(float(clip_start), float(start)), min(float(clip_end), float(end))
        if end > start:
            specs.append({
                "stage": name, "start_seconds": round(start, 3),
                "end_seconds": round(end, 3), "evidence": str(evidence)[:220],
            })
    if not specs:
        raise ValueError("candidate tidak memiliki segmen bertiming yang valid")
    return specs


def parse_adaptive_directions(content: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Require one bounded creative direction for every available editorial stage."""
    data = _load_json_object(content, "respons editing director")
    items = data.get("directions")
    if not isinstance(items, list) or len(items) != len(candidates):
        raise ValueError("jumlah adaptive directions tidak sesuai kandidat")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("adaptive direction harus berupa object")
        index = item.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(candidates) or index in seen:
            raise ValueError("index adaptive direction tidak valid atau duplikat")
        style = item.get("subtitle_style")
        if style not in SUBTITLE_STYLES:
            raise ValueError("subtitle style tidak didukung")
        expected = [spec["stage"] for spec in _stage_specs(candidates[index])]
        stages = item.get("stages")
        if not isinstance(stages, list) or len(stages) != len(expected):
            raise ValueError("jumlah arahan tahap tidak sesuai AI Editorial")
        normalized, stage_seen = [], set()
        for stage in stages:
            if not isinstance(stage, dict):
                raise ValueError("arahan tahap harus berupa object")
            name, placement = stage.get("stage"), stage.get("text_placement")
            if name not in expected or name in stage_seen:
                raise ValueError("tahap arahan tidak dikenal atau duplikat")
            if placement not in PLACEMENTS:
                raise ValueError("posisi teks tidak didukung")
            normalized.append({
                "stage": name,
                "on_screen_text": _clean_text(stage.get("on_screen_text"), "on_screen_text"),
                "text_placement": placement,
                "visual_direction": _clean_text(stage.get("visual_direction"), "visual_direction"),
            })
            stage_seen.add(name)
        if stage_seen != set(expected):
            raise ValueError("arahan tahap tidak lengkap")
        result.append({
            "index": index, "subtitle_style": style,
            "stages": sorted(normalized, key=lambda value: expected.index(value["stage"])),
        })
        seen.add(index)
    if len(seen) != len(candidates):
        raise ValueError("index adaptive direction tidak lengkap")
    return sorted(result, key=lambda item: item["index"])


def direct_candidates(
    candidates: list[dict[str, Any]], router: Any,
    campaign_strategy: dict[str, Any] | None = None,
    max_candidates: int = 5,
) -> dict[str, Any]:
    """Direct the same score-ranked clip set the renderer will select."""
    if not candidates:
        return {"status": "skipped", "directions": [], "candidates": []}
    try:
        from scripts.pipeline.renderer import select_clips
        selected = select_clips(candidates, max_clips=max_candidates)
        selected_indices = [
            next(index for index, candidate in enumerate(candidates) if candidate is item)
            for item in selected
        ]
        bounded = [candidates[index] for index in selected_indices]
        specs_by_index = [_stage_specs(candidate) for candidate in bounded]
    except (TypeError, ValueError, OverflowError) as exc:
        return {
            "status": "unavailable", "directions": [],
            "reason": f"candidate_validation:{type(exc).__name__}:{_safe_error_message(exc)}",
            "candidates": [dict(candidate) for candidate in candidates],
            "execution_authorized": False, "drive_write_authorized": False,
        }
    compact = []
    for index, (candidate, specs) in enumerate(zip(bounded, specs_by_index)):
        visual = []
        for scene in (candidate.get("visual_context", []) if isinstance(candidate.get("visual_context", []), list) else [])[:3]:
            if isinstance(scene, dict):
                regions = scene.get("text_regions", [])
                visual.append({
                    "timestamp_seconds": scene.get("timestamp_seconds"),
                    "description": str(scene.get("description", ""))[:180],
                    "text_regions": regions[:6] if isinstance(regions, list) else [],
                })
        compact.append({
            "index": index, "tipe": candidate.get("tipe"),
            "harp_score": candidate.get("skor_harp"),
            "stages": specs, "visual_context": visual,
        })
    prompt = (
        "Kamu sutradara editing video vertikal 9:16. Beri arahan TERPISAH untuk "
        "setiap tahap yang tersedia. Hook harus langsung menarik; Attention menjaga "
        "penasaran; Reveal menonjolkan informasi/transformasi; Payoff menegaskan hasil. "
        "Untuk moment jangan memaksakan Reveal/Payoff. Teks layar Bahasa Indonesia, "
        "singkat, faktual, tanpa klaim yang tidak ada di bukti. Pilih posisi hanya top, "
        "upper_third, center, lower_third, bottom, dynamic_safe_area; pertimbangkan "
        "subjek dan text_regions visual. Jangan mengarang objek/aksi. Jangan membuat "
        "atau mengubah timestamp: sistem menentukan waktu dari batas kandidat AI Editorial. "
        "subtitle_style harus salah satu default, bold, clean, compact. "
        "JSON saja: {directions:[{index,subtitle_style,stages:[{stage,on_screen_text,"
        "text_placement,visual_direction}]}]}. Tepat satu arahan untuk setiap stage "
        "input, tanpa stage tambahan. Campaign strategy hanya konteks, tidak boleh "
        "mengalahkan bukti. Jika campaign_rules tersedia, patuhi must_include, must_avoid, "
        "required_cta, dan max_clip_duration_seconds. Gunakan teks wajib persis bila aman; "
        "jangan membuat klaim faktual baru. Bila aturan tidak dapat dipenuhi tanpa mengarang, "
        "jangan memalsukan bukti—compliance gate akan menolak klip tersebut.\nCampaign strategy:\n"
        + json.dumps(campaign_strategy or {}, ensure_ascii=False)
        + "\nAI-selected editorial candidates:\n"
        + json.dumps(compact, ensure_ascii=False)
    )
    repair_attempts = 0
    try:
        directions = None
        for attempt in range(1, MAX_SCHEMA_REPAIR_ATTEMPTS + 1):
            repair_attempts = attempt
            response = router.route_call([{"role": "user", "content": prompt}])
            if not response.ok or not isinstance(response.content, str):
                raise ValueError("provider tidak memberi jawaban")
            try:
                directions = parse_adaptive_directions(response.content, bounded)
                break
            except ValueError as exc:
                if attempt >= MAX_SCHEMA_REPAIR_ATTEMPTS:
                    raise
                prompt = (
                    prompt
                    + "\n\nFORMAT REPAIR REQUIRED: Previous response failed strict schema "
                    + "validation (" + _safe_error_message(exc) + "). Return one complete "
                    + "JSON object matching the requested schema exactly, without markdown "
                    + "fences or commentary."
                )
        if directions is None:
            raise ValueError("editing director schema repair attempts exhausted")
        enriched = [dict(candidate) for candidate in candidates]
        normalized = []
        for direction in directions:
            index = direction["index"]
            original_index = selected_indices[index]
            stage_specs = {spec["stage"]: spec for spec in specs_by_index[index]}
            events, stage_directions = [], []
            for stage in direction["stages"]:
                spec = stage_specs[stage["stage"]]
                start = spec["start_seconds"]
                end = round(min(spec["end_seconds"], start + MAX_STAGE_OVERLAY_SECONDS), 3)
                if end <= start:
                    continue
                events.append({
                    "stage": stage["stage"], "start_seconds": start, "end_seconds": end,
                    "on_screen_text": stage["on_screen_text"],
                    "text_placement": stage["text_placement"],
                    "visual_direction": stage["visual_direction"],
                })
                stage_directions.append(dict(stage))
            enriched[original_index]["overlay_events"] = events
            enriched[original_index]["subtitle_style"] = direction["subtitle_style"]
            if stage_directions:
                enriched[original_index]["on_screen_text"] = stage_directions[0]["on_screen_text"]
                enriched[original_index]["text_placement"] = stage_directions[0]["text_placement"]
            normalized.append({
                "index": original_index, "subtitle_style": direction["subtitle_style"],
                "stages": stage_directions, "overlay_events": events,
            })
        return {
            "status": "success", "directions": normalized, "candidates": enriched,
            "repair_attempts": repair_attempts,
            "execution_authorized": False, "drive_write_authorized": False,
        }
    except Exception as exc:
        return {
            "status": "unavailable", "directions": [],
            "repair_attempts": repair_attempts,
            "reason": f"provider_or_parse_error:{type(exc).__name__}:{_safe_error_message(exc)}",
            "candidates": [dict(candidate) for candidate in candidates],
            "execution_authorized": False, "drive_write_authorized": False,
        }
