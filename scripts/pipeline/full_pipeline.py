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
from visual_intelligence import analyze_video, attach_visual_context  # noqa: E402
from editing_director import direct_candidates  # noqa: E402
from campaign_intelligence import analyze_campaign  # noqa: E402
from adaptive_quality_control import assess_rendered_clips  # noqa: E402

ANALYZER_VERSION = "4.0"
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
    enable_visual_analysis: bool | None = None,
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
        "stage_timings_seconds": {},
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
    harp_started = time.perf_counter()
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
        candidates, rejected_candidates = validate_candidates(
            cached_harp["candidates"], max(segment["end"] for segment in segments)
        )
        sequences = build_story_sequences(candidates)
        story_report = build_story_report(
            segments, candidates, sequences, transcript_srt_path.name, rejected_candidates
        )
        report["harp_checkpoint_restored"] = True
        if (
            harp_checkpoint_path is not None
            and checkpoint_identity is not None
            and restore_harp_path.resolve() != harp_checkpoint_path.resolve()
        ):
            # Copy a restored artifact into this run's checkpoint directory only
            # when source and destination differ. Re-saving to the same path
            # would correctly fail because checkpoint writes never overwrite.
            from scripts.pipeline.stage_checkpoint import save_harp_checkpoint
            save_harp_checkpoint(
                harp_checkpoint_path,
                cached_harp,
                task_id=checkpoint_identity["task_id"],
                job_id=job_id,
                source_sha256=checkpoint_identity["source_sha256"],
                transcript_sha256=transcript_sha256,
                analyzer_version=ANALYZER_VERSION,
            )
    else:
        try:
            candidates = analyze_segments(segments)
            candidates, rejected_candidates = validate_candidates(
                candidates, max(segment["end"] for segment in segments)
            )
            sequences = build_story_sequences(candidates)
        except Exception as exc:
            report["status"] = "failed"
            report["errors"].append(f"story_analyze_error: {type(exc).__name__}: {exc}")
            _write_report(output_dir, report, started_ts)
            return report

        story_report = build_story_report(
            segments, candidates, sequences, transcript_srt_path.name, rejected_candidates
        )
        report["harp_checkpoint_restored"] = False
        if harp_checkpoint_path is not None and checkpoint_identity is not None:
            from scripts.pipeline.stage_checkpoint import save_harp_checkpoint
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
    story_path = output_dir / "story_candidates.json"
    story_path.write_text(
        json.dumps(story_report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["stage_timings_seconds"]["harp_analysis"] = round(time.perf_counter() - harp_started, 3)
    report["files"]["story_candidates"] = str(story_path)
    report["counts"]["candidates"] = len(candidates)
    report["counts"]["sequences"] = len(sequences)

    if not candidates:
        report["status"] = "completed_no_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    # 4. Optional visual intelligence. It is enabled only by an explicit
    # workflow setting and fails open for availability, never for evidence claims.
    visual_started = time.perf_counter()
    if enable_visual_analysis is None:
        import os
        enable_visual_analysis = os.environ.get("AUTOCLIP_ENABLE_VISION", "0").lower() == "true"
    visual_result = (
        analyze_video(video_path)
        if enable_visual_analysis
        else {"status": "disabled", "provider": None, "scenes": []}
    )
    visual_path = output_dir / "visual_analysis.json"
    visual_path.write_text(
        json.dumps(visual_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["visual_analysis"] = str(visual_path)
    report["visual_analysis_status"] = visual_result.get("status", "unavailable")
    report["visual_frames_analyzed"] = visual_result.get("frames_analyzed", 0)
    report["stage_timings_seconds"]["visual_analysis"] = round(time.perf_counter() - visual_started, 3)
    candidates_for_verification = attach_visual_context(
        candidates, visual_result.get("scenes", [])
    )

    # 5. AI verify (optional)
    verify_started = time.perf_counter()
    if router is not None:
        try:
            verify_result = verify_candidates(
                candidates_for_verification, router, min_confidence=min_confidence
            )
        except Exception as exc:
            verify_result = {
                "ai_verified": False,
                "ai_provider_used": None,
                "ai_confidence_threshold": min_confidence,
                "candidates_before": len(candidates_for_verification),
                "candidates_after": len(candidates_for_verification),
                "verified_candidates": [
                    dict(c, ai_verified=False, ai_confidence=None, ai_reason="")
                    for c in candidates_for_verification
                ],
                "rejected_candidates": [],
                "fallback_reason": f"verify_exception: {type(exc).__name__}: {str(exc)[:150]}",
            }
    else:
        verify_result = {
            "ai_verified": False,
            "ai_provider_used": None,
            "ai_confidence_threshold": min_confidence,
            "candidates_before": len(candidates_for_verification),
            "candidates_after": len(candidates_for_verification),
            "verified_candidates": [
                dict(c, ai_verified=False, ai_confidence=None, ai_reason="")
                for c in candidates_for_verification
            ],
            "rejected_candidates": [],
            "fallback_reason": "no_router_provided",
        }

    verify_path = output_dir / "verified_candidates.json"
    verify_path.write_text(
        json.dumps(verify_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["stage_timings_seconds"]["ai_verification"] = round(time.perf_counter() - verify_started, 3)
    report["files"]["verified_candidates"] = str(verify_path)
    report["counts"]["verified"] = (
        len(verify_result["verified_candidates"])
        if verify_result["ai_verified"]
        else 0
    )
    report["counts"]["rejected"] = len(verify_result["rejected_candidates"])
    report["ai_verified"] = verify_result["ai_verified"]
    report["ai_provider_used"] = verify_result["ai_provider_used"]
    report["fallback_reason"] = verify_result.get("fallback_reason")

    if not verify_result["ai_verified"]:
        report["status"] = "completed_no_verified_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    candidates_for_render = verify_result["verified_candidates"]
    if not candidates_for_render:
        report["status"] = "completed_no_verified_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    # 6. Campaign intelligence: infer creative intent from source evidence.
    campaign_started = time.perf_counter()
    if router is not None:
        campaign_result = analyze_campaign(
            segments, visual_result.get("scenes", []), candidates_for_render, router
        )
    else:
        campaign_result = {
            "status": "unavailable", "reason": "no_router_provided", "strategy": None,
            "execution_authorized": False, "drive_write_authorized": False,
        }
    campaign_path = output_dir / "campaign_strategy.json"
    campaign_path.write_text(
        json.dumps(campaign_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["campaign_strategy"] = str(campaign_path)
    report["campaign_strategy_status"] = campaign_result["status"]
    report["campaign_type"] = (
        campaign_result.get("strategy", {}).get("campaign_type")
        if campaign_result.get("strategy") else None
    )
    report["stage_timings_seconds"]["campaign_intelligence"] = round(
        time.perf_counter() - campaign_started, 3
    )

    # 7. AI editing direction adapts each verified clip to the campaign brief.
    director_started = time.perf_counter()
    if router is not None:
        campaign_strategy = campaign_result.get("strategy")
        if (
            not isinstance(campaign_strategy, dict)
            or campaign_strategy.get("confidence", 0) < 6
        ):
            campaign_strategy = None
        director_result = direct_candidates(
            candidates_for_render, router, campaign_strategy, max_candidates=max_clips
        )
    else:
        director_result = {
            "status": "unavailable",
            "directions": [],
            "candidates": [dict(candidate) for candidate in candidates_for_render],
            "execution_authorized": False,
            "drive_write_authorized": False,
        }
    candidates_for_render = director_result["candidates"]
    director_path = output_dir / "editing_directions.json"
    director_path.write_text(
        json.dumps(director_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["editing_directions"] = str(director_path)
    report["editing_directions_status"] = director_result["status"]
    report["stage_timings_seconds"]["editing_direction"] = round(time.perf_counter() - director_started, 3)

    # 8. Render
    render_started = time.perf_counter()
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
        report["stage_timings_seconds"]["rendering"] = round(time.perf_counter() - render_started, 3)
        report["status"] = "failed"
        report["errors"].append(f"render_error: {type(exc).__name__}: {exc}")
        _write_report(output_dir, report, started_ts)
        return report

    report["stage_timings_seconds"]["rendering"] = round(time.perf_counter() - render_started, 3)
    successful = [r for r in render_results if r["ok"]]
    failed = [r for r in render_results if not r["ok"]]
    report["counts"]["clips_rendered"] = len(successful)
    report["counts"]["clips_failed"] = len(failed)
    report["clips"] = render_results
    report["files"]["clips_dir"] = str(clips_dir)

    # 9. Adaptive Quality Control: deterministic media validation plus
    # bounded rendered-frame review and evidence-led AI assessment.
    qc_started = time.perf_counter()
    try:
        quality_result = assess_rendered_clips(
            render_results,
            candidates_for_render,
            campaign_result,
            router,
        )
    except Exception as exc:
        quality_result = {
            "status": "review",
            "reason": f"quality_control_exception:{type(exc).__name__}",
            "clips_reviewed": len(render_results),
            "clips_passed": 0,
            "clips_review": len(render_results),
            "clips_rejected": 0,
            "clips": [],
            "execution_authorized": False,
            "drive_write_authorized": False,
        }
    quality_path = output_dir / "quality_control.json"
    quality_path.write_text(
        json.dumps(quality_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["quality_control"] = str(quality_path)
    report["quality_control"] = quality_result
    report["quality_control_status"] = quality_result["status"]
    report["quality_control_reason"] = quality_result.get("reason")
    report["counts"]["quality_passed"] = quality_result.get("clips_passed", 0)
    report["counts"]["quality_review"] = quality_result.get("clips_review", 0)
    report["counts"]["quality_rejected"] = quality_result.get("clips_rejected", 0)
    report["stage_timings_seconds"]["quality_control"] = round(
        time.perf_counter() - qc_started, 3
    )

    if failed and not successful:
        report["status"] = "failed_render"
        report["errors"].append(f"all {len(failed)} clips failed to render")
    elif failed:
        report["status"] = "completed_partial"
    elif quality_result["status"] == "rejected":
        report["status"] = "quality_rejected"
    elif quality_result["status"] != "passed":
        report["status"] = "completed_qc_review"
    else:
        report["status"] = "completed"

    _write_report(output_dir, report, started_ts)
    return report
