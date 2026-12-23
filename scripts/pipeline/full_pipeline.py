"""Full pipeline orchestrator — SRT -> Story Analyzer -> AI Verify -> Render."""
from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

HARP_V3_DIR = PIPELINE_DIR.parent / "harp_v3"
if str(HARP_V3_DIR) not in sys.path:
    sys.path.insert(0, str(HARP_V3_DIR))

from srt_parser import parse_srt  # noqa: E402
from quality_gate import validate_candidates  # noqa: E402
from story_analyzer import (  # noqa: E402
    HARP_RULES,
    analyze_segments,
    build_story_sequences,
)
from ai_verifier import verify_candidates  # noqa: E402
from renderer import render_all  # noqa: E402

ANALYZER_VERSION = "3.3"
DEFAULT_JOB_ID = "PIPELINE-001"


def validate_inputs(video_path: Path, srt_path: Path) -> tuple[bool, str]:
    """Validate required inputs exist."""
    if not video_path.is_file():
        return False, f"video not found or not a regular file: {video_path}"
    try:
        if video_path.stat().st_size <= 0:
            return False, f"video file is empty: {video_path}"
    except OSError as exc:
        return False, f"cannot inspect video file: {type(exc).__name__}: {exc}"
    if not srt_path.is_file():
        return False, f"transcript SRT not found: {srt_path}"
    return True, ""


def build_story_report(
    segments: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    sequences: list[dict[str, Any]],
    source_name: str,
    rejected_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build story analyzer report (mirrors story_analyzer.main() output)."""
    rejected_candidates = rejected_candidates or []
    summary = {
        category: sum(1 for c in candidates if c["category"] == category)
        for category in HARP_RULES
    }
    return {
        "analyzer_version": ANALYZER_VERSION,
        "source": source_name,
        "segment_count": len(segments),
        "candidate_count": len(candidates),
        "quality_gate": {
            "status": "applied",
            "accepted": len(candidates),
            "rejected": len(rejected_candidates),
            "max_candidate_duration_seconds": 90,
            "max_same_category_overlap_ratio": 0.30,
        },
        "rejected_candidates": rejected_candidates,
        "sequence_count": len(sequences),
        "method": (
            "Indonesian contextual lexical heuristics, "
            "bounded timestamp grouping and story sequencing"
        ),
        "semantic_status": "heuristic_not_ai_verified",
        "category_summary": summary,
        "story_sequences": sequences,
        "candidates": candidates,
    }


def _write_report(output_dir: Path, report: dict[str, Any], started_ts: float) -> None:
    """Write pipeline_report.json + fill duration."""
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    report["duration_seconds"] = round(time.time() - started_ts, 3)
    path = output_dir / "pipeline_report.json"
    report.setdefault("files", {})["pipeline_report"] = str(path)
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def run_pipeline(
    video_path: Path | str,
    transcript_srt_path: Path | str,
    output_dir: Path | str,
    router: Any | None = None,
    job_id: str = DEFAULT_JOB_ID,
    max_clips: int = 5,
    min_confidence: int = 7,
    checkpoint_dir: Path | str | None = None,
    checkpoint_restore_dir: Path | str | None = None,
    checkpoint_identity: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run full pipeline: analyze -> verify (optional) -> render.

    Returns pipeline report dict (also written to output_dir/pipeline_report.json).
    """
    if isinstance(max_clips, bool) or not isinstance(max_clips, int) or max_clips <= 0:
        raise ValueError("max_clips must be a positive integer")
    if (
        isinstance(min_confidence, bool)
        or not isinstance(min_confidence, int)
        or not 0 <= min_confidence <= 10
    ):
        raise ValueError("min_confidence must be an integer between 0 and 10")

    started_ts = time.time()
    started_at = datetime.now(timezone.utc).isoformat()

    video_path = Path(video_path)
    transcript_srt_path = Path(transcript_srt_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "job_id": job_id,
        "started_at": started_at,
        "video": str(video_path),
        "transcript": str(transcript_srt_path),
        "analyzer_version": ANALYZER_VERSION,
        "max_clips": max_clips,
        "min_confidence": min_confidence,
        "router_provided": router is not None,
        "status": "in_progress",
        "errors": [],
        "files": {},
        "counts": {},
    }

    # 1. Validate inputs
    ok, err = validate_inputs(video_path, transcript_srt_path)
    if not ok:
        report["status"] = "failed"
        report["errors"].append(err)
        _write_report(output_dir, report, started_ts)
        return report

    # 2. Parse SRT
    try:
        segments = parse_srt(transcript_srt_path)
    except Exception as exc:
        report["status"] = "failed"
        report["errors"].append(f"srt_parse_error: {type(exc).__name__}: {exc}")
        _write_report(output_dir, report, started_ts)
        return report

    if not segments:
        report["status"] = "failed"
        report["errors"].append("no valid srt segments")
        _write_report(output_dir, report, started_ts)
        return report

    report["counts"]["segments"] = len(segments)

    # 3. Story analyze (reuse only an identity- and checksum-matched HARP cache).
    cached_harp = None
    harp_checkpoint_path = None
    if checkpoint_dir is not None and checkpoint_identity is not None:
        from scripts.pipeline.stage_checkpoint import load_harp_checkpoint
        harp_checkpoint_path = Path(checkpoint_dir) / "harp_analysis.json"
        restore_harp_path = (
            Path(checkpoint_restore_dir) / "harp_analysis.json"
            if checkpoint_restore_dir is not None
            else harp_checkpoint_path
        )
        transcript_sha256 = hashlib.sha256(
            transcript_srt_path.read_bytes()
        ).hexdigest()
        cached_harp = load_harp_checkpoint(
            restore_harp_path,
            task_id=checkpoint_identity["task_id"],
            job_id=job_id,
            source_sha256=checkpoint_identity["source_sha256"],
            transcript_sha256=transcript_sha256,
            analyzer_version=ANALYZER_VERSION,
        )

    if cached_harp is not None:
        # Re-apply the current quality policy even to a checksum-valid cache.
        # A checksum proves integrity, not that a candidate payload is safe.
        try:
            source_duration = max(segment["end"] for segment in segments)
            candidates, cache_rejections = validate_candidates(
                cached_harp["candidates"], source_duration
            )
            sequences = build_story_sequences(candidates)
            cached_rejections = cached_harp["story_report"].get(
                "rejected_candidates", []
            )
            if not isinstance(cached_rejections, list):
                cached_rejections = []
            rejected_candidates = [*cached_rejections, *cache_rejections]
            story_report = build_story_report(
                segments, candidates, sequences, transcript_srt_path.name,
                rejected_candidates=rejected_candidates,
            )
        except Exception as exc:
            report["status"] = "failed"
            report["errors"].append(
                f"cached_harp_validation_error: {type(exc).__name__}: {exc}"
            )
            _write_report(output_dir, report, started_ts)
            return report

        report["harp_checkpoint_restored"] = True
        # Checkpoints are immutable. Never hard-link a file onto itself or
        # replace an existing checkpoint; an optional cache write must not
        # turn an otherwise recoverable job into a failed job.
        if (
            harp_checkpoint_path is not None
            and checkpoint_identity is not None
            and harp_checkpoint_path != restore_harp_path
            and not harp_checkpoint_path.exists()
        ):
            from scripts.pipeline.stage_checkpoint import save_harp_checkpoint
            try:
                save_harp_checkpoint(
                    harp_checkpoint_path,
                    {
                        "candidates": candidates,
                        "sequences": sequences,
                        "story_report": story_report,
                    },
                    task_id=checkpoint_identity["task_id"],
                    job_id=job_id,
                    source_sha256=checkpoint_identity["source_sha256"],
                    transcript_sha256=transcript_sha256,
                    analyzer_version=ANALYZER_VERSION,
                )
            except FileExistsError:
                report["harp_checkpoint_write_skipped"] = "target_already_exists"
            except OSError as exc:
                report["harp_checkpoint_warning"] = (
                    f"{type(exc).__name__}: {str(exc)[:160]}"
                )
    else:
        try:
            candidates = analyze_segments(segments)
            source_duration = max(segment["end"] for segment in segments)
            candidates, rejected_candidates = validate_candidates(
                candidates, source_duration
            )
            sequences = build_story_sequences(candidates)
        except Exception as exc:
            report["status"] = "failed"
            report["errors"].append(f"story_analyze_error: {type(exc).__name__}: {exc}")
            _write_report(output_dir, report, started_ts)
            return report

        story_report = build_story_report(
            segments, candidates, sequences, transcript_srt_path.name,
            rejected_candidates=rejected_candidates,
        )
        report["harp_checkpoint_restored"] = False
        if harp_checkpoint_path is not None and checkpoint_identity is not None:
            from scripts.pipeline.stage_checkpoint import save_harp_checkpoint
            try:
                save_harp_checkpoint(
                    harp_checkpoint_path,
                    {
                        "candidates": candidates,
                        "sequences": sequences,
                        "story_report": story_report,
                    },
                    task_id=checkpoint_identity["task_id"],
                    job_id=job_id,
                    source_sha256=checkpoint_identity["source_sha256"],
                    transcript_sha256=transcript_sha256,
                    analyzer_version=ANALYZER_VERSION,
                )
            except FileExistsError:
                report["harp_checkpoint_write_skipped"] = "target_already_exists"
            except OSError as exc:
                report["harp_checkpoint_warning"] = (
                    f"{type(exc).__name__}: {str(exc)[:160]}"
                )
    story_path = output_dir / "story_candidates.json"
    story_path.write_text(
        json.dumps(story_report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["story_candidates"] = str(story_path)
    report["counts"]["candidates"] = len(candidates)
    report["counts"]["sequences"] = len(sequences)

    if not candidates:
        report["status"] = "completed_no_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    # 4. AI verify (optional)
    if router is not None:
        try:
            verify_result = verify_candidates(
                candidates, router, min_confidence=min_confidence
            )
        except Exception as exc:
            verify_result = {
                "ai_verified": False,
                "ai_provider_used": None,
                "ai_confidence_threshold": min_confidence,
                "candidates_before": len(candidates),
                "candidates_after": len(candidates),
                "verified_candidates": [
                    dict(c, ai_verified=False, ai_confidence=None, ai_reason="")
                    for c in candidates
                ],
                "rejected_candidates": [],
                "fallback_reason": f"verify_exception: {type(exc).__name__}: {str(exc)[:150]}",
            }
    else:
        verify_result = {
            "ai_verified": False,
            "ai_provider_used": None,
            "ai_confidence_threshold": min_confidence,
            "candidates_before": len(candidates),
            "candidates_after": len(candidates),
            "verified_candidates": [
                dict(c, ai_verified=False, ai_confidence=None, ai_reason="")
                for c in candidates
            ],
            "rejected_candidates": [],
            "fallback_reason": "no_router_provided",
        }

    verify_path = output_dir / "verified_candidates.json"
    verify_path.write_text(
        json.dumps(verify_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["verified_candidates"] = str(verify_path)
    report["counts"]["verified"] = verify_result["candidates_after"]
    report["counts"]["rejected"] = len(verify_result["rejected_candidates"])
    report["ai_verified"] = verify_result["ai_verified"]
    report["ai_provider_used"] = verify_result["ai_provider_used"]
    report["fallback_reason"] = verify_result.get("fallback_reason")

    candidates_for_render = verify_result["verified_candidates"]
    if not candidates_for_render:
        report["status"] = "completed_no_verified_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    # 5. Render
    clips_dir = output_dir / "clips"
    try:
        render_results = render_all(
            video_path,
            candidates_for_render,
            clips_dir,
            max_clips=max_clips,
            subtitle_segments=segments,
        )
    except Exception as exc:
        report["status"] = "failed"
        report["errors"].append(f"render_error: {type(exc).__name__}: {exc}")
        _write_report(output_dir, report, started_ts)
        return report

    successful = [r for r in render_results if r["ok"]]
    failed = [r for r in render_results if not r["ok"]]
    report["counts"]["clips_rendered"] = len(successful)
    report["counts"]["clips_failed"] = len(failed)
    report["clips"] = render_results
    report["files"]["clips_dir"] = str(clips_dir)

    if failed and not successful:
        report["status"] = "failed_render"
        report["errors"].append(f"all {len(failed)} clips failed to render")
    elif failed:
        report["status"] = "completed_partial"
    else:
        report["status"] = "completed"

    _write_report(output_dir, report, started_ts)
    return report
