import os
import json
import subprocess
import re

BASE = os.path.expanduser("~/storage/shared/AUTOCLIP")
INPUT = BASE + "/INPUT"
OUTPUT = BASE + "/OUTPUT/FINAL"
CANDIDATES = BASE + "/OUTPUT/HARP_CANDIDATES.json"
SRT = BASE + "/TRANSCRIPT/FINAL/FULL_VIDEO.srt"

os.makedirs(OUTPUT, exist_ok=True)

videos = []
for ext in ("*.mov", "*.mp4", "*.mkv"):
    import glob
    videos += glob.glob(INPUT + "/" + ext)

if not videos:
    raise SystemExit("Video tidak ditemukan!")

video = sorted(videos)[0]

with open(CANDIDATES, encoding="utf-8") as f:
    candidates = json.load(f)

with open(SRT, encoding="utf-8") as f:
    subtitle = f.read()

def seconds_to_srt(value):
    ms = round(value * 1000)
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def extract_subtitles(start, end, path):
    blocks = re.split(r"\n\s*\n", subtitle.strip())
    output = []
    counter = 1

    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3:
            continue

        match = re.match(
            r"(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})",
            lines[1]
        )
        if not match:
            continue

        def parse(t):
            h, m, s = t.replace(",", ".").split(":")
            return int(h)*3600 + int(m)*60 + float(s)

        a = parse(match.group(1))
        b = parse(match.group(2))

        if b <= start or a >= end:
            continue

        a = max(a, start) - start
        b = min(b, end) - start

        output.append(
            f"{counter}\n{seconds_to_srt(a)} --> {seconds_to_srt(b)}\n"
            + "\n".join(lines[2:])
        )
        counter += 1

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(output) + "\n")

selected = sorted(
    candidates,
    key=lambda x: x["score"],
    reverse=True
)[:5]

for i, item in enumerate(selected, 1):
    start = item["start"]
    end = item["end"]
    duration = end - start

    name = f"CLIP_{i:02}"
    srt_path = OUTPUT + "/" + name + ".srt"
    mp4_path = OUTPUT + "/" + name + ".mp4"

    extract_subtitles(start, end, srt_path)

    escaped_srt = (
        srt_path.replace("\\", "/")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )

    vf = (
        "scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,"
        f"subtitles='{escaped_srt}':"
        "force_style='FontName=Arial,FontSize=18,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=1,"
        "Alignment=2,MarginV=55'"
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
        mp4_path
    ]

    print(f"Membuat {name}...")
    result = subprocess.run(command)

    if result.returncode == 0:
        print("BERHASIL:", mp4_path)
    else:
        print("GAGAL:", name)

print("RENDER SELESAI!")
