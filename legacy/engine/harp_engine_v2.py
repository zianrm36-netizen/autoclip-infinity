
import re
import json
from pathlib import Path

BASE = Path.home() / "storage/shared/AUTOCLIP"
SRT_FILE = BASE / "TRANSCRIPT/FINAL/FULL_VIDEO_CLEAN.srt"
OUTPUT_FILE = BASE / "OUTPUT/HARP_CANDIDATES_V2.json"

DURATIONS = [20, 30, 40, 45, 60]
MIN_GAP = 45
MAX_CANDIDATES = 10

KEYWORDS = {
    "HOOK": [
        "ternyata", "ternyata", "gak nyangka", "nggak nyangka",
        "yap", "nah", "kenapa", "bagaimana", "serius",
        "percaya", "pertama"
    ],
    "ATTENTION": [
        "masalah", "tapi", "namun", "karena", "proses",
        "ternyata", "sulit", "susah", "cepat", "rahasia",
        "menarik", "unik"
    ],
    "REVEAL": [
        "caranya", "hasilnya", "prosesnya", "ternyata",
        "pakai", "menggunakan", "jadi", "akhirnya",
        "lihat", "begini"
    ],
    "PAYOFF": [
        "hasil", "berhasil", "selesai", "akhirnya",
        "bagus", "rapi", "mantap", "terlihat",
        "kesimpulan", "worth it"
    ]
}

PROBLEM_WORDS = [
    "rusak", "lecet", "kusam", "susah", "masalah",
    "mahal", "lama", "sulit", "jelek"
]

RESULT_WORDS = [
    "hasil", "selesai", "berhasil", "rapi",
    "bagus", "baru", "cepat", "mantap"
]


def to_seconds(value):
    h, m, s = value.split(":")
    sec, ms = s.split(",")
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000


def read_srt(path):
    content = path.read_text(encoding="utf-8", errors="ignore")
    pattern = re.compile(
        r"(\d+)\s*\n"
        r"(\d{2}:\d{2}:\d{2},\d{3}) --> "
        r"(\d{2}:\d{2}:\d{2},\d{3})\s*\n"
        r"(.*?)(?=\n\s*\n|\Z)",
        re.S
    )

    subtitles = []

    for match in pattern.finditer(content):
        start = to_seconds(match.group(2))
        end = to_seconds(match.group(3))
        text = " ".join(match.group(4).split()).strip()

        if not text or text.startswith("["):
            continue

        subtitles.append({
            "start": start,
            "end": end,
            "text": text
        })

    return subtitles


def score_window(subtitles, start, duration):
    end = start + duration

    lines = [
        item for item in subtitles
        if item["end"] > start and item["start"] < end
    ]

    text = " ".join(item["text"] for item in lines).lower()
    words = text.split()

    labels = []
    score = 0

    for label, keywords in KEYWORDS.items():
        hits = sum(text.count(word) for word in set(keywords))
        if hits:
            labels.append(label)
            score += min(hits * 2, 6)

    if "?" in text:
        score += 2

    problem_hits = sum(text.count(word) for word in PROBLEM_WORDS)
    result_hits = sum(text.count(word) for word in RESULT_WORDS)

    score += min(problem_hits, 3)
    score += min(result_hits, 3)

    if len(words) >= 35:
        score += 2

    if len(words) >= 60:
        score += 2

    if len(words) < 15:
        score -= 3

    return {
        "start": round(start, 2),
        "end": round(end, 2),
        "duration": duration,
        "score": score,
        "labels": labels,
        "word_count": len(words),
        "preview": text[:350]
    }


def main():
    if not SRT_FILE.exists():
        print("ERROR: File FULL_VIDEO.srt tidak ditemukan.")
        return

    subtitles = read_srt(SRT_FILE)

    if not subtitles:
        print("ERROR: Subtitle kosong atau format SRT tidak terbaca.")
        return

    total_duration = max(item["end"] for item in subtitles)
    candidates = []

    for duration in DURATIONS:
        start = 0

        while start + duration <= total_duration:
            result = score_window(subtitles, start, duration)

            if result["score"] > 0:
                candidates.append(result)

            start += 5

    candidates.sort(
        key=lambda item: (
            item["score"],
            len(item["labels"]),
            item["word_count"]
        ),
        reverse=True
    )

    selected = []

    for candidate in candidates:
        overlaps = any(
            abs(candidate["start"] - item["start"]) < MIN_GAP
            for item in selected
        )

        if not overlaps:
            selected.append(candidate)

        if len(selected) >= MAX_CANDIDATES:
            break

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(
        json.dumps(selected, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print("\nHARP ENGINE V2 SELESAI!")
    print("Total subtitle:", len(subtitles))
    print("Durasi video:", round(total_duration, 2), "detik")
    print("Total kandidat:", len(selected))
    print("\nDAFTAR KANDIDAT:")

    for index, item in enumerate(selected, 1):
        print(
            f"\n{index}. {item['start']} - {item['end']} "
            f"| Durasi {item['duration']}s"
        )
        print("Score:", item["score"])
        print("HARP:", ", ".join(item["labels"]))
        print("Preview:", item["preview"][:180])

    print("\nFile tersimpan:", OUTPUT_FILE)


if __name__ == "__main__":
    main()
