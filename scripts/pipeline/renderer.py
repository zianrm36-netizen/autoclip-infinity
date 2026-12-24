"""Cloud renderer — FFmpeg clip cutting with synchronized burned-in subtitles."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_MAX_CLIPS = 5
DEFAULT_MIN_GAP_SECONDS = 45.0
DEFAULT_VIDEO_FILTER = (
    "scale=720:1280:force_original_aspect_ratio=increase,"
    "crop=720:1280"
)
DEFAULT_SUBTITLE_STYLE = (
    "FontName=Arial,FontSize=18,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,"
    "Alignment=2,MarginV=90"
)
FFMPEG_TIMEOUT_S = 300
_TIMESTAMP_RE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*"
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def _to_seconds(hours: str, minutes: str, seconds: str, millis: str) -> float:
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def _to_timestamp(value: float) -> str:
    total_ms = max(0, round(value * 1000))
    hours, total_ms = divmod(total_ms, 3_600_000)
    minutes, total_ms = divmod(total_ms, 60_000)
    seconds, millis = divmod(total_ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def write_clip_srt(source_srt: Path, clip_start: float, clip_end: float, output_srt: Path) -> int:
    """Write clip-relative SRT cues, clipping cues to the selected time window."""
    if clip_end <= clip_start:
        raise ValueError("clip_end must be greater than clip_start")
    raw = source_srt.read_text(encoding="utf-8-sig")
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip()) if raw.strip() else []
    rendered: list[str] = []
    for block in blocks:
        lines = block.splitlines()
        time_index = next((i for i, line in enumerate(lines) if _TIMESTAMP_RE.match(line.strip())), None)
        if time_index is None:
            continue
        match = _TIMESTAMP_RE.match(lines[time_index].strip())
        assert match is not None
        values = match.groups()
        cue_start = _to_seconds(*values[:4])
        cue_end = _to_seconds(*values[4:])
        start = max(cue_start, clip_start)
        end = min(cue_end, clip_end)
        if end <= start:
            continue
        text_lines = lines[time_index + 1:]
        if not text_lines or not any(line.strip() for line in text_lines):
            continue
        rendered.append(
            f"{len(rendered) + 1}\n"
            f"{_to_timestamp(start - clip_start)} --> {_to_timestamp(end - clip_start)}\n"
            + "\n".join(text_lines).strip()
        )
    output_srt.parent.mkdir(parents=True, exist_ok=True)
    output_srt.write_text("\n\n".join(rendered) + ("\n" if rendered else ""), encoding="utf-8")
    return len(rendered)


def _escape_filter_path(path: Path) -> str:
    """Escape a path for FFmpeg's subtitles filter option."""
    value = str(path.resolve()).replace("\\", "/")
    value = value.replace(":", r"\\:").replace("'", r"\\'")
    return value


def build_ffmpeg_command(
    video_path: Path,
    start: float,
    end: float,
    output_path: Path,
    video_filter: str = DEFAULT_VIDEO_FILTER,
    subtitles_path: Path | None = None,
    subtitle_style: str = DEFAULT_SUBTITLE_STYLE,
) -> list[str]:
    """Construct ffmpeg command for one clip."""
    duration = max(0.1, end - start)
    filters = video_filter
    if subtitles_path is not None:
        subtitle_filter = (
            f"subtitles='{_escape_filter_path(subtitles_path)}':"
            f"force_style='{subtitle_style}'"
        )
        filters = f"{filters},{subtitle_filter}" if filters else subtitle_filter
    return [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-i", str(video_path),
        "-t", f"{duration:.3f}",
        "-vf", filters,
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
    subtitles_path: Path | None = None,
    subtitle_style: str = DEFAULT_SUBTITLE_STYLE,
) -> tuple[bool, str]:
    """Execute ffmpeg for one clip. Returns (success, error_message)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_command(
        video_path, start, end, output_path, video_filter,
        subtitles_path=subtitles_path, subtitle_style=subtitle_style,
    )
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
    transcript_srt_path: Path | None = None,
    subtitle_style: str = DEFAULT_SUBTITLE_STYLE,
) -> list[dict[str, Any]]:
    """Render selected clips and burn clip-relative subtitles when an SRT is supplied."""
    selected = select_clips(candidates, max_clips, min_gap_seconds)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="autoclip-subs-") as temp_dir:
        subtitle_dir = Path(temp_dir)
        for idx, c in enumerate(selected, 1):
            cat = str(c.get("category", "MISC"))
            start = float(c["start_seconds"])
            end = float(c["end_seconds"])
            filename = f"{cat}_{idx:02d}_{int(start)}s.mp4"
            out_path = output_dir / filename
            clip_srt: Path | None = None
            subtitle_count = 0
            subtitle_error = ""
            if transcript_srt_path is not None:
                clip_srt = subtitle_dir / f"clip_{idx:02d}.srt"
                try:
                    subtitle_count = write_clip_srt(
                        Path(transcript_srt_path), start, end, clip_srt
                    )
                    if subtitle_count == 0:
                        subtitle_error = "no subtitle cues overlap this clip"
                        clip_srt = None
                except (OSError, UnicodeError, ValueError) as exc:
                    subtitle_error = f"subtitle preparation failed: {type(exc).__name__}: {exc}"
                    clip_srt = None
            ok, err = render_clip(
                video_path, start, end, out_path, video_filter,
                subtitles_path=clip_srt, subtitle_style=subtitle_style,
            )
            if subtitle_error:
                ok = False
                err = subtitle_error if not err else f"{subtitle_error}; {err}"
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
                "subtitles_burned": bool(clip_srt and subtitle_count > 0 and ok),
                "subtitle_cue_count": subtitle_count,
                "ok": ok,
                "error": err,
            })
    return results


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
