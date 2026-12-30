"""Full pipeline orchestrator — source intelligence -> AI editorial -> render -> AI QC."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from scripts.harp_v3.srt_parser import parse_srt  # noqa: E402
from ai_editorial_intelligence import discover_candidates  # noqa: E402
from ai_verifier import verify_candidates  # noqa: E402
from renderer import render_all  # noqa: E402
from clipyyy_adapter import map_harp_candidates  # noqa: E402
from visual_intelligence import analyze_video, attach_visual_context  # noqa: E402
from editing_director import direct_candidates  # noqa: E402
from campaign_intelligence import analyze_campaign  # noqa: E402
from campaign_compliance import assess_campaign_compliance  # noqa: E402
from campaign_brief_intelligence import parse_campaign_brief, merge_campaign_rules  # noqa: E402
from adaptive_quality_control import assess_rendered_clips  # noqa: E402
from scene_detection import detect_shot_boundaries  # noqa: E402
from stage_cache import StageCache  # noqa: E402

ANALYZER_VERSION = "AI_EDITORIAL_1.10"
DEFAULT_JOB_ID = "PIPELINE-001"


def validate_producer_blueprint(
    raw: Any, segments: list[dict[str, Any]], source_duration: float,
) -> dict[str, Any]:
    """Validate an AI Producer plan and ground every clip's evidence in this source transcript."""
    from scripts.ai_producer_blueprint import validate_blueprint

    blueprint = validate_blueprint(raw)
    transcript = " ".join(
        item.get("text", "") for item in segments
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    )
    normalized_source = " ".join(
        re.sub(r"[^\w\s]", " ", transcript.casefold()).split()
    )
    for index, clip in enumerate(blueprint["clips"]):
        evidence = " ".join(
            re.sub(r"[^\w\s]", " ", clip["evidence"].casefold()).split()
        )
        if evidence and evidence not in normalized_source:
            raise ValueError(f"producer blueprint clips[{index}] evidence is not grounded in this source transcript")
        start, end = clip["start_seconds"], clip["end_seconds"]
        if start is not None and (end is None or end > source_duration):
            raise ValueError(f"producer blueprint clips[{index}] timestamp exceeds source duration")
    return blueprint


def producer_blueprint_prompt_context(blueprint: dict[str, Any]) -> dict[str, Any]:
    """Expose compact creative hints and user campaign rules, never model-authored timestamps."""
    rules = blueprint.get("campaign_rules", {})
    rules = rules if isinstance(rules, dict) else {}
    return {
        "campaign_type": str(blueprint.get("campaign_type", "general"))[:80],
        "target_audience": str(blueprint.get("target_audience", ""))[:160],
        "objective": str(blueprint.get("objective", ""))[:160],
        "creative_concept": str(blueprint.get("creative_concept", ""))[:200],
        "campaign_rules": {
            "must_include": [str(item)[:120] for item in rules.get("must_include", [])[:10]],
            "must_avoid": [str(item)[:120] for item in rules.get("must_avoid", [])[:10]],
            "visual_requirements": [str(item)[:120] for item in rules.get("visual_requirements", [])[:10]],
            "required_cta": str(rules.get("required_cta", ""))[:120],
            "required_hashtags": [str(item)[:42] for item in rules.get("required_hashtags", [])[:10]],
            "platform": rules.get("platform"),
            "max_clip_duration_seconds": rules.get("max_clip_duration_seconds"),
        },
        "clips": [{
            "clip_id": str(clip.get("clip_id", ""))[:60],
            "category": clip.get("category"),
            "hook": str(clip.get("hook", ""))[:180],
            "story_beat": str(clip.get("story_beat", ""))[:180],
            "on_screen_text": str(clip.get("on_screen_text", ""))[:180],
            "text_placement": clip.get("text_placement"),
            "visual_direction": str(clip.get("visual_direction", ""))[:180],
            "subtitle_style": str(clip.get("subtitle_style", ""))[:40],
            "cta": str(clip.get("cta", ""))[:120],
            "evidence": str(clip.get("evidence", ""))[:180],
        } for clip in blueprint.get("clips", [])[:5]],
    }


def _source_duration_seconds(video_path: Path, segments: list[dict[str, Any]]) -> float:
    """Prefer the media container duration; use transcript bounds only as a test-safe fallback."""
    try:
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(video_path),
            ],
            capture_output=True, text=True, timeout=30, check=False,
        )
        if probe.returncode == 0:
            duration = float(probe.stdout.strip())
            if duration > 0:
                return duration
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    # Some orchestration unit tests deliberately use placeholder media bytes.
    # Real jobs must have FFprobe available and a valid source before rendering.
    return max(float(segment["end"]) for segment in segments)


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
    """Build AI editorial discovery report."""
    rejected_candidates = rejected_candidates or []
    categories = ("HOOK", "ATTENTION", "REVEAL", "PAYOFF", "CTA", "MOMENT")
    summary = {
        category: sum(1 for c in candidates if c.get("category") == category)
        for category in categories
    }
    return {
        "analyzer_version": ANALYZER_VERSION,
        "source": source_name,
        "segment_count": len(segments),
        "candidate_count": len(candidates),
        "editorial_policy": {
            "status": "ai_decided_with_deterministic_safety_validation",
            "accepted": len(candidates),
            "rejected": len(rejected_candidates),
            "framework": "AI_EDITORIAL_1.0",
            "standards": {
                "clip_duration_seconds": [25, 60],
                "hook_max_seconds": 3,
                "reveal_position_ratio": [0.40, 0.75],
                "attention_max_gap_seconds": 2,
                "payoff_breath_seconds": 0.5,
                "minimum_stage_score": 6,
                "weights": {"hook": 0.35, "payoff": 0.30, "reveal": 0.20, "attention": 0.15},
            },
        },
        "rejected_candidates": rejected_candidates,
        "sequence_count": len(sequences),
        "method": "AI semantic editorial discovery using transcript and bounded visual evidence",
        "semantic_status": "ai_editorial_decision",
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
    max_clips: int = 20,
    min_confidence: int = 7,
    checkpoint_dir: Path | str | None = None,
    checkpoint_restore_dir: Path | str | None = None,
    checkpoint_identity: dict[str, str] | None = None,
    enable_visual_analysis: bool | None = None,
    producer_blueprint: dict[str, Any] | None = None,
    campaign_brief_text: str | None = None,
) -> dict[str, Any]:
    """Run visual/campaign intelligence -> AI editorial -> verify -> render -> AI QC.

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
        "source_duration_seconds": None,
        "producer_blueprint_status": "not_provided" if producer_blueprint is None else "pending_validation",
        "campaign_brief_status": "not_provided" if campaign_brief_text is None else "pending_parse",
        "router_provided": router is not None,
        "editorial_engine": "AI_EDITORIAL_1.0",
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
    source_duration = _source_duration_seconds(video_path, segments)
    report["source_duration_seconds"] = round(source_duration, 3)
    validated_blueprint = None
    if producer_blueprint is not None:
        try:
            validated_blueprint = validate_producer_blueprint(
                producer_blueprint, segments, source_duration
            )
        except Exception as exc:
            report["producer_blueprint_status"] = "rejected"
            report["status"] = "failed"
            report["errors"].append(
                f"producer_blueprint_validation: {type(exc).__name__}: {str(exc)[:240]}"
            )
            _write_report(output_dir, report, started_ts)
            return report
        report["producer_blueprint_status"] = "validated"
        blueprint_path = output_dir / "producer_blueprint.json"
        blueprint_path.write_text(
            json.dumps(validated_blueprint, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        report["files"]["producer_blueprint"] = str(blueprint_path)

    campaign_brief_result = None
    if campaign_brief_text is not None:
        try:
            campaign_brief_result = parse_campaign_brief(campaign_brief_text, router)
            report["campaign_brief_status"] = "parsed"
            brief_text_path = output_dir / "campaign_brief.txt"
            brief_text_path.write_text(campaign_brief_text[:30000], encoding="utf-8")
            report["files"]["campaign_brief_text"] = str(brief_text_path)
            brief_rules_path = output_dir / "campaign_brief_rules.json"
            brief_rules_path.write_text(
                json.dumps(campaign_brief_result, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            report["files"]["campaign_brief_rules"] = str(brief_rules_path)
            report["campaign_brief_summary"] = campaign_brief_result.get("summary", "")
            report["campaign_brief_unresolved_items"] = campaign_brief_result.get("unresolved_items", [])
            if report["campaign_brief_unresolved_items"]:
                report["campaign_brief_status"] = "needs_review"
                report["status"] = "campaign_brief_needs_review"
                _write_report(output_dir, report, started_ts)
                return report
        except Exception as exc:
            report["campaign_brief_status"] = "rejected"
            report["status"] = "campaign_brief_parse_failed"
            report["errors"].append(
                f"campaign_brief_validation: {type(exc).__name__}: {str(exc)[:240]}"
            )
            _write_report(output_dir, report, started_ts)
            return report

    blueprint_rules = (
        validated_blueprint.get("campaign_rules", {})
        if validated_blueprint is not None else {}
    )
    try:
        effective_campaign_rules = merge_campaign_rules(
            campaign_brief_result.get("rules", {}) if campaign_brief_result else {},
            blueprint_rules,
        )
    except Exception as exc:
        report["campaign_brief_status"] = (
            "conflict" if campaign_brief_result is not None else report["campaign_brief_status"]
        )
        report["status"] = "campaign_rules_conflict"
        report["errors"].append(
            f"campaign_rules_merge: {type(exc).__name__}: {str(exc)[:240]}"
        )
        _write_report(output_dir, report, started_ts)
        return report
    report["campaign_rules"] = effective_campaign_rules
    report["campaign_rules_source"] = (
        "brief_and_blueprint" if campaign_brief_result and validated_blueprint
        else "brief" if campaign_brief_result
        else "blueprint" if validated_blueprint else "none"
    )

    # Resume only when job, source bytes, transcript bytes and stage version match.
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    cache_identity = {
        "task_id": (checkpoint_identity or {}).get("task_id", job_id),
        "job_id": job_id,
        "source_sha256": _file_sha256(video_path),
        "transcript_sha256": _file_sha256(transcript_srt_path),
        "analyzer_version": ANALYZER_VERSION,
        "caller_identity": checkpoint_identity or {},
        "router_enabled": router is not None,
        "router_type": (
            f"{type(router).__module__}.{type(router).__qualname__}"
            if router is not None else "none"
        ),
        "max_clips": max_clips,
        "min_confidence": min_confidence,
        "producer_blueprint_sha256": (
            hashlib.sha256(
                json.dumps(validated_blueprint, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            if validated_blueprint is not None else None
        ),
        "campaign_brief_sha256": (
            hashlib.sha256(campaign_brief_text.encode("utf-8")).hexdigest()
            if campaign_brief_text is not None else None
        ),
    }
    stage_cache = StageCache(
        save_dir=checkpoint_dir,
        restore_dir=checkpoint_restore_dir if checkpoint_restore_dir is not None else checkpoint_dir,
        identity=cache_identity,
    )
    cache_report = {"enabled": stage_cache.enabled, "restored": [], "saved": [], "not_cached": []}
    report["stage_cache"] = cache_report

    def _cached_stage(name: str, version: str, compute):
        cached = stage_cache.load(name, version)
        if cached is not None:
            cache_report["restored"].append(name)
            return cached
        value = compute()
        retryable_failure = (
            isinstance(value, dict)
            and (
                value.get("status") in {"unavailable", "failed", "error"}
                or (
                    value.get("ai_verified") is False
                    and bool(value.get("fallback_reason"))
                )
            )
        )
        if retryable_failure:
            cache_report["not_cached"].append(name)
        else:
            stage_cache.save(name, version, value)
            if stage_cache.save_dir is not None:
                cache_report["saved"].append(name)
        return value

    # 3. Deterministic shot boundaries supplement (never replace) AI visual evidence.
    shot_started = time.perf_counter()
    shot_result = _cached_stage("shot_detection", "shot-v1", lambda: detect_shot_boundaries(video_path))
    shot_path = output_dir / "shot_boundaries.json"
    shot_path.write_text(json.dumps(shot_result, indent=2, ensure_ascii=False), encoding="utf-8")
    report["files"]["shot_boundaries"] = str(shot_path)
    report["shot_detection_status"] = shot_result.get("status", "unavailable")
    report["shot_count"] = shot_result.get("scene_count", 0)
    report["stage_timings_seconds"]["shot_detection"] = round(time.perf_counter() - shot_started, 3)

    # 4. Visual Intelligence runs before editorial candidate discovery.
    visual_started = time.perf_counter()
    if enable_visual_analysis is None:
        import os
        enable_visual_analysis = os.environ.get("AUTOCLIP_ENABLE_VISION", "0").lower() == "true"
    visual_result = _cached_stage(
        "visual_analysis",
        "vision-enabled-v1" if enable_visual_analysis else "vision-disabled-v1",
        lambda: (
            analyze_video(video_path)
            if enable_visual_analysis
            else {"status": "disabled", "provider": None, "scenes": []}
        ),
    )
    visual_path = output_dir / "visual_analysis.json"
    visual_path.write_text(json.dumps(visual_result, indent=2, ensure_ascii=False), encoding="utf-8")
    report["files"]["visual_analysis"] = str(visual_path)
    report["visual_analysis_status"] = visual_result.get("status", "unavailable")
    report["visual_frames_analyzed"] = visual_result.get("frames_analyzed", 0)
    report["stage_timings_seconds"]["visual_analysis"] = round(time.perf_counter() - visual_started, 3)

    # 4. Campaign Intelligence understands the source before clip discovery.
    campaign_started = time.perf_counter()
    def _analyze_campaign():
        if router is not None:
            return analyze_campaign(segments, visual_result.get("scenes", []), [], router)
        return {
            "status": "unavailable", "reason": "no_router_provided", "strategy": None,
            "execution_authorized": False, "drive_write_authorized": False,
        }

    campaign_result = _cached_stage("campaign_intelligence", "campaign-v3-provider-outage-grounded-fallback", _analyze_campaign)
    if validated_blueprint is not None or campaign_brief_result is not None:
        strategy = campaign_result.get("strategy")
        if not isinstance(strategy, dict):
            strategy = {
                "campaign_type": validated_blueprint["campaign_type"] if validated_blueprint else "general",
                "confidence": 0,
                "evidence_basis": "transcript",
                "evidence": (
                    [clip["evidence"] for clip in validated_blueprint["clips"][:3]]
                    if validated_blueprint else []
                ),
                "audience_promise": (
                    validated_blueprint["objective"][:120]
                    if validated_blueprint else "Penuhi aturan brief tanpa mengarang fakta."
                ),
                "primary_angle": (
                    validated_blueprint["creative_concept"][:120]
                    if validated_blueprint else "Pilih sudut cerita dari bukti video."
                ),
                "hook_strategy": "Patuhi aturan campaign dan pilih hook dari bukti sumber.",
                "narrative_arc": "Pertahankan urutan Hook, Attention, Reveal, Payoff dari bukti sumber.",
                "cta_strategy": "Gunakan CTA wajib hanya sesuai brief dan bukti yang tersedia.",
            }
        strategy["campaign_rules"] = effective_campaign_rules
        if validated_blueprint is not None:
            blueprint_context = producer_blueprint_prompt_context(validated_blueprint)
            blueprint_context["campaign_rules"] = effective_campaign_rules
            strategy["producer_blueprint"] = blueprint_context
            campaign_result["producer_blueprint_status"] = "validated"
        if campaign_brief_result is not None:
            campaign_result["campaign_brief_status"] = "parsed"
        campaign_result["strategy"] = strategy
    campaign_path = output_dir / "campaign_strategy.json"
    campaign_path.write_text(json.dumps(campaign_result, indent=2, ensure_ascii=False), encoding="utf-8")
    report["files"]["campaign_strategy"] = str(campaign_path)
    report["campaign_strategy_status"] = campaign_result.get("status", "unavailable")
    report["campaign_type"] = (
        campaign_result.get("strategy", {}).get("campaign_type")
        if isinstance(campaign_result.get("strategy"), dict) else None
    )
    report["stage_timings_seconds"]["campaign_intelligence"] = round(
        time.perf_counter() - campaign_started, 3
    )

    # 5. AI Editorial Intelligence discovers and scores story candidates.
    editorial_started = time.perf_counter()
    discovery_result = _cached_stage(
        "editorial_discovery",
        ANALYZER_VERSION,
        lambda: discover_candidates(
            segments, visual_result.get("scenes", []), campaign_result, router,
            source_duration=source_duration, max_candidates=max_clips,
            shot_boundaries=shot_result.get("scenes", []),
        ),
    )
    candidates = discovery_result.get("candidates", [])
    rejected_candidates = discovery_result.get("rejected_candidates", [])
    report["editorial_rejected_candidates"] = [
        {"index": item.get("index"), "reason": str(item.get("reason", ""))[:180]}
        for item in rejected_candidates[:8] if isinstance(item, dict)
    ]
    report["ai_editorial_status"] = discovery_result.get("status", "unavailable")
    report["ai_editorial_provider_used"] = discovery_result.get("ai_provider_used")
    report["ai_editorial_fallback_reason"] = discovery_result.get("fallback_reason")
    report["ai_editorial_recovery_attempts"] = discovery_result.get("recovery_attempts")
    report["ai_editorial_repair_attempted"] = discovery_result.get("repair_attempted", False)
    if discovery_result.get("repair_feedback"):
        report["ai_editorial_repair_feedback"] = discovery_result["repair_feedback"][-1200:]
    report["ai_verified"] = discovery_result.get("ai_verified") is True
    report["stage_cache_enabled"] = stage_cache.enabled
    report["stage_timings_seconds"]["ai_editorial_discovery"] = round(
        time.perf_counter() - editorial_started, 3
    )
    report["counts"]["candidates"] = len(candidates)
    report["counts"]["editorial_rejected"] = len(rejected_candidates)
    story_report = build_story_report(
        segments, candidates, [], transcript_srt_path.name, rejected_candidates
    )
    story_path = output_dir / "story_candidates.json"
    story_path.write_text(json.dumps(story_report, indent=2, ensure_ascii=False), encoding="utf-8")
    report["files"]["story_candidates"] = str(story_path)

    if discovery_result.get("status") != "success":
        report["status"] = "completed_ai_unavailable"
        report["errors"].append("AI editorial discovery unavailable; no heuristic fallback was used")
        _write_report(output_dir, report, started_ts)
        return report
    if not candidates:
        report["status"] = "completed_no_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    candidates_for_verification = attach_visual_context(
        candidates, visual_result.get("scenes", [])
    )

    # 5. AI verify (optional)
    verify_started = time.perf_counter()
    def _verify_candidates():
        if router is not None:
            try:
                return verify_candidates(
                    candidates_for_verification, router, min_confidence=min_confidence
                )
            except Exception as exc:
                return {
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
        return {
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

    verify_result = _cached_stage("ai_verification", "verify-v3-schema-recovery", _verify_candidates)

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
        report["status"] = (
            "completed_ai_unavailable"
            if verify_result.get("fallback_reason")
            else "completed_no_verified_candidates"
        )
        _write_report(output_dir, report, started_ts)
        return report

    candidates_for_render = verify_result["verified_candidates"]
    if not candidates_for_render:
        report["status"] = "completed_no_verified_candidates"
        _write_report(output_dir, report, started_ts)
        return report

    # 7. AI editing direction adapts each verified clip to the campaign brief.
    director_started = time.perf_counter()
    def _direct_candidates():
        if router is not None:
            campaign_strategy = campaign_result.get("strategy")
            if (
                not isinstance(campaign_strategy, dict)
                or (
                    campaign_strategy.get("confidence", 0) < 6
                    and not isinstance(campaign_strategy.get("producer_blueprint"), dict)
                    and not any(
                        campaign_strategy.get("campaign_rules", {}).values()
                        if isinstance(campaign_strategy.get("campaign_rules"), dict) else []
                    )
                )
            ):
                campaign_strategy = None
            return direct_candidates(
                candidates_for_render, router, campaign_strategy, max_candidates=max_clips
            )
        return {
            "status": "unavailable",
            "directions": [],
            "candidates": [dict(candidate) for candidate in candidates_for_render],
            "execution_authorized": False,
            "drive_write_authorized": False,
        }

    director_result = _cached_stage("editing_direction", "director-v1", _direct_candidates)
    candidates_for_render = director_result["candidates"]
    campaign_rules = effective_campaign_rules
    try:
        candidates_for_render, compliance_result = assess_campaign_compliance(
            candidates_for_render, campaign_rules
        )
    except Exception as exc:
        report["campaign_compliance_status"] = "rejected"
        report["status"] = "campaign_compliance_error"
        report["errors"].append(
            f"campaign_compliance_validation: {type(exc).__name__}: {str(exc)[:200]}"
        )
        _write_report(output_dir, report, started_ts)
        return report
    compliance_path = output_dir / "campaign_compliance.json"
    compliance_path.write_text(
        json.dumps(compliance_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["campaign_compliance"] = str(compliance_path)
    report["campaign_compliance_status"] = compliance_result["status"]
    report["campaign_compliance"] = compliance_result
    report["counts"]["campaign_compliant"] = compliance_result["passed"]
    report["counts"]["campaign_rejected"] = compliance_result["rejected"]
    if compliance_result["status"] in {"passed", "partial", "pending_post_render_verification"} and compliance_result.get("items"):
        compliant_indices = {
            item["index"] for item in compliance_result["items"]
            if item.get("status") == "passed"
        }
        candidates_for_render = [
            candidate for position, candidate in enumerate(candidates_for_render)
            if candidate.get("index", position) in compliant_indices
        ]
        director_result["directions"] = [
            item for position, item in enumerate(director_result.get("directions", []))
            if item.get("index", position) in compliant_indices
        ]
    if compliance_result.get("caption_text"):
        caption_path = output_dir / "campaign_caption.txt"
        caption_path.write_text(compliance_result["caption_text"] + "\n", encoding="utf-8")
        report["files"]["campaign_caption"] = str(caption_path)
    if compliance_result["status"] == "rejected" or not candidates_for_render:
        report["status"] = "campaign_compliance_blocked"
        _write_report(output_dir, report, started_ts)
        return report
    director_result["candidates"] = candidates_for_render
    director_path = output_dir / "editing_directions.json"
    director_path.write_text(
        json.dumps(director_result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report["files"]["editing_directions"] = str(director_path)
    report["editing_directions_status"] = director_result["status"]
    report["stage_timings_seconds"]["editing_direction"] = round(time.perf_counter() - director_started, 3)

    # 8. Render through the Clipyyy-compatible adapter. HARP evidence remains
    # AUTOCLIP-owned and is revalidated at the engine boundary before FFmpeg.
    render_started = time.perf_counter()
    clips_dir = output_dir / "clips"
    try:
        renderer_candidates = map_harp_candidates(candidates_for_render, source_duration)
        render_results = render_all(
            video_path,
            renderer_candidates,
            clips_dir,
            max_clips=max_clips,
            subtitle_segments=segments,
        )
        report["render_engine"] = "clipyyy-compatible-adapter";
        report["render_engine_harp_gate"] = "passed";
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
    if effective_campaign_rules.get("visual_requirements"):
        report["campaign_compliance_status"] = (
            "passed_after_post_render_qc"
            if quality_result["status"] == "passed"
            else "blocked_by_post_render_qc"
        )
        compliance_result["status"] = report["campaign_compliance_status"]
        compliance_result["visual_requirements_enforcement"] = (
            "passed_after_post_render_qc"
            if quality_result["status"] == "passed"
            else "blocked_by_post_render_qc"
        )
        compliance_path.write_text(
            json.dumps(compliance_result, indent=2, ensure_ascii=False), encoding="utf-8"
        )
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
    elif quality_result["status"] != "passed":
        # Production completion is independent from editorial QC disposition.
        # Preserve per-clip PASS/REVIEW/REJECT labels and warnings in the report,
        # but do not discard a technically rendered batch solely because an
        # editorial reviewer rejected or could not confidently assess a clip.
        report["status"] = "completed_with_qc_warnings"
        report["production_status"] = "rendered"
        report["delivery_note"] = (
            "Rendered clips are available with per-clip QC labels; "
            "REVIEW/REJECT items are not represented as quality PASS."
        )
    else:
        report["status"] = "completed"
        report["production_status"] = "rendered"

    _write_report(output_dir, report, started_ts)
    return report
