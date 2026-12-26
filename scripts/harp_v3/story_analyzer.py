#!/usr/bin/env python3

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from srt_parser import parse_srt
from quality_gate import validate_candidates
from structured_analyzer import analyze_structured_candidates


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
    "HARP": {"phrases": [], "keywords": []},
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
    """Return structure-first HARP/moment candidates, including rejected ones.

    merge_gap/max_duration remain accepted for call compatibility; HARP v4
    uses the explicit two-second attention rule and 25-60 second clip window.
    """
    return analyze_structured_candidates(segments, score_segment)


def build_story_sequences(candidates, beam_width=64):
    """Build a sequence record for each accepted structure-first HARP clip.

    The legacy beam path remains as a compatibility fallback for old callers.
    """
    if candidates and any(item.get("tipe") in {"harp", "moment"} for item in candidates if isinstance(item, dict)):
        sequences = []
        for candidate in candidates:
            if not isinstance(candidate, dict) or candidate.get("tipe") != "harp":
                continue
            segmen = candidate.get("segmen", {})
            stages = {}
            for key in ("hook", "attention", "reveal", "payoff"):
                item = segmen.get(key)
                if not isinstance(item, dict) or item.get("start") is None:
                    continue
                stages[key.upper()] = {
                    "start_seconds": item["start"],
                    "end_seconds": item["end"],
                    "rule_score": round(float(item.get("skor", 0)) * 10, 1),
                    "evidence": item.get("teks", ""),
                }
            sequences.append({
                "stages": stages,
                "completed_stages": list(stages),
                "sequence_complete": all(
                    key in stages for key in ("HOOK", "ATTENTION", "REVEAL", "PAYOFF")
                ),
                "sequence_score": round(float(candidate.get("skor_harp", 0)) * 10, 1),
                "candidate_start": candidate.get("start"),
                "candidate_end": candidate.get("end"),
                "tipe": "harp",
            })
        return sequences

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
        description="AUTOCLIP INFINITY HARP Story Analyzer v4.0"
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
        "analyzer_version": "4.0",
        "source": Path(args.srt).name,
        "segment_count": len(segments),
        "candidate_count": len(candidates),
        "quality_gate": {
            "status": "applied",
            "accepted": len(candidates),
            "rejected": len(rejected_candidates),
            "min_candidate_duration_seconds": 25,
            "max_candidate_duration_seconds": 60,
            "max_attention_dead_gap_seconds": 2,
            "payoff_breath_seconds": 0.5,
            "max_same_category_overlap_ratio": 0.30,
        },
        "rejected_candidates": rejected_candidates,
        "sequence_count": len(sequences),
        "method": (
            "Structure-first HARP: independent stage scores, sentence boundaries, "
            "40-75% reveal placement, protected payoff and bounded moment detection"
        ),
        "semantic_status": "heuristic_not_ai_verified",
        "limitations": [
            "Skor per tahap memakai bukti leksikal deterministik, bukan pemahaman semantik penuh.",
            "Jeda ATTENTION diperiksa melalui gap timestamp subtitle sebagai proxy, bukan deteksi waveform silence.",
            "Batas subtitle dianggap batas kalimat hanya jika teks cue berakhir dengan tanda baca.",
            "Kandidat tetap memerlukan pemeriksaan manusia dan validasi QC saat render."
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

    print("HARP STORY ANALYZER V4.0 COMPLETED")
    print("Segments:", len(segments))
    print("Candidates:", len(candidates))
    print("Sequences:", len(sequences))
    print("Category summary:", json.dumps(summary))
    print("Report:", output_path)


if __name__ == "__main__":
    main()
