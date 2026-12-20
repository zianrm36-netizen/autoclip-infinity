
import re
from pathlib import Path

BASE = Path.home() / "storage/shared/AUTOCLIP/TRANSCRIPT/FINAL"
SOURCE = BASE / "FULL_VIDEO_CLEAN.srt"
OUTPUT = BASE / "FULL_VIDEO_SPLIT.srt"

MAX_WORDS = 7

def to_ms(t):
    h, m, rest = t.split(":")
    s, ms = rest.split(",")
    return (int(h)*3600 + int(m)*60 + int(s))*1000 + int(ms)

def to_time(ms):
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

content = SOURCE.read_text(encoding="utf-8-sig")
blocks = re.split(r"\n\s*\n", content.strip())

output = []
counter = 1
last_end = 0

for block in blocks:
    lines = block.strip().splitlines()
    time_line = next((x.strip() for x in lines if "-->" in x), None)

    if not time_line:
        continue

    match = re.match(
        r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*"
        r"(\d{2}:\d{2}:\d{2},\d{3})",
        time_line
    )
    if not match:
        continue

    start, end = map(to_ms, match.groups())
    text = " ".join(
        x.strip() for x in lines
        if x.strip() != time_line and not x.strip().isdigit()
    ).strip()

    if not text or end <= start:
        continue

    words = text.split()
    chunks = [
        words[i:i + MAX_WORDS]
        for i in range(0, len(words), MAX_WORDS)
    ]

    duration = end - start
    total_words = len(words)
    elapsed_words = 0

    for index, chunk in enumerate(chunks):
        chunk_words = len(chunk)
        part_start = start + round(duration * elapsed_words / total_words)
        elapsed_words += chunk_words

        if index == len(chunks) - 1:
            part_end = end
        else:
            part_end = start + round(duration * elapsed_words / total_words)

        part_start = max(part_start, last_end)
        part_end = max(part_end, part_start)

        if part_end > part_start:
            output.append(
                f"{counter}\n"
                f"{to_time(part_start)} --> {to_time(part_end)}\n"
                f"{' '.join(chunk)}"
            )
            counter += 1
            last_end = part_end

OUTPUT.write_text("\n\n".join(output) + "\n", encoding="utf-8")

print("SPLIT SUBTITLE SELESAI!")
print("Total potongan:", len(output))
print("File:", OUTPUT)
