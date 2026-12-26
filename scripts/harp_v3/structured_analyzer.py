"""Structure-first HARP candidate construction.

This module treats HOOK, ATTENTION, REVEAL and PAYOFF as separate evidence
segments. Lexical rules are only anchors; eligibility is decided by structure,
timing, sentence boundaries and independent stage scores.
"""
from __future__ import annotations

import re
from typing import Any, Callable

StageScorer = Callable[[str, str], tuple[int, list[str], list[str]]]

MIN_CLIP_SECONDS = 25.0
MAX_CLIP_SECONDS = 60.0
MAX_HOOK_SECONDS = 3.0
MAX_ATTENTION_GAP_SECONDS = 2.0
PAYOFF_BREATH_SECONDS = 0.5
MIN_STAGE_SCORE = 6.0

_WORDS = re.compile(r"[a-zA-ZÀ-ÿ0-9]+")
_SENTENCE_END = re.compile(r"""[.!?…][\"'”’)]*$""")
_QUESTION = re.compile(r"\?")
_CONTRAST = re.compile(
    r"\b(tapi|namun|tetapi|sedangkan|padahal|ternyata|meskipun|belum|"
    r"masih|justru|kenapa|mengapa|bagaimana|apakah|ternyata)\b",
    re.IGNORECASE,
)
_HOOK_BOOST = re.compile(
    r"\b(gak nyangka|tidak menyangka|kok bisa|kenapa|ternyata|"
    r"lihat hasilnya|kali ini kita bandingkan|akan menentukan|"
    r"mustahil|rahasia|cuma dalam|hanya dalam)\b",
    re.IGNORECASE,
)
_REVEAL_BOOST = re.compile(
    r"\b(inilah hasil|hasil pengujian|hasil fotonya|hasil videonya|"
    r"hasil akhirnya|proses pengecatan|caranya adalah|begini caranya|"
    r"ternyata hasilnya|akhirnya jadi)\b",
    re.IGNORECASE,
)
_PAYOFF_BOOST = re.compile(
    r"\b(kesimpulannya|menurut gue|menurut saya|hasil akhirnya|"
    r"akhirnya selesai|sudah selesai|sudah jadi|saya rekomendasikan|"
    r"gue rekomendasikan|paling worth it|worth to buy|overall keren|"
    r"hasilnya keren|hasilnya gokil|di luar ekspektasi)\b",
    re.IGNORECASE,
)
_EMOTION = re.compile(
    r"\b(wkwk|haha+|hahaha|ngakak|astaga|gila|anjir|buset|waduh|"
    r"wow|kaget|terkejut|nangis|menangis|ketawa|tertawa|marah|sedih|"
    r"terharu|takut|senang|bahagia|parah|serius)\b",
    re.IGNORECASE,
)
_STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "gue", "gua",
    "saya", "kita", "kami", "untuk", "dengan", "atau", "karena",
    "jadi", "ada", "akan", "the", "a", "an", "is", "it", "to",
}


def _score_10(raw_score: int, text: str, stage: str) -> float:
    """Map rule evidence to an independent 0-10 score, with stage-specific cues."""
    import math

    score = min(10.0, math.sqrt(max(0, raw_score)) * 1.1)
    if stage == "HOOK" and _HOOK_BOOST.search(text):
        score += 1.0
    elif stage == "ATTENTION":
        if _QUESTION.search(text):
            score += 1.5
        if _CONTRAST.search(text):
            score += 1.0
    elif stage == "REVEAL" and _REVEAL_BOOST.search(text):
        score += 1.0
    elif stage == "PAYOFF" and _PAYOFF_BOOST.search(text):
        score += 1.0
    return round(min(10.0, score), 1)


def _stage(segment: dict[str, Any], category: str, scorer: StageScorer) -> dict[str, Any] | None:
    text = str(segment.get("text", "")).strip()
    raw, phrases, keywords = scorer(text, category)
    if raw < 20:
        return None
    return {
        "start": float(segment["start"]),
        "end": float(segment["end"]),
        "text": text,
        "raw_score": raw,
        "phrases": phrases,
        "keywords": keywords,
        "subtitle_index": segment.get("index"),
        "skor": _score_10(raw, text, category),
        "sentence_boundary": bool(_SENTENCE_END.search(text)),
    }


def _stage_json(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "start": round(item["start"], 3),
        "end": round(item["end"], 3),
        "teks": item["text"],
        "skor": item["skor"],
        "sentence_boundary": item["sentence_boundary"],
    }


def _loop_connected(hook_text: str, payoff_text: str) -> bool:
    hook = {
        word for word in _WORDS.findall(hook_text.lower())
        if len(word) > 3 and word not in _STOPWORDS
    }
    payoff = {
        word for word in _WORDS.findall(payoff_text.lower())
        if len(word) > 3 and word not in _STOPWORDS
    }
    if not hook or not payoff:
        return False
    return len(hook & payoff) / len(hook | payoff) >= 0.20


def _candidate(
    tipe: str,
    start: float,
    end: float,
    segmen: dict[str, Any],
    skor_harp: float,
    loop: bool,
    reasons: list[str],
    evidence: str,
    reveal_position: float | None = None,
    emotion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    duration = round(end - start, 3)
    eligible = not reasons
    result = {
        "tipe": tipe,
        "harp_version": "4.0",
        "attention_gap_basis": "subtitle_timestamp_proxy" if tipe == "harp" else None,
        "start": round(start, 3),
        "end": round(end, 3),
        "segmen": segmen,
        "skor_harp": round(min(10.0, skor_harp), 1),
        "loop": loop,
        "alasan_gugur": " | ".join(dict.fromkeys(reasons)) if reasons else None,
        "harp_eligible": eligible,
        # Backwards-compatible fields consumed by the existing quality gate,
        # verifier, renderer and reporting pipeline.
        "category": "HOOK",
        "start_seconds": round(start, 3),
        "end_seconds": round(end, 3),
        "duration_seconds": duration,
        "rule_score": round(min(10.0, skor_harp) * 10, 1),
        "average_score": round(min(10.0, skor_harp) * 10, 1),
        "evidence": evidence,
        "reveal_position_ratio": round(reveal_position, 4) if reveal_position is not None else None,
        "attention_max_gap_seconds": None,
    }
    if emotion is not None:
        result["emosi"] = emotion
    return result


def _attention_window(
    segments: list[dict[str, Any]], start: float, end: float
) -> tuple[str, list[dict[str, Any]], bool, float | None]:
    selected = [
        item for item in segments
        if float(item["start"]) >= start - 0.001
        and float(item["start"]) < end
        and float(item["end"]) <= end + 0.001
        and float(item["end"]) > start
        and str(item.get("text", "")).strip()
    ]
    selected.sort(key=lambda item: (float(item["start"]), float(item["end"])))
    if not selected:
        return "", [], False, None
    previous_end = start
    continuous = True
    max_gap = 0.0
    for item in selected:
        gap = max(0.0, float(item["start"]) - previous_end)
        max_gap = max(max_gap, gap)
        if gap > MAX_ATTENTION_GAP_SECONDS + 0.001:
            continuous = False
        previous_end = max(previous_end, float(item["end"]))
    trailing_gap = max(0.0, end - previous_end)
    max_gap = max(max_gap, trailing_gap)
    if trailing_gap > MAX_ATTENTION_GAP_SECONDS + 0.001:
        continuous = False
    return " ".join(str(item["text"]).strip() for item in selected), selected, continuous, round(max_gap, 3)


def _moment_candidates(
    segments: list[dict[str, Any]],
    source_duration: float,
    scorer: StageScorer,
) -> list[dict[str, Any]]:
    moments = []
    for index, segment in enumerate(segments):
        text = str(segment.get("text", "")).strip()
        if not text or not _EMOTION.search(text):
            continue
        start, moment_end = float(segment["start"]), float(segment["end"])
        hook_raw, _, _ = scorer(text, "HOOK")
        emotion_hits = len(_EMOTION.findall(text))
        hook_score = max(
            _score_10(hook_raw, text, "HOOK"),
            min(10.0, 4.5 + emotion_hits * 1.5 + (1.0 if "!" in text else 0.0)),
        )
        emotion_score = min(
            10.0, 5.0 + emotion_hits * 1.5 + (1.0 if "!" in text else 0.0)
        )
        possible_ends = [
            float(item["end"]) for item in segments[index:]
            if MIN_CLIP_SECONDS <= float(item["end"]) - start <= MAX_CLIP_SECONDS
            and _SENTENCE_END.search(str(item.get("text", "")).strip())
        ]
        end = min(possible_ends) if possible_ends else moment_end + PAYOFF_BREATH_SECONDS
        reasons = []
        if hook_score < MIN_STAGE_SCORE:
            reasons.append("hook_score_below_6")
        if moment_end - start > MAX_HOOK_SECONDS:
            reasons.append("moment_hook_exceeds_3_seconds")
        if not _SENTENCE_END.search(text):
            reasons.append("moment_not_at_sentence_boundary")
        if emotion_score < MIN_STAGE_SCORE:
            reasons.append("emotion_score_below_6")
        if not MIN_CLIP_SECONDS <= end - start <= MAX_CLIP_SECONDS:
            reasons.append("moment_duration_outside_25_60_seconds")
        if end > source_duration:
            reasons.append("moment_exceeds_source_duration")
        empty = {"start": None, "end": None, "teks": "", "skor": 0}
        segmen = {
            "hook": {
                "start": round(start, 3), "end": round(moment_end, 3),
                "teks": text, "skor": hook_score,
                "sentence_boundary": bool(_SENTENCE_END.search(text)),
            },
            "attention": empty,
            "reveal": empty,
            "payoff": empty,
        }
        moments.append(_candidate(
            "moment", start, end, segmen, (hook_score + emotion_score) / 2,
            False, reasons, text, emotion={
                "start": round(start, 3), "end": round(moment_end, 3),
                "teks": text, "skor": round(emotion_score, 1),
            },
        ))
    return moments


def analyze_structured_candidates(
    segments: list[dict[str, Any]],
    scorer: StageScorer,
    source_duration: float | None = None,
) -> list[dict[str, Any]]:
    """Create every structurally assessable HARP/moment candidate, including rejects."""
    if not segments:
        return []
    ordered = sorted(segments, key=lambda item: (float(item["start"]), float(item["end"])))
    source_duration = (
        float(source_duration) if source_duration is not None
        else max(float(item["end"]) for item in ordered)
    )
    hooks = [
        item for segment in ordered
        if (item := _stage(segment, "HOOK", scorer)) is not None
        and 0 < item["end"] - item["start"] <= MAX_HOOK_SECONDS
    ]
    reveals = [
        item for segment in ordered
        if (item := _stage(segment, "REVEAL", scorer)) is not None
    ]
    payoffs = [
        item for segment in ordered
        if (item := _stage(segment, "PAYOFF", scorer)) is not None
    ]

    candidates: list[dict[str, Any]] = []

    def attention_for(hook: dict[str, Any], reveal_start: float):
        text, selected, continuous, max_gap = _attention_window(
            ordered, hook["end"], reveal_start
        )
        if not text:
            score = 0.0
        else:
            raw, _, _ = scorer(text, "ATTENTION")
            score = _score_10(raw, text, "ATTENTION")
        return text, selected, continuous, max_gap, score

    def add_incomplete(
        hook: dict[str, Any],
        reveal: dict[str, Any] | None,
        attention_text: str,
        continuous: bool,
        max_gap: float | None,
        attention_score: float,
        missing_reason: str,
    ) -> None:
        reasons = [missing_reason]
        if hook["skor"] < MIN_STAGE_SCORE:
            reasons.append("hook_score_below_6")
        if not hook["sentence_boundary"]:
            reasons.append("hook_not_at_sentence_boundary")
        if attention_score < MIN_STAGE_SCORE:
            reasons.append("attention_score_below_6")
        if not continuous or max_gap is None or max_gap > MAX_ATTENTION_GAP_SECONDS:
            reasons.append("attention_dead_gap_over_2_seconds")
        if reveal is not None and not reveal["sentence_boundary"]:
            reasons.append("reveal_not_at_sentence_boundary")
        if reveal is None:
            clip_end = hook["end"] + PAYOFF_BREATH_SECONDS
            reveal_position = None
            reveal_json = {"start": None, "end": None, "teks": "", "skor": 0,
                           "sentence_boundary": False}
            reveal_score = 0.0
        else:
            clip_end = reveal["end"] + PAYOFF_BREATH_SECONDS
            reveal_position = (
                (reveal["start"] - hook["start"]) / (clip_end - hook["start"])
                if clip_end > hook["start"] else 0.0
            )
            if not 0.40 <= reveal_position <= 0.75:
                reasons.append("reveal_outside_40_75_percent")
            reveal_json = _stage_json(reveal)
            reveal_score = reveal["skor"]
        reasons.append("missing_payoff_segment")
        if not MIN_CLIP_SECONDS <= clip_end - hook["start"] <= MAX_CLIP_SECONDS:
            reasons.append("duration_outside_25_60_seconds")
        empty = {"start": None, "end": None, "teks": "", "skor": 0,
                 "sentence_boundary": False}
        segmen = {
            "hook": _stage_json(hook),
            "attention": {
                "start": round(hook["end"], 3),
                "end": round(reveal["start"], 3) if reveal is not None else round(source_duration, 3),
                "teks": attention_text,
                "skor": attention_score,
            },
            "reveal": reveal_json,
            "payoff": empty,
        }
        evidence = " ".join(
            item for item in (hook["text"], attention_text, reveal["text"] if reveal else "")
            if item
        )
        score = (
            hook["skor"] * 0.35
            + reveal_score * 0.20
            + attention_score * 0.15
        )
        candidate = _candidate(
            "harp", hook["start"], clip_end, segmen, score, False,
            reasons, evidence, reveal_position,
        )
        candidate["attention_max_gap_seconds"] = max_gap
        candidates.append(candidate)

    for hook in hooks:
        following_reveals = [
            reveal for reveal in reveals if reveal["start"] > hook["end"]
        ]
        if not following_reveals:
            attention = attention_for(hook, source_duration)
            add_incomplete(hook, None, attention[0], attention[2], attention[3],
                           attention[4], "missing_reveal_segment")
            continue

        for reveal in following_reveals:
            attention_text, attention_segments, continuous, max_attention_gap, attention_score = (
                attention_for(hook, reveal["start"])
            )
            payoffs_after = [
                payoff for payoff in payoffs if payoff["start"] >= reveal["end"]
            ]
            if not payoffs_after:
                add_incomplete(
                    hook, reveal, attention_text, continuous, max_attention_gap,
                    attention_score, "missing_payoff_segment",
                )
                continue

            for payoff in payoffs_after:
                clip_end = payoff["end"] + PAYOFF_BREATH_SECONDS
                duration = clip_end - hook["start"]
                reveal_position = (
                    (reveal["start"] - hook["start"]) / duration if duration > 0 else 0
                )
                reasons = []
                if hook["skor"] < MIN_STAGE_SCORE:
                    reasons.append("hook_score_below_6")
                if not hook["sentence_boundary"]:
                    reasons.append("hook_not_at_sentence_boundary")
                if attention_score < MIN_STAGE_SCORE:
                    reasons.append("attention_score_below_6")
                if not continuous or max_attention_gap is None or max_attention_gap > MAX_ATTENTION_GAP_SECONDS:
                    reasons.append("attention_dead_gap_over_2_seconds")
                if not reveal["sentence_boundary"]:
                    reasons.append("reveal_not_at_sentence_boundary")
                if not 0.40 <= reveal_position <= 0.75:
                    reasons.append("reveal_outside_40_75_percent")
                if payoff["skor"] < MIN_STAGE_SCORE:
                    reasons.append("payoff_score_below_6")
                if not payoff["sentence_boundary"]:
                    reasons.append("payoff_not_at_sentence_boundary")
                if not MIN_CLIP_SECONDS <= duration <= MAX_CLIP_SECONDS:
                    reasons.append("duration_outside_25_60_seconds")
                if payoff["end"] > source_duration:
                    reasons.append("payoff_outside_source_bounds")
                loop = _loop_connected(hook["text"], payoff["text"])
                score = (
                    hook["skor"] * 0.35
                    + payoff["skor"] * 0.30
                    + reveal["skor"] * 0.20
                    + attention_score * 0.15
                    + (0.5 if loop else 0.0)
                )
                segmen = {
                    "hook": _stage_json(hook),
                    "attention": {
                        "start": round(hook["end"], 3),
                        "end": round(reveal["start"], 3),
                        "teks": attention_text,
                        "skor": attention_score,
                    },
                    "reveal": _stage_json(reveal),
                    "payoff": _stage_json(payoff),
                }
                evidence = " ".join((
                    hook["text"], attention_text, reveal["text"], payoff["text"]
                )).strip()
                candidate = _candidate(
                    "harp", hook["start"], clip_end, segmen, score, loop,
                    reasons, evidence, reveal_position,
                )
                candidate["attention_max_gap_seconds"] = max_attention_gap
                candidates.append(candidate)

    # Standalone emotional/funny/reaction moments are retained unless they
    # already sit inside an eligible HARP story. A merely later reveal anchor
    # elsewhere in the source does not erase an unrelated moment.
    for moment in _moment_candidates(ordered, source_duration, scorer):
        moment_start = moment["start"]
        covered_by_harp = any(
            item["tipe"] == "harp"
            and item["harp_eligible"]
            and item["start"] <= moment_start <= item["end"]
            for item in candidates
        )
        if not covered_by_harp:
            candidates.append(moment)

    candidates.sort(key=lambda item: (
        item["start"], item["end"], item["tipe"], -item["skor_harp"]
    ))
    return candidates
