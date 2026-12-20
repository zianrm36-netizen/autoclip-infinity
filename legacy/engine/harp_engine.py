import os
import re
import json

BASE = os.path.expanduser("~/storage/shared/AUTOCLIP")
SRT = BASE + "/TRANSCRIPT/FINAL/FULL_VIDEO.srt"
OUTPUT = BASE + "/OUTPUT"
os.makedirs(OUTPUT, exist_ok=True)

def to_seconds(t):
    h, m, s = t.replace(",", ".").split(":")
    return int(h)*3600 + int(m)*60 + float(s)

def read_srt(path):
    with open(path, encoding="utf-8") as f:
        data = f.read()

    blocks = re.split(r"\n\s*\n", data.strip())
    entries = []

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

        text = " ".join(lines[2:]).strip()
        if not text or text.startswith("["):
            continue

        entries.append({
            "start": to_seconds(match.group(1)),
            "end": to_seconds(match.group(2)),
            "text": text
        })

    return entries

HOOK = [
    "kalian ga salah dengar", "kalian gak salah dengar",
    "ternyata", "gak nyangka", "tidak menyangka",
    "masalahnya", "bayangin", "cuma", "hanya"
]

ATTENTION = [
    "nah", "tapi", "sebab", "karena", "kenapa",
    "yang bikin seru", "rencananya", "masalahnya"
]

REVEAL = [
    "hasilnya", "ternyata", "caranya", "pakai",
    "menggunakan", "proses", "seperti ini", "begini"
]

PAYOFF = [
    "akhirnya", "berhasil", "jadi lebih", "selesai",
    "terbukti", "kesimpulannya", "gimana hasilnya"
]

def score_text(text):
    t = text.lower()
    score = 0
    labels = []

    groups = [
        ("HOOK", HOOK, 4),
        ("ATTENTION", ATTENTION, 2),
        ("REVEAL", REVEAL, 3),
        ("PAYOFF", PAYOFF, 4)
    ]

    for label, words, points in groups:
        if any(w in t for w in words):
            score += points
            labels.append(label)

    if "?" in t:
        score += 2

    if len(t.split()) >= 8:
        score += 1

    return score, labels

def main():
    if not os.path.exists(SRT):
        print("Subtitle tidak ditemukan!")
        return

    entries = read_srt(SRT)
    candidates = []

    for i, item in enumerate(entries):
        start = item["start"]
        end = start + 45

        related = [
            x for x in entries
            if x["start"] >= start and x["start"] <= end
        ]

        text = " ".join(x["text"] for x in related)
        score, labels = score_text(text)

        if score >= 5 and end <= entries[-1]["end"]:
            candidates.append({
                "start": round(start, 2),
                "end": round(end, 2),
                "duration": 45,
                "score": score,
                "harp": labels,
                "text": text
            })

    candidates.sort(key=lambda x: x["score"], reverse=True)

    selected = []
    for item in candidates:
        overlap = any(
            abs(item["start"] - old["start"]) < 30
            for old in selected
        )
        if not overlap:
            selected.append(item)
        if len(selected) == 10:
            break

    path = OUTPUT + "/HARP_CANDIDATES.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(selected, f, ensure_ascii=False, indent=2)

    print("ANALISIS SELESAI!")
    print("Total subtitle:", len(entries))
    print("Kandidat terpilih:", len(selected))
    print("Hasil:", path)

    for i, item in enumerate(selected, 1):
        print(
            f"{i}. {item['start']}s - {item['end']}s | "
            f"Skor {item['score']} | {', '.join(item['harp'])}"
        )
        print(item["text"][:180])
        print()

if __name__ == "__main__":
    main()
