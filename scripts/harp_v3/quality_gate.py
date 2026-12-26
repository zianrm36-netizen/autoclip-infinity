"""Deterministic quality gate inspired by proven open-source clip validators.

This module is dependency-free and validates HARP's existing candidate schema.
It does not rewrite transcripts or change source media.
"""
from __future__ import annotations

import math
from typing import Any


def _number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _rank_key(pair: tuple[int, Any]) -> tuple[float, int]:
    index, candidate = pair
    if not isinstance(candidate, dict):
        return (float("inf"), index)
    score = candidate.get("rule_score", candidate.get("average_score", 0))
    return (-float(score), index) if _number(score) else (float("inf"), index)


def _overlap_ratio(left: dict, right: dict) -> float:
    intersection = max(
        0.0,
        min(left["end_seconds"], right["end_seconds"])
        - max(left["start_seconds"], right["start_seconds"]),
    )
    shorter = min(
        left["end_seconds"] - left["start_seconds"],
        right["end_seconds"] - right["start_seconds"],
    )
    return intersection / shorter if shorter > 0 else 1.0


def validate_candidates(
    candidates: list[dict],
    source_duration: float,
    *,
    max_duration: float = 90.0,
    max_same_category_overlap: float = 0.30,
) -> tuple[list[dict], list[dict]]:
    """Return accepted and rejected candidates without mutating the input.

    Only candidates carrying an explicit structured HARP v4 decision can pass.
    Overlapping HARP clips share the compatibility category HOOK, so near-
    duplicate clip windows are suppressed while the strongest HARP score wins.
    """
    if not _number(source_duration) or source_duration <= 0:
        raise ValueError("source_duration must be a finite positive number")
    if not _number(max_duration) or max_duration <= 0:
        raise ValueError("max_duration must be a finite positive number")
    if (
        not _number(max_same_category_overlap)
        or not 0 <= max_same_category_overlap <= 1
    ):
        raise ValueError("max_same_category_overlap must be between 0 and 1")

    accepted_ranked: list[dict] = []
    rejected: list[dict] = []

    for original_index, candidate in sorted(
        enumerate(candidates), key=_rank_key
    ):
        reason = None
        if not isinstance(candidate, dict):
            reason = "candidate_not_object"
        elif candidate.get("harp_eligible") is not True or candidate.get("tipe") not in {"harp", "moment"}:
            detail = candidate.get("alasan_gugur")
            reason = (
                f"harp_structure_rejected:{detail}"
                if detail else "missing_or_rejected_structured_harp_decision"
            )
        elif candidate.get("harp_version") != "4.0":
            reason = "unsupported_harp_version"
        else:
            start = candidate.get("start_seconds")
            end = candidate.get("end_seconds")
            score = candidate.get("rule_score", candidate.get("average_score"))
            category = candidate.get("category")
            evidence = candidate.get("evidence")

            if not _number(start) or not _number(end):
                reason = "invalid_timestamps"
            elif start < 0 or end <= start:
                reason = "outside_source_bounds"
            else:
                if end > source_duration:
                    payoff = candidate.get("segmen", {}).get("payoff", {}) if candidate.get("tipe") == "harp" else {}
                    has_protected_breath = (
                        isinstance(payoff, dict)
                        and _number(payoff.get("end"))
                        and payoff["end"] <= source_duration
                        and end <= source_duration + 0.5 + 1e-6
                    )
                    if not has_protected_breath:
                        reason = "outside_source_bounds"
                if reason is None and end - start > max_duration:
                    reason = "duration_exceeds_limit"
                if reason is None and (not _number(score) or not 0 <= score <= 100):
                    reason = "invalid_score"
                if reason is None and (not isinstance(category, str) or not category.strip()):
                    reason = "missing_category"
                if reason is None and (not isinstance(evidence, str) or not evidence.strip()):
                    reason = "missing_evidence"
                if reason is None and candidate.get("tipe") == "harp":
                    stages = candidate.get("segmen")
                    if not isinstance(stages, dict):
                        reason = "missing_harp_segments"
                    else:
                        hook = stages.get("hook", {})
                        payoff = stages.get("payoff", {})
                        reveal = stages.get("reveal", {})
                        ratio = candidate.get("reveal_position_ratio")
                        attention_gap = candidate.get("attention_max_gap_seconds")
                        if not isinstance(hook, dict) or not _number(hook.get("skor")) or hook["skor"] < 6:
                            reason = "hook_score_below_6"
                        elif hook.get("sentence_boundary") is not True:
                            reason = "hook_not_at_sentence_boundary"
                        elif not _number(attention_gap) or attention_gap > 2:
                            reason = "attention_dead_gap_over_2_seconds"
                        elif not isinstance(payoff, dict) or not _number(payoff.get("skor")) or payoff["skor"] < 6:
                            reason = "payoff_score_below_6"
                        elif not isinstance(reveal, dict):
                            reason = "missing_reveal_segment"
                        elif reveal.get("sentence_boundary") is not True:
                            reason = "reveal_not_at_sentence_boundary"
                        elif payoff.get("sentence_boundary") is not True:
                            reason = "payoff_not_at_sentence_boundary"
                        elif not _number(ratio) or not 0.40 <= ratio <= 0.75:
                            reason = "reveal_outside_40_75_percent"
                        elif start != hook.get("start"):
                            reason = "clip_does_not_start_at_hook"
                        elif not _number(payoff.get("end")) or end + 1e-6 < payoff["end"] + 0.5:
                            reason = "payoff_breath_cut"
                        elif not 25 <= end - start <= 60:
                            reason = "duration_outside_25_60_seconds"
                if reason is None:
                    duplicate = next(
                        (
                            prior for prior in accepted_ranked
                            if prior["category"] == candidate["category"]
                            and _overlap_ratio(prior, candidate) > max_same_category_overlap
                        ),
                        None,
                    )
                    if duplicate is not None:
                        reason = "same_category_overlap"
                if reason is None and candidate.get("tipe") == "moment":
                    emotion = candidate.get("emosi")
                    moment_segments = candidate.get("segmen")
                    hook = moment_segments.get("hook", {}) if isinstance(moment_segments, dict) else {}
                    if not isinstance(emotion, dict) or not _number(emotion.get("skor")) or emotion["skor"] < 6:
                        reason = "moment_emotion_score_below_6"
                    elif not isinstance(hook, dict) or not _number(hook.get("skor")) or hook["skor"] < 6:
                        reason = "hook_score_below_6"
                    elif hook.get("sentence_boundary") is not True:
                        reason = "moment_not_at_sentence_boundary"
                    elif not _number(hook.get("end")) or hook["end"] - hook.get("start", start) > 3:
                        reason = "moment_hook_exceeds_3_seconds"
                    elif start != hook.get("start"):
                        reason = "clip_does_not_start_at_hook"
                    elif not 25 <= end - start <= 60:
                        reason = "moment_duration_outside_25_60_seconds"

        if reason:
            rejected_candidate = dict(candidate) if isinstance(candidate, dict) else candidate
            if isinstance(rejected_candidate, dict):
                rejected_candidate["harp_eligible"] = False
                if not rejected_candidate.get("alasan_gugur"):
                    rejected_candidate["alasan_gugur"] = reason
            rejected.append({
                "index": original_index,
                "candidate": rejected_candidate,
                "reason": reason,
            })
        else:
            accepted_ranked.append(candidate)

    accepted = sorted(
        accepted_ranked,
        key=lambda item: (item["start_seconds"], item["end_seconds"]),
    )
    rejected.sort(key=lambda item: item["index"])
    return accepted, rejected
