"""Cloud renderer — ffmpeg clip cutting from Story Analyzer v3.2 candidates."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

DEFAULT_MAX_CLIPS = 5
DEFAULT_MIN_GAP_SECONDS = 45.0
DEFAULT_VIDEO_FILTER = (
    "scale=720:1280:force_original_aspect_ratio=increase,"
    "crop=720:1280"
)
FFMPEG_TIMEOUT_S = 300


def select_clips(
    candidates: list[dict[str, Any]],
    max_clips: int = DEFAULT_MAX_CLIPS,
    min_gap_seconds: float = DEFAULT_MIN_GAP_SECONDS,
) -> list[dict[str, Any]]:
    """Pick top candidates by rule_score, dedupe by start gap, return chronological."""
    sorted_cands = sorted(
        candidates,
        key=lambda c: (
            -float(c.get("rule_score", 0)),
            float(c.get("start_seconds", 0)),
        ),
    )
    selected: list[dict[str, Any]] = []
    used_starts: list[float] = []
    for c in sorted_cands:
        try:
            start = float(c["start_seconds"])
            end = float(c["end_seconds"])
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start:
            continue
        if any(abs(start - s) < min_gap_seconds for s in used_starts):
            continue
        selected.append(c)
        used_starts.append(start)
        if len(selected) >= max_clips:
            break
    selected.sort(key=lambda c: float(c["start_seconds"]))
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
