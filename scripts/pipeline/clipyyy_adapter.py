"""AUTOCLIP adapter for Clipyyy-style staged clip selections.

This deliberately keeps HARP verification upstream in AUTOCLIP. It accepts only
already-verified editorial candidates and reuses AUTOCLIP's hardened renderer/QC.
It does not import Clipyyy's web app, database, OpenRouter client, or B-roll APIs.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from renderer import render_all  # noqa: E402
from scripts.harp_v3.srt_parser import parse_srt  # noqa: E402

HARP_STAGES = ("hook", "attention", "reveal", "payoff")


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def validate_harp_candidate(candidate: dict[str, Any], duration: float) -> dict[str, Any]:
    """Reject candidates lacking complete, timestamped, transcript-grounded HARP evidence."""
    start, end = candidate.get("start_seconds"), candidate.get("end_seconds")
    if not _finite_number(start) or not _finite_number(end) or end <= start:
        raise ValueError("candidate has invalid clip timestamps")
    if start < 0 or end > duration + 0.05:
        raise ValueError("candidate timestamps exceed source duration")
    if not 25 <= end - start <= 60:
        raise ValueError("HARP clip duration must be between 25 and 60 seconds")
    stages = candidate.get("stages")
    if not isinstance(stages, dict):
        raise ValueError("candidate is missing HARP stages")
    for name in HARP_STAGES:
        stage = stages.get(name)
        if not isinstance(stage, dict):
            raise ValueError(f"candidate is missing HARP stage: {name}")
        left, right, score, quote = (
            stage.get("start_seconds"), stage.get("end_seconds"),
            stage.get("score"), stage.get("text"),
        )
        if not _finite_number(left) or not _finite_number(right) or right <= left:
            raise ValueError(f"invalid HARP {name} timestamps")
        if left < start - 0.05 or right > end + 0.05:
            raise ValueError(f"HARP {name} evidence falls outside clip")
        if not _finite_number(score) or not 6 <= score <= 10:
            raise ValueError(f"HARP {name} score must be between 6 and 10")
        if not isinstance(quote, str) or not quote.strip():
            raise ValueError(f"HARP {name} evidence quote is missing")
        if stage.get("sentence_boundary") is not True:
            raise ValueError(f"HARP {name} must use a verified sentence boundary")
    hook = stages["hook"]
    if hook["end_seconds"] - hook["start_seconds"] > 3.05:
        raise ValueError("HARP hook must be no longer than 3 seconds")
    if stages["reveal"]["start_seconds"] < start + (end - start) * 0.40:
        raise ValueError("HARP reveal starts before the 40% position")
    if stages["reveal"]["start_seconds"] > start + (end - start) * 0.75:
        raise ValueError("HARP reveal starts after the 75% position")
    if stages["payoff"]["end_seconds"] > end + 0.05:
        raise ValueError("HARP payoff exceeds clip end")
    if end - stages["payoff"]["end_seconds"] < 0.45:
        raise ValueError("HARP payoff needs a short closing breath")
    return candidate


def map_harp_candidates(candidates: list[dict[str, Any]], source_duration: float) -> list[dict[str, Any]]:
    """Map AUTOCLIP's verified HARP schema to the Clipyyy-compatible renderer contract."""
    mapped = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        normalized = dict(candidate)
        # AUTOCLIP stores validated stage evidence in Indonesian keys under segmen.
        if not isinstance(normalized.get("stages"), dict) and isinstance(normalized.get("segmen"), dict):
            normalized["stages"] = {}
            for name in HARP_STAGES:
                value = normalized["segmen"].get(name)
                if isinstance(value, dict):
                    normalized["stages"][name] = {
                        "start_seconds": value.get("start"),
                        "end_seconds": value.get("end"),
                        "text": value.get("teks"),
                        "score": value.get("skor"),
                        "sentence_boundary": value.get("sentence_boundary"),
                    }
        validate_harp_candidate(normalized, source_duration)
        normalized["rule_score"] = float(normalized.get("editorial_score", normalized.get("average_score", 0)))
        normalized["category"] = normalized.get("category", "HARP")
        normalized["subtitle_style"] = normalized.get("subtitle_style", "bold")
        mapped.append(normalized)
    return mapped


def run_adapter(
    video_path: Path,
    transcript_srt: Path,
    selection_json: Path,
    output_dir: Path,
    clip_count: int = 3,
) -> dict[str, Any]:
    """Render verified selection JSON and write a machine-readable manifest."""
    if not video_path.is_file() or video_path.stat().st_size <= 0:
        raise ValueError("source video is missing or empty")
    if not 1 <= clip_count <= 10:
        raise ValueError("clip_count must be between 1 and 10")
    probe = __import__("subprocess").run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True, text=True, timeout=30,
    )
    if probe.returncode != 0:
        raise RuntimeError("ffprobe could not inspect source video")
    duration = float(probe.stdout.strip())
    payload = json.loads(selection_json.read_text(encoding="utf-8"))
    candidates = payload.get("clips", payload.get("candidates", []))
    if not isinstance(candidates, list):
        raise ValueError("selection JSON must contain a clips or candidates array")
    valid = map_harp_candidates(candidates, duration)
    segments = parse_srt(transcript_srt)
    results = render_all(
        video_path=video_path,
        candidates=valid,
        output_dir=output_dir,
        max_clips=clip_count,
        min_gap_seconds=20,
        subtitle_segments=segments,
    )
    manifest = {
        "engine": "autoclip-clipyyy-adapter",
        "status": "completed" if results and all(item["ok"] for item in results) else "incomplete",
        "source": video_path.name,
        "requested_clip_count": clip_count,
        "rendered_clip_count": sum(1 for item in results if item["ok"]),
        "clips": results,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "clipyyy_adapter_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Render AUTOCLIP HARP selections through the Clipyyy adapter")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--transcript-srt", type=Path, required=True)
    parser.add_argument("--selection-json", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--clip-count", type=int, default=3)
    args = parser.parse_args()
    manifest = run_adapter(args.video, args.transcript_srt, args.selection_json, args.output_dir, args.clip_count)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0 if manifest["status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
