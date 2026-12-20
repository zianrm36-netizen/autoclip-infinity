
import os
import json
import glob
import re
import subprocess
from pathlib import Path

BASE = Path.home() / "storage/shared/AUTOCLIP"
INPUT = BASE / "INPUT"
OUTPUT = BASE / "OUTPUT/FINAL"
CANDIDATES = BASE / "OUTPUT/HARP_CANDIDATES_V2.json"
SRT = BASE / "TRANSCRIPT/FINAL/FULL_VIDEO_CLEAN.srt"

OUTPUT.mkdir(parents=True, exist_ok=True)

# Cari video sumber
videos = []
for ext in ("*.mov", "*.mp4", "*.mkv"):
    videos.extend(glob.glob(str(INPUT / ext)))

if not videos:
    raise SystemExit("ERROR: Video sumber tidak ditemukan!")

video = sorted(videos)[0]

if not CANDIDATES.exists():
    raise SystemExit("ERROR: Kandidat V2 tidak ditemukan!")

if not SRT.exists():
    raise SystemExit("ERROR: FULL_VIDEO.srt tidak ditemukan!")

with open(CANDIDATES, encoding="utf-8") as f:
    candidates = json.load(f)

subtitle = SRT.read_text(encoding="utf-8", errors="ignore")


def to_seconds(value):
    h, m, s = value.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def seconds_to_srt(value):
    ms = max(0, round(value * 1000))
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def extract_subtitles(start, end, path):
    import textwrap

    blocks = re.split(r"\n\s*\n", subtitle.strip())
    output = []
    counter = 1

    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3:
            continue

        match = re.search(
            r"(\d{2}:\d{2}:\d{2},\d{3}) --> "
            r"(\d{2}:\d{2}:\d{2},\d{3})",
            lines[1]
        )

        if not match:
            continue

        a = to_seconds(match.group(1))
        b = to_seconds(match.group(2))

        if b <= start or a >= end:
            continue

        a = max(a, start) - start
        b = min(b, end) - start

        text = " ".join(lines[2:])
        text = re.sub(r"\s+", " ", text).strip()

        if not text or b <= a:
            continue

        wrapped = textwrap.wrap(
            text,
            width=32,
            break_long_words=False,
            break_on_hyphens=False
        )

        chunks = [
            "\n".join(wrapped[i:i+2])
            for i in range(0, len(wrapped), 2)
        ]

        duration = b - a
        total = len(chunks)

        for index, chunk in enumerate(chunks):
            cue_start = a + duration * index / total
            cue_end = a + duration * (index + 1) / total

            output.append(
                f"{counter}\n"
                f"{seconds_to_srt(cue_start)} --> "
                f"{seconds_to_srt(cue_end)}\n"
                f"{chunk}"
            )
            counter += 1

    Path(path).write_text(
        "\n\n".join(output) + "\n",
        encoding="utf-8"
    )



# Pilih kandidat terbaik dengan variasi waktu
candidates = sorted(
    candidates,
    key=lambda x: (
        x.get("score", 0),
        len(x.get("labels", [])),
        x.get("word_count", 0)
    ),
    reverse=True
)

selected = []
used_starts = []

for item in candidates:
    start = float(item["start"])
    end = float(item["end"])

    if end <= start:
        continue

    if any(abs(start - old) < 45 for old in used_starts):
        continue

    selected.append(item)
    used_starts.append(start)

    if len(selected) >= 5:
        break

if not selected:
    raise SystemExit("ERROR: Tidak ada kandidat yang valid!")

print("\nHARP RENDERER V2")
print("Video:", video)
print("Kandidat terpilih:", len(selected))

for i, item in enumerate(selected, 1):
    start = float(item["start"])
    end = float(item["end"])
    duration = end - start

    name = f"CLIP_V2_{i:02}"
    srt_path = OUTPUT / f"{name}.srt"
    mp4_path = OUTPUT / f"{name}.mp4"

    extract_subtitles(start, end, srt_path)

    escaped_srt = (
        str(srt_path)
        .replace("\\", "/")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )

    vf = (
        "scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,"
        f"subtitles='{escaped_srt}':"
        "force_style='FontName=Arial,FontSize=12,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=1,"
        "Alignment=2,MarginV=100'"
    )

    command = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", video,
        "-t", str(duration),
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "27",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(mp4_path)
    ]

    print(
        f"\nMembuat {name}: "
        f"{start:.2f}s - {end:.2f}s"
    )

    result = subprocess.run(command)

    if result.returncode == 0:
        print("BERHASIL:", mp4_path)
    else:
        print("GAGAL:", name)

print("\nRENDER V2 SELESAI!")
print("Lokasi:", OUTPUT)

