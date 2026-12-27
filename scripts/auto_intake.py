#!/usr/bin/env python3
"""Read-only Drive INPUT inventory and explicitly approved single-file processing.

Scheduled use is inventory-only. Processing requires an exact filename and the
explicit --confirm-processing CLI flag. This worker never writes to Drive OUTPUT.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".m2ts", ".3gp", ".mpeg", ".mpg", ".ts", ".flv", ".wmv"}
MAX_SOURCE_BYTES = 2 * 1024 * 1024 * 1024
MIN_FREE_BYTES = 3 * 1024 * 1024 * 1024
MAX_ATTEMPTS = 2


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run(command: list[str], timeout: int = 1800) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(command), flush=True)
    return subprocess.run(
        command, check=True, capture_output=True, text=True, timeout=timeout
    )


def read_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "updated_at": None, "files": {}}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Intake ledger is unreadable; refusing to process: {exc}") from None
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != 1
        or not isinstance(value.get("files"), dict)
    ):
        raise RuntimeError("Intake ledger schema is invalid; refusing to process")
    return value


def write_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = utc_now()
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def list_input_files() -> list[dict[str, Any]]:
    result = run(["rclone", "lsjson", "gdrive:INPUT", "--files-only", "--hash"], timeout=180)
    try:
        entries = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("Drive INPUT listing returned invalid JSON") from None
    if not isinstance(entries, list):
        raise RuntimeError("Drive INPUT listing is not a JSON array")

    files: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("Name")
        path = entry.get("Path", name)
        size = entry.get("Size")
        if (
            not isinstance(name, str)
            or not name
            or PurePosixPath(name).name != name
            or "/" in name
            or "\\" in name
            or not isinstance(path, str)
            or path != name
            or isinstance(size, bool)
            or not isinstance(size, int)
            or size <= 0
            or size > MAX_SOURCE_BYTES
            or PurePosixPath(name).suffix.lower() not in SUPPORTED_EXTENSIONS
        ):
            continue
        hashes = entry.get("Hashes") if isinstance(entry.get("Hashes"), dict) else {}
        remote_hash = str(hashes.get("md5") or hashes.get("sha1") or "")
        drive_id = str(entry.get("ID") or "")
        if not drive_id and not remote_hash:
            continue
        files.append({
            "name": name,
            "size_bytes": size,
            "modified_at": entry.get("ModTime") if isinstance(entry.get("ModTime"), str) else "",
            "drive_id": drive_id,
            "remote_hash": remote_hash,
        })

    # Duplicate names in Drive's root cannot be addressed unambiguously by rclone
    # path. Skip every duplicate instead of risking the wrong source file.
    counts: dict[str, int] = {}
    for item in files:
        counts[item["name"].casefold()] = counts.get(item["name"].casefold(), 0) + 1
    unique = [item for item in files if counts[item["name"].casefold()] == 1]
    unique.sort(key=lambda item: (item["modified_at"], item["name"].casefold()))
    return unique


def source_key(item: dict[str, Any]) -> str:
    identity = {
        "drive_id": item["drive_id"],
        "name": item["name"],
        "size_bytes": item["size_bytes"],
        "modified_at": item["modified_at"],
        "remote_hash": item.get("remote_hash", ""),
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def choose_candidate(
    files: list[dict[str, Any]], state: dict[str, Any], max_attempts: int
) -> tuple[dict[str, Any] | None, str | None]:
    ledger = state["files"]
    for item in files:
        key = source_key(item)
        previous = ledger.get(key, {})
        if not isinstance(previous, dict):
            raise RuntimeError("Intake ledger contains an invalid file record")
        if previous.get("status") == "completed":
            continue
        attempts = previous.get("attempt_count", 0)
        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
            raise RuntimeError("Intake ledger has an invalid attempt counter")
        if attempts >= max_attempts:
            previous["status"] = "retry_exhausted"
            continue
        return item, key
    return None, None


def completed_duplicate(
    state: dict[str, Any], item: dict[str, Any], source_sha256: str, current_key: str
) -> dict[str, Any] | None:
    for key, record in state["files"].items():
        if key == current_key or not isinstance(record, dict):
            continue
        if record.get("status") != "completed" or record.get("source_sha256") != source_sha256:
            continue
        same_identity = (
            record.get("drive_id") == item["drive_id"]
            if item["drive_id"]
            else (
                bool(item.get("remote_hash"))
                and record.get("remote_hash") == item.get("remote_hash")
            )
        )
        if same_identity:
            return record
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def transcribe(video: Path, output_dir: Path, language: str) -> None:
    from faster_whisper import WhisperModel

    audio = output_dir / "audio.wav"
    try:
        run([
            "ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(audio),
        ], timeout=1800)
        model = WhisperModel(
            "large-v3-turbo", device="cpu", compute_type="int8",
            cpu_threads=4, num_workers=1,
        )
        segments, info = model.transcribe(
            str(audio), language=None if language == "auto" else language,
            beam_size=5, vad_filter=True, condition_on_previous_text=True,
        )
        segments = list(segments)

        def stamp(seconds: float) -> str:
            milliseconds = round(seconds * 1000)
            hours, milliseconds = divmod(milliseconds, 3_600_000)
            minutes, milliseconds = divmod(milliseconds, 60_000)
            seconds_part, milliseconds = divmod(milliseconds, 1000)
            return f"{hours:02}:{minutes:02}:{seconds_part:02},{milliseconds:03}"

        srt: list[str] = []
        transcript: list[str] = []
        for index, segment in enumerate(segments, 1):
            text = segment.text.strip()
            if not text:
                continue
            srt.extend([
                str(index),
                f"{stamp(segment.start)} --> {stamp(segment.end)}",
                text,
                "",
            ])
            transcript.append(text)
        if not transcript:
            raise RuntimeError("Whisper returned no transcript segments")
        (output_dir / "transcript.srt").write_text("\n".join(srt), encoding="utf-8")
        (output_dir / "transcript.txt").write_text("\n".join(transcript), encoding="utf-8")
        (output_dir / "whisper_report.json").write_text(
            json.dumps({
                "model": "large-v3-turbo",
                "language": info.language,
                "language_probability": info.language_probability,
                "segment_count": len(segments),
                "status": "success",
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    finally:
        # Never leave a potentially large temporary WAV in the artifact on failure.
        audio.unlink(missing_ok=True)


def run_pipeline(video: Path, output_dir: Path, job_id: str, language: str) -> dict[str, Any]:
    from router.adapters import build_router

    keys = {
        "groq": "GROQ_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "zai": "ZAI_API_KEY",
    }
    order = [name for name, env_name in keys.items() if os.environ.get(env_name, "").strip()]
    if not order:
        raise RuntimeError("No approved free-tier AI provider key is configured; refusing heuristic-only production run")
    router = build_router(order=order)

    transcribe(video, output_dir, language)
    from scripts.pipeline.full_pipeline import run_pipeline as execute_pipeline

    report = execute_pipeline(
        video_path=video,
        transcript_srt_path=output_dir / "transcript.srt",
        output_dir=output_dir,
        router=router,
        job_id=job_id,
    )
    report_path = output_dir / "pipeline_report.json"
    if report_path.is_file():
        whisper_report_path = output_dir / "whisper_report.json"
        whisper_report = json.loads(whisper_report_path.read_text(encoding="utf-8"))
        report["source_provenance"] = {
            "source_file": video.name,
            "source_sha256": sha256_file(video),
            "language": whisper_report.get("language", language),
        }
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    counts = report.get("counts", {})
    passed = int(counts.get("quality_passed", 0))
    clips_dir = output_dir / "clips"
    mp4s = sorted(clips_dir.rglob("*.mp4")) if clips_dir.is_dir() else []
    if report.get("status") != "completed" or passed < 1 or not mp4s:
        raise RuntimeError(
            "Pipeline did not produce a QC-passed MP4 "
            f"(status={report.get('status')!r}, quality_passed={passed}, mp4_count={len(mp4s)})"
        )
    return {
        "pipeline_status": report["status"],
        "quality_passed": passed,
        "mp4_count": len(mp4s),
        "mp4_files": [str(path.relative_to(output_dir)) for path in mp4s],
    }


def scan_only(state_path: Path, max_attempts: int) -> int:
    # Inventory scans are strictly read-only: even retry-exhaustion bookkeeping
    # is not persisted by the scheduled scan path.
    state = read_state(state_path)
    files = list_input_files()
    item, key = choose_candidate(files, state, max_attempts)
    if item is None or key is None:
        print("INTAKE_SCAN_ELIGIBLE=false")
    else:
        print("INTAKE_SCAN_ELIGIBLE=true")
        print("INTAKE_SCAN_SOURCE:", json.dumps(item, ensure_ascii=False))
    return 0


def exact_input_match(files: list[dict[str, Any]], video_file: str) -> list[dict[str, Any]]:
    if (
        not isinstance(video_file, str)
        or not video_file
        or PurePosixPath(video_file).name != video_file
        or "/" in video_file
        or "\\" in video_file
    ):
        raise ValueError("video_file must be one exact filename directly inside Drive INPUT")
    return [item for item in files if item.get("name") == video_file]


def process_one(
    state_path: Path,
    work_dir: Path,
    language: str,
    max_attempts: int,
    video_file: str,
) -> int:
    state = read_state(state_path)
    files = exact_input_match(list_input_files(), video_file)
    if len(files) != 1:
        raise RuntimeError(f"Exact Drive INPUT file not found or ambiguous: {video_file}")
    item, key = choose_candidate(files, state, max_attempts)
    if item is None or key is None:
        write_state(state_path, state)
        print("INTAKE_IDLE: no eligible unprocessed video in INPUT.")
        return 0

    previous = state["files"].get(key, {})
    attempts = int(previous.get("attempt_count", 0)) + 1
    job_id = "AUTO-" + key[:16]
    record = {
        **item,
        "attempt_count": attempts,
        "status": "processing",
        "job_id": job_id,
        "started_at": utc_now(),
    }
    state["files"][key] = record
    write_state(state_path, state)

    input_dir = work_dir / "input"
    output_dir = work_dir / "out" / "PIPELINE"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    source_path = input_dir / item["name"]

    try:
        free_bytes = shutil.disk_usage(work_dir).free
        required_bytes = item["size_bytes"] * 3 + MIN_FREE_BYTES
        if free_bytes < required_bytes:
            raise RuntimeError(
                f"Insufficient local disk reserve (free={free_bytes}, required={required_bytes})"
            )
        run(["rclone", "copyto", f"gdrive:INPUT/{item['name']}", str(source_path)], timeout=1800)
        if source_path.stat().st_size != item["size_bytes"]:
            raise RuntimeError("Downloaded source size differs from Drive inventory")
        source_hash = sha256_file(source_path)

        # SHA-256 is the final idempotency check for the same Drive object.
        duplicate = completed_duplicate(state, item, source_hash, key)
        if duplicate is not None:
            record.update({
                "status": "completed",
                "source_sha256": source_hash,
                "completed_at": utc_now(),
                "result": {
                    "deduplicated": True,
                    "duplicate_of_job_id": duplicate.get("job_id"),
                },
            })
            write_state(state_path, state)
            print("INTAKE_DEDUPLICATED:", item["name"], "matches", duplicate.get("job_id"))
            return 0

        # Re-read the source listing after download to detect replacement races.
        current = {source_key(value): value for value in list_input_files()}
        if key not in current:
            raise RuntimeError("Drive source changed or disappeared during download; refusing processing")

        from scripts.source_preflight import validate_local_source
        provenance = validate_local_source(source_path)
        if provenance.get("sha256") != source_hash:
            raise RuntimeError("Source hash changed during preflight")

        result = run_pipeline(source_path, output_dir, job_id, language)
        record.update({
            "status": "completed",
            "source_sha256": source_hash,
            "completed_at": utc_now(),
            "result": result,
        })
        write_state(state_path, state)
        print("INTAKE_COMPLETED:", json.dumps({
            "source": item["name"],
            "job_id": job_id,
            "source_sha256": source_hash,
            **result,
        }, ensure_ascii=False))
        return 0
    except Exception as exc:
        record.update({
            "status": "retry_exhausted" if attempts >= max_attempts else "failed",
            "last_error": f"{type(exc).__name__}: {exc}"[:500],
            "failed_at": utc_now(),
        })
        write_state(state_path, state)
        print(
            f"INTAKE_FAILED: {item['name']} attempt {attempts}/{max_attempts}: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-file", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, default=Path("auto-intake-work"))
    parser.add_argument("--language", default="auto")
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS)
    parser.add_argument("--scan-only", action="store_true", help="List eligibility without downloading or processing")
    parser.add_argument("--video-file", default="", help="Exact filename directly inside Drive INPUT")
    parser.add_argument(
        "--confirm-processing",
        action="store_true",
        help="Explicitly approve downloading and processing the exact --video-file",
    )
    args = parser.parse_args()
    if args.max_attempts < 1 or args.max_attempts > 2:
        parser.error("--max-attempts must be 1 or 2")
    if args.language != "auto" and (not args.language.isalpha() or len(args.language) > 8):
        parser.error("--language must be auto or a short language code")
    if args.scan_only:
        if args.confirm_processing or args.video_file:
            parser.error("--scan-only cannot be combined with processing consent or a video filename")
        return scan_only(args.state_file, args.max_attempts)
    if not args.confirm_processing:
        parser.error("processing requires the explicit --confirm-processing flag")
    if not args.video_file:
        parser.error("processing requires one exact --video-file filename")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    return process_one(
        args.state_file, args.work_dir, args.language, args.max_attempts, args.video_file
    )


if __name__ == "__main__":
    raise SystemExit(main())
