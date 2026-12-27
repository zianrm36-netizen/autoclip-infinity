"""Cloud renderer — FFmpeg clip cutting from validated AI editorial candidates."""
from __future__ import annotations

import subprocess
import math
import os
import re
import tempfile
import json
import textwrap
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
MAX_TIMED_OVERLAY_SECONDS = 2.5
SUBTITLE_STYLES = {
    "default": "FontName=DejaVu Sans,FontSize=18,Outline=2,Shadow=1,Alignment=2,MarginV=100",
    "bold": "FontName=DejaVu Sans,FontSize=20,Bold=1,Outline=3,Shadow=1,Alignment=2,MarginV=100",
    "clean": "FontName=DejaVu Sans,FontSize=18,Outline=1,Shadow=0,Alignment=2,MarginV=90",
    "compact": "FontName=DejaVu Sans,FontSize=16,Outline=2,Shadow=1,Alignment=2,MarginV=80",
}


def format_srt_timestamp(seconds: float) -> str:
    """Format a non-negative clip-relative timestamp for SubRip."""
    milliseconds = round(seconds * 1000)
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{millis:03}"


def write_clip_srt(
    segments: list[dict[str, Any]], start: float, end: float, path: Path,
) -> bool:
    """Write only overlapping subtitle cues, clipped and shifted to clip time."""
    cues = []
    for segment in segments:
        try:
            cue_start = float(segment["start"])
            cue_end = float(segment["end"])
            text = str(segment["text"]).replace("\r", " ").replace("\n", " ").strip()
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(cue_start) or not math.isfinite(cue_end) or cue_end <= cue_start or not text:
            continue
        overlap_start = max(start, cue_start)
        overlap_end = min(end, cue_end)
        if overlap_end <= overlap_start:
            continue
        cues.append((overlap_start - start, overlap_end - start, text))

    if not cues:
        return False
    blocks = []
    for index, (cue_start, cue_end, text) in enumerate(sorted(cues), 1):
        blocks.append(
            f"{index}\n{format_srt_timestamp(cue_start)} --> "
            f"{format_srt_timestamp(cue_end)}\n{text}"
        )
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return True


def _escape_filter_path(path: Path) -> str:
    """Escape a path for FFmpeg's subtitles filter option parser."""
    value = str(path.resolve())
    return (value.replace("\\", "\\\\")
                 .replace(":", "\\:")
                 .replace("'", "\\'")
                 .replace(",", "\\,")
                 .replace("[", "\\[")
                 .replace("]", "\\]"))


def _wrap_overlay_text(text: str, max_chars: int = 24) -> str:
    """Wrap short AI overlay headlines so drawtext never clips beyond the portrait frame."""
    if not isinstance(text, str) or not text.strip():
        return ""
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 8:
        raise ValueError("overlay wrap width must be an integer >= 8")
    normalized = " ".join(text.split())[:90]
    return "\n".join(textwrap.wrap(
        normalized,
        width=max_chars,
        break_long_words=True,
        break_on_hyphens=False,
    ))


def build_video_filter(
    video_filter: str,
    subtitle_path: Path | None = None,
    overlay_text_path: Path | None = None,
    text_placement: str = "lower_third",
    overlay_events: list[dict[str, Any]] | None = None,
    subtitle_style: str = "default",
) -> str:
    """Compose subtitles and bounded static/timed overlays from validated files."""
    filters = [video_filter]
    if subtitle_style not in SUBTITLE_STYLES:
        raise ValueError("unsupported subtitle style")
    if subtitle_path is not None:
        escaped = _escape_filter_path(subtitle_path)
        filters.append(
            f"subtitles=filename='{escaped}':force_style='{SUBTITLE_STYLES[subtitle_style]}'"
        )
    y_positions = {
        "top": "80", "upper_third": "h*0.22", "center": "(h-text_h)/2",
        "lower_third": "h*0.62", "bottom": "h-text_h-150",
        "dynamic_safe_area": "h*0.18",
    }
    if overlay_text_path is not None:
        if text_placement not in y_positions:
            raise ValueError("unsupported text placement")
        escaped = _escape_filter_path(overlay_text_path)
        filters.append(
            f"drawtext=textfile='{escaped}':fontcolor=white:fontsize=44:"
            f"borderw=3:bordercolor=black:box=1:boxcolor=black@0.45:"
            f"boxborderw=14:x=(w-text_w)/2:y={y_positions[text_placement]}"
        )
    events = overlay_events or []
    if len(events) > 4:
        raise ValueError("too many timed overlay events")
    for event in events:
        if not isinstance(event, dict) or event.get("text_path") is None:
            raise ValueError("invalid timed overlay event")
        if event.get("stage") not in {"hook", "attention", "reveal", "payoff", "moment", "clip"}:
            raise ValueError("unsupported timed overlay stage")
        placement = event.get("text_placement")
        start, end = event.get("start_seconds"), event.get("end_seconds")
        if placement not in y_positions:
            raise ValueError("unsupported timed overlay placement")
        if (isinstance(start, bool) or not isinstance(start, (int, float))
                or isinstance(end, bool) or not isinstance(end, (int, float))
                or not math.isfinite(float(start)) or not math.isfinite(float(end))
                or start < 0 or end <= start
                or end - start > MAX_TIMED_OVERLAY_SECONDS + 1e-6):
            raise ValueError("invalid timed overlay interval")
        escaped = _escape_filter_path(Path(event["text_path"]))
        filters.append(
            f"drawtext=textfile='{escaped}':fontcolor=white:fontsize=44:"
            f"borderw=3:bordercolor=black:box=1:boxcolor=black@0.45:"
            f"boxborderw=14:x=(w-text_w)/2:y={y_positions[placement]}:"
            f"enable='between(t,{float(start):.3f},{float(end):.3f})'"
        )
    return ",".join(filters)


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
    subtitle_path: Path | None = None,
    overlay_text_path: Path | None = None,
    text_placement: str = "lower_third",
    overlay_events: list[dict[str, Any]] | None = None,
    subtitle_style: str = "default",
) -> list[str]:
    """Construct ffmpeg command for one clip."""
    duration = max(0.1, end - start)
    return [
        "ffmpeg", "-hide_banner", "-n",
        "-ss", f"{start:.3f}",
        "-i", str(video_path),
        "-t", f"{duration:.3f}",
        "-vf", build_video_filter(
            video_filter, subtitle_path, overlay_text_path, text_placement,
            overlay_events, subtitle_style,
        ),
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
    subtitle_path: Path | None = None,
    overlay_text_path: Path | None = None,
    text_placement: str = "lower_third",
    overlay_events: list[dict[str, Any]] | None = None,
    subtitle_style: str = "default",
) -> tuple[bool, str]:
    """Render to a temporary sibling and atomically publish without overwriting."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        return False, "refusing to overwrite existing output file"
    with tempfile.NamedTemporaryFile(
        suffix=".partial.mp4", prefix=f".{output_path.stem}.",
        dir=output_path.parent, delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    temporary_path.unlink()
    cmd = build_ffmpeg_command(
        video_path, start, end, temporary_path, video_filter, subtitle_path,
        overlay_text_path, text_placement, overlay_events, subtitle_style
    )
    try:
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT_S
            )
        except subprocess.TimeoutExpired:
            return False, f"ffmpeg timeout ({FFMPEG_TIMEOUT_S}s)"
        except FileNotFoundError:
            return False, "ffmpeg not found in PATH"
        if result.returncode != 0:
            return False, (result.stderr or "unknown ffmpeg error")[-1000:]
        if not temporary_path.is_file():
            return False, "ffmpeg exited successfully but output file is missing"
        try:
            if temporary_path.stat().st_size <= 0:
                return False, "ffmpeg produced an empty output file"
        except OSError as exc:
            return False, f"cannot inspect rendered output: {type(exc).__name__}: {exc}"

        # Do not publish a merely non-empty file: ask ffprobe to parse the
        # container and confirm that it contains a decodable video stream.
        try:
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_type", "-of", "json", str(temporary_path),
                ],
                capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            return False, "ffprobe validation timeout (30s)"
        except FileNotFoundError:
            return False, "ffprobe not found in PATH"
        if probe.returncode != 0:
            return False, (probe.stderr or "ffprobe could not read rendered output")[-1000:]
        try:
            streams = json.loads(probe.stdout).get("streams", [])
            has_video = any(
                isinstance(stream, dict) and stream.get("codec_type") == "video"
                for stream in streams
            )
        except (json.JSONDecodeError, AttributeError, TypeError):
            has_video = False
        if not has_video:
            return False, "ffprobe validation failed: rendered output has no video stream"

        try:
            # A hard link publishes atomically and fails if another run won the race.
            os.link(temporary_path, output_path)
        except FileExistsError:
            return False, "refusing to overwrite existing output file"
        except OSError as exc:
            return False, f"cannot publish rendered output: {type(exc).__name__}: {exc}"
        return True, ""
    finally:
        temporary_path.unlink(missing_ok=True)


def _safe_category(value: Any) -> str:
    """Convert untrusted candidate labels into a bounded filename component."""
    raw = str(value or "MISC")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_-")
    return (safe[:40] or "MISC")


def _candidate_has_embedded_captions(candidate: dict[str, Any]) -> bool:
    """Detect long source-burned captions from temporally local visual evidence."""
    scenes = candidate.get("visual_context")
    if not isinstance(scenes, list):
        return False
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        regions = scene.get("text_regions")
        if not isinstance(regions, list):
            continue
        for region in regions:
            if not isinstance(region, str):
                continue
            normalized = " ".join(region.split())
            if len(normalized) >= 24 and len(normalized.split()) >= 4:
                return True
    return False


def render_all(
    video_path: Path,
    candidates: list[dict[str, Any]],
    output_dir: Path,
    max_clips: int = DEFAULT_MAX_CLIPS,
    min_gap_seconds: float = DEFAULT_MIN_GAP_SECONDS,
    video_filter: str = DEFAULT_VIDEO_FILTER,
    subtitle_segments: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Render all selected clips. Returns list of result dicts (JSON-friendly)."""
    selected = select_clips(candidates, max_clips, min_gap_seconds)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for idx, c in enumerate(selected, 1):
        cat = _safe_category(c.get("category", "MISC"))
        start = float(c["start_seconds"])
        end = float(c["end_seconds"])
        filename = f"{cat}_{idx:02d}_{int(start)}s.mp4"
        out_path = output_dir / filename
        subtitle_path = None
        overlay_text_path = None
        overlay_text_paths: list[Path] = []
        placement = c.get("text_placement", "lower_third")
        overlay_text = c.get("on_screen_text")
        subtitle_style = c.get("subtitle_style", "default")
        if subtitle_style not in SUBTITLE_STYLES:
            subtitle_style = "default"
        timed_events: list[dict[str, Any]] = []
        has_visual_context = isinstance(c.get("visual_context"), list) and bool(c.get("visual_context"))
        embedded_captions = _candidate_has_embedded_captions(c)
        suppress_overlays = not has_visual_context or embedded_captions
        try:
            if subtitle_segments and not embedded_captions:
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".srt", prefix=f".{idx:02d}_",
                    dir=output_dir, encoding="utf-8", delete=False,
                ) as temp_srt:
                    subtitle_path = Path(temp_srt.name)
                if not write_clip_srt(subtitle_segments, start, end, subtitle_path):
                    subtitle_path.unlink(missing_ok=True)
                    subtitle_path = None
            events = [] if suppress_overlays else c.get("overlay_events", [])
            if isinstance(events, list) and events:
                for event_index, event in enumerate(events):
                    if not isinstance(event, dict):
                        continue
                    text = event.get("on_screen_text")
                    event_placement = event.get("text_placement")
                    event_start, event_end = event.get("start_seconds"), event.get("end_seconds")
                    event_stage = str(event.get("stage", "")).casefold()
                    if (not isinstance(text, str) or not text.strip()
                            or event_stage not in {"hook", "attention", "reveal", "payoff", "moment", "clip"}
                            or event_placement not in {
                                "top", "upper_third", "center", "lower_third", "bottom", "dynamic_safe_area"
                            }
                            or isinstance(event_start, bool) or not isinstance(event_start, (int, float))
                            or isinstance(event_end, bool) or not isinstance(event_end, (int, float))
                            or not math.isfinite(float(event_start)) or not math.isfinite(float(event_end))):
                        continue
                    relative_start = max(0.0, float(event_start) - start)
                    relative_end = min(end - start, float(event_end) - start)
                    if relative_end <= relative_start:
                        continue
                    safe_text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
                    safe_text = _wrap_overlay_text(safe_text)
                    if not safe_text:
                        continue
                    with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".txt", prefix=f".{idx:02d}_stage_{event_index}_",
                        dir=output_dir, encoding="utf-8", delete=False,
                    ) as temp_text:
                        temp_text.write(safe_text)
                        text_path = Path(temp_text.name)
                    overlay_text_paths.append(text_path)
                    timed_events.append({
                        "stage": event_stage,
                        "text_path": str(text_path),
                        "text_placement": event_placement,
                        "start_seconds": round(relative_start, 3),
                        "end_seconds": round(relative_end, 3),
                    })
            elif not suppress_overlays and isinstance(overlay_text, str) and overlay_text.strip():
                safe_text = re.sub(r"[\x00-\x1f\x7f]", " ", overlay_text)
                safe_text = " ".join(safe_text.split())[:90]
                if safe_text and placement in {
                    "top", "upper_third", "center", "lower_third", "bottom", "dynamic_safe_area"
                }:
                    with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".txt", prefix=f".{idx:02d}_overlay_",
                        dir=output_dir, encoding="utf-8", delete=False,
                    ) as temp_text:
                        temp_text.write(safe_text)
                        overlay_text_path = Path(temp_text.name)
            ok, err = render_clip(
                video_path, start, end, out_path, video_filter, subtitle_path,
                overlay_text_path, placement, timed_events, subtitle_style,
            )
        finally:
            if subtitle_path is not None:
                subtitle_path.unlink(missing_ok=True)
            if overlay_text_path is not None:
                overlay_text_path.unlink(missing_ok=True)
            for text_path in overlay_text_paths:
                text_path.unlink(missing_ok=True)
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
            "overlays_suppressed": suppress_overlays,
            "subtitles_suppressed": embedded_captions,
            "overlay_suppression_reason": (
                "source_caption_text_detected" if embedded_captions
                else "visual_context_unavailable" if not has_visual_context
                else None
            ),
            "ok": ok,
            "error": err,
        })
    return results
