#!/usr/bin/env python3

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from srt_parser import parse_srt
from quality_gate import validate_candidates


HARP_RULES = {
    "HOOK": {
        "phrases": [
            "kalian gak salah denger",
            "akan menentukan",
            "kali ini kita bandingkan",
            "hari ini kita bandingkan",
            "review kali ini",
            "mana yang lebih bagus",
            "lebih bagus mana",
            "gue coba",
            "saya coba",
            "kita coba",
            "kurang dari satu minggu",
            "harus cepet dan effortless",
            "kenapa akhirnya",
            "sebelum dan sesudah",
            "lihat hasilnya",
            "gak nyangka",
            "kok bisa",
            "berapa lama",
            "ternyata",
            "tidak menyangka",
            "cuma dalam",
            "hanya dalam",
            "bisa gak",
            "bisakah",
            "hasilnya",
            "akhirnya",
            "kenapa bisa",
        ],
        "keywords": [
            "challenge", "tantangan", "rahasia",
            "review", "unboxing", "kamera", "produk", "motor", "mobil",
            "laptop", "smartphone", "gadget", "perbandingan", "vintage",
            "mustahil", "mengejutkan",
        ],
    },
    "ATTENTION": {
        "phrases": [
            "kondisi motornya",
            "apa perbedaan",
            "menentukan mana",
            "mana yang paling bisa menghasilkan",
            "mereka akan lihat hasil fotonya",
            "lebih bagus dibanding",
            "foto alam sih dia juara",
            "yang membedakan",
            "kelebihan dan kekurangan",
            "dibandingkan dengan",
            "di sisi lain",
            "masalah yang muncul",
            "namun ternyata",
            "setelah lama dipinjemin",
            "kondisi terakhir",
            "sebelum gua rapin",
            "ternyata banyak bagian",
            "patah dan retak",
            "sempet jatuh",
            "gak bisa langsung",
            "yang terjadi",
            "awalnya",
            "kondisinya",
            "masalahnya",
            "ceritanya",
            "waktu itu",
            "pada saat itu",
            "sudah lama",
            "bertahun-tahun",
            "sebelumnya",
            "karena itu",
            "gara-gara",
            "penyebabnya",
        ],
        "keywords": [
            "rusak", "retak", "patah", "baret",
            "fitur", "spesifikasi", "harga", "kualitas", "performa",
            "vintage", "waterproof", "shockproof", "traveling", "adventure", "outdoor",
            "baterai", "kamera", "lensa", "mesin", "material",
            "lecet", "kusam", "terbengkalai",
            "kendala", "masalah",
        ],
    },
    "REVEAL": {
        "phrases": [
            "kenapa akhirnya gua pilih",
            "hasil pengujian",
            "saat digunakan",
            "ketika dipakai",
            "hasil fotonya",
            "hasil videonya",
            "fitur ini",
            "cara kerjanya",
            "tahapan pertama",
            "proses pengecatan",
            "setelah itu",
            "sebelum pengecatan",
            "pengaplikasiannya mudah",
            "bisa di-adjust",
            "cepet banget kering",
            "tahan bensin",
            "gak gampang retak",
            "gak gampang terkelupas",
            "lapisan catnya",
            "untuk mengunci",
            "coating sistem",
            "ternyata hasilnya",
            "ini hasilnya",
            "caranya adalah",
            "begini caranya",
            "prosesnya",
            "kemudian",
            "kita gunakan",
            "saya pakai",
            "gue pakai",
            "mulai dari",
            "langkah pertama",
            "seperti ini",
            "inilah hasil",
        ],
        "keywords": [
            "pilox", "primer", "amplas", "dempul",
            "zoom", "sensor", "resolusi", "stabilisasi", "autofocus",
            "mode", "lensa", "kamera", "foto", "video", "audio",
            "display", "layar", "baterai", "performa", "fitur",
            "coating", "semprot", "pengecatan",
            "repair", "grafis", "nozzle",
        ],
    },
    "PAYOFF": {
        "phrases": [
            "hasil akhirnya",
            "menurut gue",
            "menurut saya",
            "kesimpulannya",
            "paling worth it",
            "lebih layak",
            "saya rekomendasikan",
            "gue rekomendasikan",
            "kalau harus memilih",
            "jadi pilihan",
            "hasilnya gokil banget",
            "di luar ekspektasi",
            "selesai sudah pengerjaan",
            "hasil catnya keren",
            "hasil akhirnya keren",
            "satu dua dua setengah tiga",
            "gua gak nyangka",
            "hasilnya keren",
            "akhirnya selesai",
            "sudah selesai",
            "sudah jadi",
            "sekarang hasilnya",
            "setelah selesai",
            "sampai jumpa",
        ],
        "keywords": [
            "kinclong", "glossy", "mengkilap",
            "rekomendasi", "terbaik", "unggul", "pemenang",
            "pilihan", "worth", "worthwhile", "memuaskan",
            "ganteng", "sempurna",
            "selesai", "keren", "mantap",
            "berhasil", "puas",
        ],
    },
    "CTA": {
        "phrases": [
            "tulis di komen",
            "tulis di komentar",
            "jangan lupa subscribe",
            "jangan lupa follow",
            "kalau setuju",
            "bagaimana menurut kalian",
            "subscribe channel",
            "semoga bermanfaat",
            "terima kasih",
        ],
        "keywords": [
            "subscribe", "komentar", "follow",
        ],
    },
}
CATEGORY_WEIGHTS = {
    "HOOK": {"phrase": 35, "keyword": 12},
    "ATTENTION": {"phrase": 30, "keyword": 12},
    "REVEAL": {"phrase": 30, "keyword": 10},
    "PAYOFF": {"phrase": 35, "keyword": 12},
    "CTA": {"phrase": 35, "keyword": 15},
}

MIN_SCORE = 20
MERGE_GAP = 4.0
MAX_GROUP_DURATION = 30.0


def normalize(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def score_segment(text, category):
    text = normalize(text)
    rules = HARP_RULES[category]
    weights = CATEGORY_WEIGHTS[category]

    matched_phrases = [
        phrase for phrase in rules["phrases"]
        if phrase in text
    ]

    words = set(re.findall(r"[a-zA-ZÀ-ÿ]+", text))

    matched_keywords = [
        word for word in rules["keywords"]
        if word in words
    ]

    score = (
        len(matched_phrases) * weights["phrase"]
        + len(matched_keywords) * weights["keyword"]
    )

    return min(score, 100), matched_phrases, matched_keywords


def analyze_segments(
    segments,
    merge_gap=MERGE_GAP,
    max_duration=MAX_GROUP_DURATION,
):
    candidates = []

    for category in HARP_RULES:
        matches = []

        for segment in segments:
            score, phrases, keywords = score_segment(
                segment["text"], category
            )

            if score < MIN_SCORE:
                continue

            matches.append({
                "start": segment["start"],
                "end": segment["end"],
                "score": score,
                "text": segment["text"],
                "phrases": phrases,
                "keywords": keywords,
                "indices": [segment["index"]],
            })

        matches.sort(key=lambda item: item["start"])
        groups = []

        for item in matches:
            should_split = True

            if groups:
                current = groups[-1]
                gap = item["start"] - current["end"]
                new_duration = item["end"] - current["start"]

                should_split = (
                    gap > merge_gap
                    or new_duration > max_duration
                )

            if not should_split:
                group = groups[-1]
                group["end"] = max(group["end"], item["end"])
                group["scores"].append(item["score"])
                group["texts"].append(item["text"])
                group["phrases"].extend(item["phrases"])
                group["keywords"].extend(item["keywords"])
                group["indices"].extend(item["indices"])

            else:
                groups.append({
                    "start": item["start"],
                    "end": item["end"],
                    "scores": [item["score"]],
                    "texts": [item["text"]],
                    "phrases": list(item["phrases"]),
                    "keywords": list(item["keywords"]),
                    "indices": list(item["indices"]),
                })

        for group in groups:
            duration = group["end"] - group["start"]

            candidates.append({
                "category": category,
                "start_seconds": round(group["start"], 3),
                "end_seconds": round(group["end"], 3),
                "duration_seconds": round(duration, 3),
                "rule_score": max(group["scores"]),
                "average_score": round(
                    sum(group["scores"]) / len(group["scores"]), 2
                ),
                "confidence": "heuristic",
                "evidence": " ".join(group["texts"]),
                "matched_phrases": sorted(set(group["phrases"])),
                "matched_keywords": sorted(set(group["keywords"])),
                "subtitle_indices": group["indices"],
            })

    candidates.sort(
        key=lambda item: item["start_seconds"]
    )

    return candidates


def build_story_sequences(candidates, beam_width=64):
    """Build ordered HARP paths, preferring complete and coherent sequences.

    A bounded beam avoids the old greedy failure where the highest-scoring
    REVEAL could leave no eligible PAYOFF even though a slightly weaker
    REVEAL formed a complete story.
    """
    stage_rules = [
        ("ATTENTION", 240.0),
        ("REVEAL", 600.0),
        ("PAYOFF", 600.0),
    ]
    hooks = sorted(
        (c for c in candidates if c["category"] == "HOOK"),
        key=lambda c: (c["start_seconds"], -c["rule_score"]),
    )
    sequences = []

    def path_rank(path):
        score = sum(item["rule_score"] for item in path.values())
        gap_total = sum(
            max(0.0, current["start_seconds"] - previous["end_seconds"])
            for previous, current in zip(
                list(path.values()), list(path.values())[1:]
            )
        )
        last = list(path.values())[-1]
        return (len(path), score - (gap_total * 0.01), -last["start_seconds"])

    for hook in hooks:
        beam = [{"HOOK": hook}]

        for category, max_gap in stage_rules:
            expanded = []
            for path in beam:
                previous = list(path.values())[-1]
                options = [
                    c for c in candidates
                    if c["category"] == category
                    and c["start_seconds"] >= previous["end_seconds"]
                    and c["start_seconds"] - previous["end_seconds"] <= max_gap
                ]
                if not options:
                    expanded.append(path)
                    continue
                for option in options:
                    expanded.append({**path, category: option})

            beam = sorted(expanded, key=path_rank, reverse=True)[:beam_width]

        best = max(beam, key=path_rank)
        if len(best) >= 2:
            completed = list(best.keys())
            sequences.append({
                "stages": best,
                "completed_stages": completed,
                "sequence_complete": all(
                    key in best for key in ("HOOK", "ATTENTION", "REVEAL", "PAYOFF")
                ),
                "sequence_score": round(path_rank(best)[1], 2),
            })

    return sequences


def main():
    parser = argparse.ArgumentParser(
        description="AUTOCLIP INFINITY HARP Story Analyzer v3.5"
    )

    parser.add_argument("srt", help="Input SRT file")
    parser.add_argument(
        "--output",
        default="harp_story_report.json"
    )

    args = parser.parse_args()

    segments = parse_srt(args.srt)

    if not segments:
        raise SystemExit(
            "Tidak ada segmen subtitle yang valid."
        )

    candidates = analyze_segments(segments)
    source_duration = max(segment["end"] for segment in segments)
    candidates, rejected_candidates = validate_candidates(candidates, source_duration)
    sequences = build_story_sequences(candidates)

    summary = {
        category: sum(
            1 for item in candidates
            if item["category"] == category
        )
        for category in HARP_RULES
    }

    report = {
        "analyzer_version": "3.5",
        "source": Path(args.srt).name,
        "segment_count": len(segments),
        "candidate_count": len(candidates),
        "quality_gate": {
            "status": "applied",
            "accepted": len(candidates),
            "rejected": len(rejected_candidates),
            "max_candidate_duration_seconds": 90,
            "max_same_category_overlap_ratio": 0.30,
        },
        "rejected_candidates": rejected_candidates,
        "sequence_count": len(sequences),
        "method": (
            "Indonesian contextual lexical heuristics, "
            "bounded timestamp grouping and story sequencing"
        ),
        "semantic_status": "heuristic_not_ai_verified",
        "limitations": [
            "Belum memahami konteks semantik secara penuh.",
            "Belum menganalisis visual dan audio secara multimodal.",
            "Kandidat tetap memerlukan pemeriksaan manusia."
        ],
        "category_summary": summary,
        "story_sequences": sequences,
        "candidates": candidates,
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print("HARP STORY ANALYZER V3.5 COMPLETED")
    print("Segments:", len(segments))
    print("Candidates:", len(candidates))
    print("Sequences:", len(sequences))
    print("Category summary:", json.dumps(summary))
    print("Report:", output_path)


if __name__ == "__main__":
    main()
