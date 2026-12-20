#!/usr/bin/env python3

import argparse
import json
import math
import re
import subprocess
from pathlib import Path


def run_command(command):
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True
    )


def get_duration(video):
    result = run_command([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video)
    ])
    return float(result.stdout.strip())


def detect_scenes(video):
    result = run_command([
        "ffmpeg", "-hide_banner",
        "-i", str(video),
        "-vf", "select='gt(scene,0.25)',showinfo",
        "-an", "-f", "null", "-"
    ])

    return [
        float(x)
        for x in re.findall(r"pts_time:([0-9.]+)", result.stderr)
    ]


def detect_silence(video):
    result = run_command([
        "ffmpeg", "-hide_banner",
        "-i", str(video),
        "-af", "silencedetect=noise=-35dB:d=0.5",
        "-vn", "-f", "null", "-"
    ])

    starts = re.findall(r"silence_start:\s*([0-9.]+)", result.stderr)
    ends = re.findall(r"silence_end:\s*([0-9.]+)", result.stderr)

    intervals = [
        (float(a), float(b))
        for a, b in zip(starts, ends)
    ]

    if len(starts) > len(ends):
        intervals.append((float(starts[-1]), float("inf")))

    return intervals


def silence_ratio(start, end, intervals):
    silent = 0.0

    for a, b in intervals:
        overlap = max(0.0, min(end, b) - max(start, a))
        silent += overlap

    return min(1.0, silent / (end - start))


def signal_score(scene_count, active_ratio, duration):
    density = scene_count / duration

    scene_score = 60 * (1 - math.exp(-density / 0.45))
    audio_score = 40 * active_ratio

    return round(scene_score + audio_score, 2)


def select_diverse(candidates, limit, clip_length):
    ranked = sorted(
        candidates,
        key=lambda x: x["combined_score"],
        reverse=True
    )

    selected = []

    for candidate in ranked:
        start = candidate["start_seconds"]

        if all(
            abs(start - item["start_seconds"]) >= clip_length
            for item in selected
        ):
            selected.append(candidate)

        if len(selected) >= limit:
            break

    return selected


def analyze(video, clip_length=30):
    duration = get_duration(video)

    if duration < clip_length:
        raise ValueError("Video lebih pendek dari durasi klip.")

    scenes = detect_scenes(video)
    silences = detect_silence(video)

    candidates = []

    starts = range(0, int(duration - clip_length) + 1, 5)

    for start in starts:
        end = start + clip_length
        hook_end = min(start + 5, end)

        hook_scenes = sum(
            start <= t < hook_end for t in scenes
        )

        attention_scenes = sum(
            hook_end <= t < end for t in scenes
        )

        hook_active = 1 - silence_ratio(
            start, hook_end, silences
        )

        attention_active = 1 - silence_ratio(
            hook_end, end, silences
        )

        hook_score = signal_score(
            hook_scenes, hook_active, hook_end - start
        )

        attention_score = signal_score(
            attention_scenes,
            attention_active,
            end - hook_end
        )

        combined = round(
            hook_score * 0.45 + attention_score * 0.55,
            2
        )

        candidates.append({
            "start_seconds": start,
            "end_seconds": end,
            "hook_score": hook_score,
            "attention_score": attention_score,
            "combined_score": combined,
            "hook_scene_changes": hook_scenes,
            "attention_scene_changes": attention_scenes,
            "hook_active_audio_ratio": round(hook_active, 3),
            "attention_active_audio_ratio": round(attention_active, 3),
            "reveal_score": None,
            "payoff_score": None,
            "semantic_status": "pending_transcription"
        })

    selected = select_diverse(
        candidates,
        limit=10,
        clip_length=clip_length
    )

    return {
        "analyzer_version": "2.0",
        "source": video.name,
        "duration_seconds": round(duration, 2),
        "scene_changes_detected": len(scenes),
        "silence_intervals_detected": len(silences),
        "clip_duration_seconds": clip_length,
        "candidate_count": len(selected),
        "scoring_note": (
            "Signal-based scores using scene-change density "
            "and active-audio ratio. Not semantic HARP judgments."
        ),
        "selection_note": (
            "Selected candidates are separated by at least "
            "one clip duration."
        ),
        "harp_status": "preliminary",
        "candidates": selected
    }


def main():
    parser = argparse.ArgumentParser(
        description="AUTOCLIP INFINITY HARP Analyzer v2"
    )

    parser.add_argument("video")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--output", default="harp_report.json")

    args = parser.parse_args()
    video = Path(args.video)

    if not video.is_file():
        raise SystemExit(f"Video tidak ditemukan: {video}")

    report = analyze(video, args.duration)

    Path(args.output).write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print("HARP ANALYSIS V2 COMPLETED")
    print("Candidates:", report["candidate_count"])
    print("Report:", args.output)


if __name__ == "__main__":
    main()
