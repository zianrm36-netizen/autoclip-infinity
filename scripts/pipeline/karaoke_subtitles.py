"""Build readable word-synced karaoke ASS subtitles for vertical clips."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

WORD_RE = re.compile(r"\\S+")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200b", "")).strip()


def words_from_json3(path: Path) -> tuple[list[dict], list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    cues: list[dict] = []
    words: list[dict] = []
    previous_tokens: list[str] = []
    for event in data.get("events", []):
        segs = event.get("segs") or []
        raw = _clean("".join(str(s.get("utf8", "")) for s in segs))
        if not raw:
            continue
        tokens = raw.split()
        # YouTube auto-captions may repeat the tail of the previous rolling cue.
        overlap = 0
        for n in range(min(len(previous_tokens), len(tokens)), 0, -1):
            if [x.casefold() for x in previous_tokens[-n:]] == [x.casefold() for x in tokens[:n]]:
                overlap = n
                break
        tokens = tokens[overlap:]
        if not tokens:
            previous_tokens = raw.split()
            continue
        start = max(0.0, float(event.get("tStartMs", 0)) / 1000.0)
        end = start + max(0.08, float(event.get("dDurationMs", 0)) / 1000.0)
        cues.append({"start": start, "end": end, "text": " ".join(tokens)})

        # json3 supplies per-segment offsets; use them rather than timing the
        # whole caption as one block. Split multi-word segments evenly.
        timed_tokens = []
        for seg in segs:
            text = _clean(str(seg.get("utf8", "")))
            parts = text.split()
            if not parts:
                continue
            seg_start = start + max(0.0, float(seg.get("tOffsetMs", 0)) / 1000.0)
            timed_tokens.append((seg_start, parts))
        flattened = []
        has_offsets = len({round(item[0], 3) for item in timed_tokens}) > 1
        if has_offsets:
            for i, (seg_start, parts) in enumerate(timed_tokens):
                next_start = timed_tokens[i + 1][0] if i + 1 < len(timed_tokens) else end
                span = max(0.08, next_start - seg_start)
                step = span / len(parts)
                for j, token in enumerate(parts):
                    flattened.append({"start": seg_start + j * step,
                                      "end": seg_start + (j + 1) * step, "text": token})
        else:
            span = max(0.08, end - start)
            step = span / len(tokens)
            flattened = [
                {"start": start + i * step, "end": start + (i + 1) * step, "text": token}
                for i, token in enumerate(tokens)
            ]
        if overlap:
            flattened = flattened[overlap:]
        words.extend(flattened)
        previous_tokens = raw.split()
    return cues, words


def words_from_whisper(segments: Iterable) -> tuple[list[dict], list[dict]]:
    cues: list[dict] = []
    words: list[dict] = []
    for segment in segments:
        text = _clean(segment.text)
        if not text:
            continue
        cues.append({"start": float(segment.start), "end": float(segment.end), "text": text})
        timed = list(getattr(segment, "words", None) or [])
        if timed:
            for item in timed:
                token = _clean(item.word)
                if token:
                    words.append({"start": float(item.start), "end": float(item.end), "text": token})
        else:
            tokens = text.split()
            step = max(0.08, float(segment.end) - float(segment.start)) / max(1, len(tokens))
            for i, token in enumerate(tokens):
                words.append({"start": float(segment.start) + i * step,
                              "end": float(segment.start) + (i + 1) * step, "text": token})
    return cues, words


def words_from_srt(path: Path, parsed: Iterable) -> tuple[list[dict], list[dict]]:
    cues: list[dict] = []
    words: list[dict] = []
    for item in parsed:
        if isinstance(item, dict):
            start = float(item.get("start_seconds", item.get("start", 0)))
            end = float(item.get("end_seconds", item.get("end", start + 1)))
            text = _clean(str(item.get("text", item.get("content", ""))))
        else:
            start = float(getattr(item, "start_seconds", getattr(item, "start", 0)))
            end = float(getattr(item, "end_seconds", getattr(item, "end", start + 1)))
            text = _clean(str(getattr(item, "text", "")))
        if not text:
            continue
        cues.append({"start": start, "end": end, "text": text})
        tokens = text.split()
        step = max(0.08, end - start) / len(tokens)
        for i, token in enumerate(tokens):
            words.append({"start": start + i * step, "end": start + (i + 1) * step, "text": token})
    return cues, words


def write_srt(cues: list[dict], path: Path) -> None:
    def stamp(value: float) -> str:
        ms = max(0, round(value * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    lines: list[str] = []
    for i, cue in enumerate(cues, 1):
        lines.extend([str(i), f"{stamp(cue['start'])} --> {stamp(cue['end'])}", cue["text"], ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def write_ass(words: list[dict], path: Path) -> None:
    header = """[Script Info]
Title: AUTOCLIP Word Karaoke
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: 720
PlayResY: 1280

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,DejaVu Sans,54,&H00FFFFFF,&H0000E676,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,1,2,34,34,430,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    def ass_time(seconds: float) -> str:
        cs = max(0, round(seconds * 100))
        h, cs = divmod(cs, 360000)
        m, cs = divmod(cs, 6000)
        s, cs = divmod(cs, 100)
        return f"{h}:{m:02}:{s:02}.{cs:02}"
    events = []
    clean_words = sorted(
        (dict(w) for w in words if _clean(str(w.get("text", "")))),
        key=lambda w: (float(w["start"]), float(w["end"]))
    )
    previous_event_end = 0.0
    for offset in range(0, len(clean_words), 4):
        group = clean_words[offset:offset + 4]
        if not group:
            continue
        start = min(float(w["start"]) for w in group)
        end = max(float(w["end"]) for w in group)
        # Clamp overlapping source cues so ASS events never stack as two caption layers.
        if start < previous_event_end:
            shift = previous_event_end - start + 0.01
            for word in group:
                word["start"] = float(word["start"]) + shift
                word["end"] = float(word["end"]) + shift
            start += shift
            end += shift
        parts = []
        for word in group:
            token = _clean(str(word["text"])).upper()
            token = token.replace("{", "(").replace("}", ")")
            duration_cs = max(1, round(max(0.08, float(word["end"]) - float(word["start"])) * 100))
            parts.append(f"{{\\k{duration_cs}}}{token}")
        event_end = max(start + 0.08, end)
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(event_end)},Karaoke,,0,0,0,,{' '.join(parts)}")
        previous_event_end = event_end
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
