#!/usr/bin/env python3

import re
from pathlib import Path


TIMESTAMP_PATTERN = re.compile(
    r"(\d{2}):(\d{2}):(\d{2}),(\d{3})"
)


def timestamp_to_seconds(value):
    match = TIMESTAMP_PATTERN.fullmatch(value.strip())

    if not match:
        raise ValueError(f"Timestamp tidak valid: {value}")

    hours, minutes, seconds, milliseconds = map(
        int, match.groups()
    )

    if minutes >= 60 or seconds >= 60:
        raise ValueError(f"Timestamp di luar batas: {value}")

    return (
        hours * 3600
        + minutes * 60
        + seconds
        + milliseconds / 1000
    )


def parse_srt(srt_path):
    content = Path(srt_path).read_text(encoding="utf-8-sig")
    blocks = re.split(r"\n\s*\n", content.strip())

    segments = []

    for block in blocks:
        lines = block.strip().splitlines()

        if len(lines) < 3:
            continue

        if not lines[0].strip().isdigit():
            continue

        timing = re.match(
            r"(.+?)\s*-->\s*(.+)",
            lines[1].strip()
        )

        if not timing:
            continue

        start = timestamp_to_seconds(timing.group(1))
        end = timestamp_to_seconds(timing.group(2))

        if end <= start:
            raise ValueError(
                f"Durasi subtitle tidak valid: {lines[0]}"
            )

        text = " ".join(
            line.strip() for line in lines[2:]
        ).strip()

        if not text:
            continue

        segments.append({
            "index": int(lines[0]),
            "start": round(start, 3),
            "end": round(end, 3),
            "duration": round(end - start, 3),
            "text": text
        })

    return segments
