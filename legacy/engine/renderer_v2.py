
import json
import glob
import re
import subprocess
import textwrap
from pathlib import Path

BASE = Path.home() / "storage/shared/AUTOCLIP"
INPUT = BASE / "INPUT"
OUTPUT = BASE / "OUTPUT/FINAL"
CANDIDATES = BASE / "OUTPUT/HARP_CANDIDATES_V2.json"
SRT = BASE / "TRANSCRIPT/FINAL/FULL_VIDEO_CLEAN.srt"

OUTPUT.mkdir(parents=True, exist_ok=True)

videos = []
for ext in ("*.mov", "*.mp4", "*.mkv"):
    videos.extend(glob.glob(str(INPUT / ext)))

if not videos:
    raise SystemExit("ERROR: Video sumber tidak ditemukan!")

video = sorted(videos)[0]

for path in (CANDIDATES, SRT):
    if not path.exists():
        raise SystemExit(f"ERROR: File tidak ditemukan: {path}")

with open(CANDIDATES, encoding="utf-8") as f:
    candidates = json.load(f)

subtitle = SRT.read_text(encoding="utf-8-sig")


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

        time_index = next(
            (i for i, line in enumerate(lines) if "-->" in line),
            None
        )
        if time_index is None:
            continue

        match = re.search(
            r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*"
            r"(\d{2}:\d{2}:\d{2},\d{3})",
            lines[time_index]
        )
        if not match:
            continue

        a, b = map(to_seconds, match.groups())

        if b <= start or a >= end:
            continue

        clip_start = max(a, start) - start
        clip_end = min(b, end) - start

        text = " ".join(lines[time_index + 1:])
        text = re.sub(r"\s+", " ", text).strip()

        if not text or clip_end <= clip_start:
            continue

        wrapped = textwrap.wrap(
            text,
            width=34,
            break_long_words=False,
            break_on_hyphens=False
        )

        # Pertahankan timestamp asli.
        # Tidak membagi durasi berdasarkan jumlah baris.
        formatted = "\n".join(
            "\n".join(wrapped[i:i + 2])
            for i in range(0, len(wrapped), 2)
        )

        output.append(
            f"{counter}\n"
            f"{seconds_to_srt(clip_start)} --> "
            f"{seconds_to_srt(clip_end)}\n"
            f"{formatted}"
        )
        counter += 1

    Path(path).write_text(
        "\n\n".join(output) + "\n",
        encoding="utf-8"
    )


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
    raise SystemExit("ERROR: Tidak ada kandidat valid!")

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
        "force_style='FontName=Arial,FontSize=16,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=1,"
        "Alignment=2,MarginV=45'"
    )

    command = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", video,
        "-t", str(duration),
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "24",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(mp4_path)
    ]

    print(f"\nMembuat {name}: {start:.2f}s - {end:.2f}s")

    result = subprocess.run(command)

    if result.returncode == 0:
        print("BERHASIL:", mp4_path)
    else:
        print("GAGAL:", name)

print("\nHARP RENDERER V2 SELESAI!")
print("Lokasi:", OUTPUT)

