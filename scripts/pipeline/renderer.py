"""Cloud renderer — ffmpeg clip cutting from Story Analyzer v3.2 candidates."""
from __future__ import annotations

import subprocess
import math
from pathlib import Path
from typing import Any

DEFAULT_MAX_CLIPS = 5
DEFAULT_MIN_GAP_SECONDS = 45.0
# Preserve the complete source frame. A center crop can silently cut off a
# motorcycle, person, or product near the edge; true subject tracking requires
# a vision model and is deliberately not claimed by this lightweight renderer.
DEFAULT_VIDEO_FILTER = (
    "scale=720:1280:force_original_aspect_ratio=decrease,"
    "pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=black"
)
FFMPEG_TIMEOUT_S = 300


def select_clips(
    candidates: list[dict[str, Any]],
    max_clips: int = DEFAULT_MAX_CLIPS,
    min_gap_seconds: float = DEFAULT_MIN_GAP_SECONDS,
) -> list[dict[str, Any]]:
    """Pick top candidates by rule_score, dedupe by start gap, return chronological."""
    if isinstance(max_clips, bool) or not isinstance(max_clips, int) or max_clips < 1:
        raise ValueError("max_clips must be a positive integer")
    if isinstance(min_gap_seconds, bool):
        raise ValueError("min_gap_seconds must be a finite non-negative number")
    try:
        min_gap = float(min_gap_seconds)
    except (TypeError, ValueError):
        raise ValueError("min_gap_seconds must be a finite non-negative number") from None
    if not math.isfinite(min_gap) or min_gap < 0:
        raise ValueError("min_gap_seconds must be a finite non-negative number")

    ranked: list[tuple[float, float, dict[str, Any]]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        try:
            start = float(candidate["start_seconds"])
            end = float(candidate["end_seconds"])
            score = float(candidate.get("rule_score", 0))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) for value in (start, end, score)):
            continue
        if end <= start:
            continue
        ranked.append((-score, start, candidate))

    ranked.sort(key=lambda item: (item[0], item[1]))
    selected: list[dict[str, Any]] = []
    used_starts: list[float] = []
    for _negative_score, start, candidate in ranked:
        if any(abs(start - previous) < min_gap for previous in used_starts):
            continue
        selected.append(candidate)
        used_starts.append(start)
        if len(selected) >= max_clips:
            break
    selected.sort(key=lambda item: float(item["start_seconds"]))
    return selected


def build_ffmpeg_command(
    video_path: Path,
    start: float,
    end: float,
    output_path: Path,
    video_filter: str = DEFAULT_VIDEO_FILTER,
) -> list[str]:
    """Construct ffmpeg command for one clip."""
    duration = max(0.1, end - start)
    return [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-i", str(video_path),
        "-t", f"{duration:.3f}",
        "-vf", video_filter,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "24",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(output_path),
    ]


def render_clip(
    video_path: Path,
    start: float,
    end: float,
    output_path: Path,
    video_filter: str = DEFAULT_VIDEO_FILTER,
) -> tuple[bool, str]:
    """Execute ffmpeg for one clip. Returns (success, error_message)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_command(video_path, start, end, output_path, video_filter)
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return False, f"ffmpeg timeout ({FFMPEG_TIMEOUT_S}s)"
    except FileNotFoundError:
        return False, "ffmpeg not found in PATH"
    if result.returncode != 0:
        return False, (result.stderr or "unknown ffmpeg error")[:500]
    return True, ""


def render_all(
    video_path: Path,
    candidates: list[dict[str, Any]],
    output_dir: Path,
    max_clips: int = DEFAULT_MAX_CLIPS,
    min_gap_seconds: float = DEFAULT_MIN_GAP_SECONDS,
    video_filter: str = DEFAULT_VIDEO_FILTER,
) -> list[dict[str, Any]]:
    """Render all selected clips. Returns list of result dicts (JSON-friendly)."""
    selected = select_clips(candidates, max_clips, min_gap_seconds)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for idx, c in enumerate(selected, 1):
        cat = str(c.get("category", "MISC"))
        start = float(c["start_seconds"])
        end = float(c["end_seconds"])
        filename = f"{cat}_{idx:02d}_{int(start)}s.mp4"
        out_path = output_dir / filename
        ok, err = render_clip(video_path, start, end, out_path, video_filter)
        results.append({
            "index": idx,
            "category": cat,
            "start_seconds": start,
            "end_seconds": end,
            "duration_seconds": round(end - start, 3),
            "filename": filename,
            "output_path": str(out_path),
            "rule_score": c.get("rule_score", 0),
            "evidence": c.get("evidence", ""),
            "ok": ok,
            "error": err,
        })
    return results
