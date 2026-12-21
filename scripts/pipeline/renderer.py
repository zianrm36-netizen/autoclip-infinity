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
    """Pick valid top candidates, dedupe by start gap, return chronological."""
    import math

    if max_clips < 1:
        return []

    valid = []
    for c in candidates:
        try:
            start = float(c["start_seconds"])
            end = float(c["end_seconds"])
            score = float(c.get("rule_score", 0))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue

        if not all(math.isfinite(v) for v in (start, end, score)):
            continue
        if start < 0 or end <= start:
            continue

        valid.append((c, start, end, score))

    valid.sort(key=lambda item: (-item[3], item[1]))

    selected = []
    used_starts = []
    for c, start, end, score in valid:
        if any(abs(start - used) < min_gap_seconds for used in used_starts):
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



def get_video_duration(video_path: Path) -> float:
    """Read source video duration using ffprobe."""
    import math

    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, timeout=30
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"ffprobe failed: {(result.stderr or '').strip()[:300]}"
        )
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError):
        raise RuntimeError("ffprobe returned an invalid video duration")
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("ffprobe returned a non-positive or non-finite duration")
    return duration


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
    if not selected:
        return []

    video_duration = get_video_duration(video_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for idx, c in enumerate(selected, 1):
        start = float(c["start_seconds"])
        end = float(c["end_seconds"])
        cat = str(c.get("category", "MISC"))
        filename = f"{cat}_{idx:02d}_{int(start)}s.mp4"
        out_path = output_dir / filename

        if end > video_duration:
            ok, err = False, (
                f"candidate ends at {end:.3f}s, "
                f"beyond video duration {video_duration:.3f}s"
            )
        else:
            ok, err = render_clip(
                video_path, start, end, out_path, video_filter
            )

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
