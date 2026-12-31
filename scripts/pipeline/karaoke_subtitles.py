"""Build clip-local, one-word-at-a-time karaoke ASS subtitles."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

WORD_RE = re.compile(r"\\S+")
SAFE_TEXT_WIDTH = 640
MAX_GROUP_WORDS = 3
FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
)


def _clean(text: str) -> str:
    return re.sub(r"\\s+", " ", text.replace("\\u200b", "")).strip()


def words_from_whisper(segments: Iterable) -> tuple[list[dict], list[dict]]:
    """Return Whisper cues and genuine word-level timestamps only."""
    cues: list[dict] = []
    words: list[dict] = []
    for segment in segments:
        text = _clean(segment.text)
        if not text:
            continue
        cues.append({"start": float(segment.start), "end": float(segment.end), "text": text})
        for item in list(getattr(segment, "words", None) or []):
            token = _clean(item.word)
            if token:
                words.append({"start": float(item.start), "end": float(item.end), "text": token})
    return cues, words


def words_from_json3(path: Path) -> tuple[list[dict], list[dict]]:
    """Parse YouTube json3 captions for moment selection only."""
    import json

    data = json.loads(path.read_text(encoding="utf-8-sig"))
    cues: list[dict] = []
    previous_tokens: list[str] = []
    for event in data.get("events", []):
        segs = event.get("segs") or []
        raw = _clean("".join(str(s.get("utf8", "")) for s in segs))
        if not raw:
            continue
        tokens = raw.split()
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
        previous_tokens = raw.split()
    return cues, []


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
    path.write_text("\\n".join(lines), encoding="utf-8")


def _font_size(text: str) -> int:
    """Shrink bold text until measured width fits the 640px safe area."""
    from PIL import ImageFont

    font_path = next((p for p in FONT_PATHS if Path(p).is_file()), None)
    if font_path is None:
        raise FileNotFoundError("No supported bold font found for karaoke sizing")
    for size in range(54, 19, -1):
        if ImageFont.truetype(font_path, size=size).getlength(text) <= SAFE_TEXT_WIDTH:
            return size
    return 20


def write_ass(words: list[dict], path: Path) -> None:
    header = """[Script Info]
Title: AUTOCLIP Clip-local Whisper Karaoke
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: 720
PlayResY: 1280

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,DejaVu Sans,54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,1,2,40,40,460,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def ass_time(seconds: float) -> str:
        cs = max(0, round(seconds * 100))
        h, cs = divmod(cs, 360000)
        m, cs = divmod(cs, 6000)
        s, cs = divmod(cs, 100)
        return f"{h}:{m:02}:{s:02}.{cs:02}"

    clean_words = sorted(
        (dict(w) for w in words if _clean(str(w.get("text", "")))),
        key=lambda w: (float(w["start"]), float(w["end"])),
    )
    events: list[str] = []
    previous_event_end = 0.0
    for offset in range(0, len(clean_words), MAX_GROUP_WORDS):
        group = clean_words[offset:offset + MAX_GROUP_WORDS]
        if not group:
            continue
        tokens = [_clean(str(w["text"])).upper().replace("{", "(").replace("}", ")")
                  for w in group]
        size = _font_size(" ".join(tokens))
        group_start = max(0.0, float(group[0]["start"]))
        group_end = max(group_start + 0.04, float(group[-1]["end"]))
        cursor = max(group_start, previous_event_end)
        for active_index, word in enumerate(group):
            start = max(cursor, group_start, float(word["start"]))
            end = max(start + 0.04, float(word["end"]))
            if active_index + 1 < len(group):
                next_start = max(start + 0.04, float(group[active_index + 1]["start"]))
                end = min(end, next_start)
            if end <= start:
                continue
            cursor = end
            previous_event_end = end
            rendered = []
            for index, token in enumerate(tokens):
                color = "&H0076E600&" if index == active_index else "&H00FFFFFF&"
                rendered.append(f"{{\\c{color}}}{token}{{\\c&H00FFFFFF&}}")
            text = f"{{\\fs{size}\\an2\\pos(360,820)}}{' '.join(rendered)}"
            events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Karaoke,,0,0,0,,{text}")
    path.write_text(header + "\\n".join(events) + "\\n", encoding="utf-8")
