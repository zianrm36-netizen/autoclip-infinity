
import re
from pathlib import Path

BASE = Path.home() / "storage/shared/AUTOCLIP/TRANSCRIPT/FINAL"
SOURCE = BASE / "FULL_VIDEO_ONLINE.srt"
OUTPUT = BASE / "FULL_VIDEO_CLEAN.srt"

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

cues = []
for block in blocks:
    lines = block.strip().splitlines()
    time_line = next(
        (line.strip() for line in lines
         if "-->" in line), None
    )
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
        line.strip() for line in lines
        if line.strip() != time_line
        and not line.strip().isdigit()
    ).strip()

    if not text or "Transcribed by UniScribe" in text:
        continue
    if end <= start:
        continue

    cues.append([start, end, text])

# Rapikan pecahan subtitle [musik]
merged = []
for cue in cues:
    if merged and merged[-1][2] == "[" and cue[2] == "musik]":
        merged[-1][1] = cue[1]
        merged[-1][2] = "[musik]"
    else:
        merged.append(cue)

# Perbaiki subtitle yang waktunya bertumpuk
for i in range(len(merged) - 1):
    if merged[i][1] > merged[i + 1][0]:
        merged[i][1] = merged[i + 1][0]

merged = [c for c in merged if c[1] > c[0]]

result = []
for i, (start, end, text) in enumerate(merged, 1):
    result.append(
        f"{i}\n{to_time(start)} --> {to_time(end)}\n{text}"
    )

OUTPUT.write_text("\n\n".join(result) + "\n", encoding="utf-8")

print("SUBTITLE CLEANER SELESAI!")
print("Subtitle awal:", len(cues))
print("Subtitle bersih:", len(merged))
print("File:", OUTPUT)
