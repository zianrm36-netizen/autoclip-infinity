
import os
import subprocess
import glob

BASE = os.path.expanduser(
    "~/storage/shared/AUTOCLIP"
)

INPUT = os.path.join(BASE, "INPUT")
OUTPUT = os.path.join(BASE, "OUTPUT")

os.makedirs(OUTPUT, exist_ok=True)

videos = []

for ext in ["*.mp4", "*.mov", "*.mkv"]:
    videos.extend(glob.glob(os.path.join(INPUT, ext)))

if not videos:
    print("Tidak ada video di folder INPUT!")
    exit()

video = videos[0]
name = os.path.splitext(os.path.basename(video))[0]

result = os.path.join(OUTPUT, name + "_AUTOCLIP.mp4")

print("Memproses:", name)
print("Membuat video vertikal...")

command = [
    "ffmpeg", "-y",
    "-ss", "0",
    "-i", video,
    "-t", "30",
    "-vf",
    "scale=720:1280:force_original_aspect_ratio=increase,"
    "crop=720:1280",
    "-c:v", "libx264",
    "-preset", "ultrafast",
    "-crf", "28",
    "-c:a", "aac",
    "-b:a", "96k",
    "-movflags", "+faststart",
    result
]

process = subprocess.run(command)

if process.returncode == 0:
    print("BERHASIL!")
    print("Hasil:", result)
else:
    print("Gagal memproses video.")

