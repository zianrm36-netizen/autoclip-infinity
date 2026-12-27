"""Bounded, optional shot-boundary detection using PySceneDetect.

Shot boundaries are editorial context only. They never authorize rendering,
change transcript evidence, or alter candidate timestamps.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
import math

MAX_SCENES = 80
MIN_SCENE_SECONDS = 0.25


def _seconds(frame_timecode: Any) -> float:
    value = float(frame_timecode.get_seconds())
    if not math.isfinite(value) or value < 0:
        raise ValueError("scene timestamp must be finite and non-negative")
    return round(value, 3)


def detect_shot_boundaries(
    video_path: str | Path,
    detector: Any | None = None,
    detect_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Return bounded scene intervals; fail open to AI pipeline if unavailable."""
    try:
        if detect_fn is None:
            from scenedetect import ContentDetector, detect

            detect_fn = detect
            detector = detector or ContentDetector(threshold=27.0, min_scene_len=15)
        scenes = detect_fn(str(video_path), detector)
        boundaries = []
        for scene in scenes[:MAX_SCENES]:
            start = _seconds(scene[0])
            end = _seconds(scene[1])
            if end <= start:
                raise ValueError("scene end must be after scene start")
            if end - start < MIN_SCENE_SECONDS:
                continue
            boundaries.append({
                "scene_index": len(boundaries),
                "start_seconds": start,
                "end_seconds": end,
                "duration_seconds": round(end - start, 3),
            })
        return {
            "status": "success",
            "provider": "pyscenedetect",
            "detector": "content",
            "scene_count": len(boundaries),
            "scenes": boundaries,
            "truncated": len(scenes) > MAX_SCENES,
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "provider": "pyscenedetect",
            "reason": f"{type(exc).__name__}:{str(exc)[:160]}",
            "scene_count": 0,
            "scenes": [],
            "truncated": False,
        }
