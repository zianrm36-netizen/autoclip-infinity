#!/usr/bin/env python3

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from srt_parser import parse_srt


HARP_RULES = {
    "HOOK": {
        "phrases": [
            "ternyata", "gak nyangka", "tidak menyangka",
            "cuma dalam", "hanya dalam", "berapa lama",
            "bisa gak", "bisakah", "challenge", "tantangan",
            "hasilnya", "lihat hasil", "sebelum dan sesudah",
            "akhirnya", "kok bisa", "kenapa bisa"
        ],
        "keywords": [
            "wow", "parah", "gila", "unik", "rahasia",
            "terbukti", "mustahil", "menarik"
        ]
    },
    "ATTENTION": {
        "phrases": [
            "awalnya", "kondisinya", "masalahnya",
            "ceritanya", "waktu itu", "pada saat itu",
            "sudah lama", "bertahun-tahun", "sebelumnya",
            "karena itu", "gara-gara", "penyebabnya",
            "yang terjadi", "kita lihat"
        ],
        "keywords": [
            "rusak", "jelek", "lecet", "baret", "kusam",
            "susah", "sulit", "masalah", "kendala",
            "biaya", "proses", "kondisi"
        ]
    },
    "REVEAL": {
        "phrases": [
            "ternyata hasilnya", "ini hasilnya",
            "caranya adalah", "begini caranya",
            "prosesnya", "setelah itu", "kemudian",
            "kita gunakan", "saya pakai", "gue pakai",
            "mulai dari", "langkah pertama",
            "seperti ini", "inilah hasil"
        ],
        "keywords": [
            "pilox", "cat", "amplas", "primer",
            "coating", "dempul", "semprot",
            "perbaikan", "dicat", "mengecat",
            "pasang", "ganti", "bongkar"
        ]
    },
    "PAYOFF": {
        "phrases": [
            "hasil akhirnya", "akhirnya selesai",
            "sudah selesai", "sudah jadi",
            "sekarang hasilnya", "setelah selesai",
            "terima kasih", "jangan lupa",
            "sampai jumpa", "bagaimana menurut",
            "menurut kalian", "semoga bermanfaat"
        ],
        "keywords": [
            "berhasil", "sempurna", "kinclong",
            "baru", "keren", "mantap", "selesai",
            "puas", "terima"
        ]
    }
}


def normalize(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def score_segment(text, rules):
    text = normalize(text)
    matched_phrases = [
        phrase for phrase in rules["phrases"]
        if phrase in text
    ]

    words = set(re.findall(r"[a-zA-ZÀ-ÿ]+", text))
    matched_keywords = [
        word for word in rules["keywords"]
        if word in words
    ]

    score = min(
        100,
        len(matched_phrases) * 30
        + len(matched_keywords) * 15
    )

    return score, matched_phrases, matched_keywords


def analyze_segments(segments, merge_gap=8):
    candidates = []

    for category, rules in HARP_RULES.items():
        matches = []

        for segment in segments:
            score, phrases, keywords = score_segment(
                segment["text"], rules
            )

            if score < 15:
                continue

            matches.append({
                "category": category,
                "start": segment["start"],
                "end": segment["end"],
                "score": score,
                "text": segment["text"],
                "matched_phrases": phrases,
                "matched_keywords": keywords,
                "subtitle_indices": [segment["index"]]
            })

        matches.sort(key=lambda item: item["start"])
        groups = []

        for item in matches:
            if (
                groups
                and item["start"] - groups[-1]["end"] <= merge_gap
            ):
                group = groups[-1]
                group["end"] = item["end"]
                group["score"] = max(group["score"], item["score"])
                group["text_parts"].append(item["text"])
                group["matched_phrases"].extend(
                    item["matched_phrases"]
                )
                group["matched_keywords"].extend(
                    item["matched_keywords"]
                )
                group["subtitle_indices"].extend(
                    item["subtitle_indices"]
                )
            else:
                groups.append({
                    "category": category,
                    "start": item["start"],
                    "end": item["end"],
                    "score": item["score"],
                    "text_parts": [item["text"]],
                    "matched_phrases": list(
                        item["matched_phrases"]
                    ),
                    "matched_keywords": list(
                        item["matched_keywords"]
                    ),
                    "subtitle_indices": list(
                        item["subtitle_indices"]
                    )
                })

        for group in groups:
            candidates.append({
                "category": group["category"],
                "start_seconds": round(group["start"], 3),
                "end_seconds": round(group["end"], 3),
                "duration_seconds": round(
                    group["end"] - group["start"], 3
                ),
                "rule_score": group["score"],
                "confidence": "heuristic",
                "evidence": " ".join(group["text_parts"]),
                "matched_phrases": sorted(
                    set(group["matched_phrases"])
                ),
                "matched_keywords": sorted(
                    set(group["matched_keywords"])
                ),
                "subtitle_indices": group["subtitle_indices"]
            })

    candidates.sort(
        key=lambda item: item["rule_score"],
        reverse=True
    )

    return candidates


def main():
    parser = argparse.ArgumentParser(
        description="AUTOCLIP INFINITY HARP Story Analyzer v3"
    )
    parser.add_argument("srt", help="Input SRT file")
    parser.add_argument(
        "--output", default="harp_story_report.json"
    )
    args = parser.parse_args()

    segments = parse_srt(args.srt)

    if not segments:
        raise SystemExit("Tidak ada segmen subtitle yang valid.")

    candidates = analyze_segments(segments)

    summary = {
        category: sum(
            1 for item in candidates
            if item["category"] == category
        )
        for category in HARP_RULES
    }

    report = {
        "analyzer_version": "3.0",
        "source": Path(args.srt).name,
        "segment_count": len(segments),
        "candidate_count": len(candidates),
        "method": "Indonesian lexical rules and timestamp grouping",
        "semantic_status": "heuristic_not_ai_verified",
        "category_summary": summary,
        "candidates": candidates
    }

    Path(args.output).write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print("HARP STORY ANALYZER V3 COMPLETED")
    print("Segments:", len(segments))
    print("Candidates:", len(candidates))
    print("Category summary:", json.dumps(summary))
    print("Report:", args.output)


if __name__ == "__main__":
    main()
