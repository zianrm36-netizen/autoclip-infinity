#!/usr/bin/env python3
"""One-task Cloud Runner for AUTOCLIP INFINITY Bridge."""
from __future__ import annotations

import errno
import hashlib
import json
import importlib.util
import math
import os
import re
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = os.environ.get("BRIDGE_BASE_URL", "").strip().rstrip("/")
SECRET = os.environ.get("BRIDGE_SHARED_SECRET", "").strip()
AGENT_ID = os.environ.get("CLOUD_AGENT_ID", "github-actions-cloud-runner")
# Every Drive operation is confined to the dedicated AUTOCLIP_INFINITY folder.
DRIVE_ROOT = "gdrive:"
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
WORK = ROOT / "cloud-runner-work"
INPUT = WORK / "input"
OUTPUT = WORK / "out"
CHECKPOINTS = Path(os.environ.get("CLOUD_CHECKPOINT_DIR", str(WORK / "checkpoints")))
CHECKPOINT_RESTORE = Path(os.environ.get("CLOUD_CHECKPOINT_RESTORE_DIR", str(WORK / "checkpoint-restore")))
HEARTBEAT_SECONDS = 60
HEARTBEAT_RETRIES = 3
HEARTBEAT_RETRY_DELAY_SECONDS = 5
COMMAND_TIMEOUT_SECONDS = int(os.environ.get("CLOUD_COMMAND_TIMEOUT_SECONDS", "900"))
TRANSCRIBE_TIMEOUT_SECONDS = int(os.environ.get("CLOUD_TRANSCRIBE_TIMEOUT_SECONDS", "3600"))
PIPELINE_TIMEOUT_SECONDS = int(os.environ.get("CLOUD_PIPELINE_TIMEOUT_SECONDS", "2400"))
# Only a fully completed render is eligible for Drive publication or reuse.
SUCCESS_PIPELINE_STATES = {"completed"}

ACTIVE_STAGE = "startup"
ACTIVE_STAGE_STARTED = time.monotonic()


def set_active_stage(name: str) -> None:
    """Track the current coarse pipeline stage for failure diagnosis."""
    global ACTIVE_STAGE, ACTIVE_STAGE_STARTED
    ACTIVE_STAGE = str(name)[:80] or "unknown"
    ACTIVE_STAGE_STARTED = time.monotonic()



class LeaseLost(RuntimeError):
    pass


def api(method: str, path: str, body: dict | None = None) -> dict:
    if not BASE_URL:
        raise RuntimeError("BRIDGE_BASE_URL is not configured; refusing to contact any Bridge")
    if not SECRET:
        raise RuntimeError("BRIDGE_SHARED_SECRET is not configured")
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers={
            "Authorization": "Bearer " + SECRET,
            "Content-Type": "application/json",
            "User-Agent": "AUTOCLIP-Cloud-Runner/1.0",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", "replace")
        if exc.code in (401, 403):
            raise RuntimeError("Bridge authentication failed") from None
        raise RuntimeError(f"Bridge HTTP {exc.code}: {detail}") from None


class Heartbeat:
    def __init__(self, task_id: str, token: str):
        self.task_id = task_id
        self.token = token
        self.stop_event = threading.Event()
        self.lost_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def _run(self):
        while not self.stop_event.wait(HEARTBEAT_SECONDS):
            for attempt in range(HEARTBEAT_RETRIES):
                try:
                    api(
                        "POST",
                        f"/v1/agent/tasks/{self.task_id}/heartbeat",
                        {"lease_token": self.token},
                    )
                    break
                except Exception as exc:
                    # Closing the heartbeat is a deliberate shutdown, not a
                    # lease failure. Do not start another retry once shutdown
                    # has been requested while an in-flight request was active.
                    if self.stop_event.is_set():
                        return
                    print(
                        f"HEARTBEAT RETRY {attempt + 1}/{HEARTBEAT_RETRIES}: "
                        f"{type(exc).__name__}: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )
                    if attempt + 1 == HEARTBEAT_RETRIES:
                        self.lost_event.set()
                        return
                    if self.stop_event.wait(HEARTBEAT_RETRY_DELAY_SECONDS * (attempt + 1)):
                        return

    def check(self):
        if self.lost_event.is_set():
            raise LeaseLost("Task lease lost; refusing to report a stale result")

    def close(self):
        self.stop_event.set()
        # api() has a 30-second network timeout; wait long enough for an
        # in-flight heartbeat to finish before submitting the task result.
        self.thread.join(timeout=35)
        if self.thread.is_alive():
            self.lost_event.set()
        self.check()


def run_command(
    args: list[str], timeout: int | None = None, heartbeat: "Heartbeat | None" = None,
):
    """Run an external command with a hard timeout and optional active lease guard."""
    if heartbeat is not None:
        return run_command_with_heartbeat(args, heartbeat, timeout)
    limit = COMMAND_TIMEOUT_SECONDS if timeout is None else timeout
    print(f"+ (timeout={limit}s)", " ".join(args), flush=True)
    try:
        subprocess.run(args, check=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise TimeoutError(
            f"Command exceeded its {limit}s timeout: {args[0]}"
        ) from None


def run_command_with_heartbeat(
    args: list[str], heartbeat: "Heartbeat", timeout: int | None = None,
):
    """Run a command while actively terminating it if the task lease is lost."""
    limit = COMMAND_TIMEOUT_SECONDS if timeout is None else timeout
    heartbeat.check()
    print(f"+ (timeout={limit}s, lease-aware)", " ".join(args), flush=True)
    # Keep stdout attached to the runner log, but capture stderr in a temporary
    # file so large subprocess output cannot deadlock a pipe or consume RAM.
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as stderr_capture:
        process = subprocess.Popen(
            args, start_new_session=True, stderr=stderr_capture
        )
        deadline = time.monotonic() + limit
        try:
            while True:
                heartbeat.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"Command exceeded its {limit}s timeout: {args[0]}"
                    )
                try:
                    return_code = process.wait(timeout=min(1.0, remaining))
                    stderr_capture.flush()
                    stderr_capture.seek(0)
                    stderr_text = stderr_capture.read()
                    if return_code:
                        raise subprocess.CalledProcessError(
                            return_code, args, stderr=stderr_text
                        )
                    if stderr_text:
                        print(stderr_text, file=sys.stderr, end="", flush=True)
                    heartbeat.check()
                    return
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            raise


def run_capture(
    args: list[str], timeout: int | None = None,
    heartbeat: "Heartbeat | None" = None,
):
    """Capture a bounded command; actively stop it if its task lease is lost."""
    if heartbeat is not None:
        limit = COMMAND_TIMEOUT_SECONDS if timeout is None else timeout
        heartbeat.check()
        print(f"+ (timeout={limit}s, lease-aware)", " ".join(args), flush=True)
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        deadline = time.monotonic() + limit
        try:
            while True:
                heartbeat.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Command exceeded its {limit}s timeout: {args[0]}")
                try:
                    stdout, stderr = process.communicate(timeout=min(1.0, remaining))
                    if process.returncode:
                        raise subprocess.CalledProcessError(process.returncode, args, output=stdout, stderr=stderr)
                    heartbeat.check()
                    return subprocess.CompletedProcess(args, 0, stdout, stderr)
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            raise
    limit = COMMAND_TIMEOUT_SECONDS if timeout is None else timeout
    print(f"+ (timeout={limit}s)", " ".join(args), flush=True)
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"Command exceeded its {limit}s timeout: {args[0]}") from None


@contextmanager
def stage_timeout(label: str, seconds: int, heartbeat: Heartbeat | None = None):
    """Bound CPU-bound work and interrupt it promptly when its task lease is lost."""
    if seconds <= 0:
        raise ValueError("Stage timeout must be positive")
    previous_handler = signal.getsignal(signal.SIGALRM)
    started = time.monotonic()

    def tick(_signum, _frame):
        if heartbeat is not None:
            heartbeat.check()
        if time.monotonic() - started >= seconds:
            raise TimeoutError(f"{label} exceeded its {seconds}s timeout")

    signal.signal(signal.SIGALRM, tick)
    signal.setitimer(signal.ITIMER_REAL, 1, 1)
    try:
        if heartbeat is not None:
            heartbeat.check()
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)


def transcribe(audio_path: Path, srt_path: Path, txt_path: Path, language: str, heartbeat: Heartbeat | None = None):
    from faster_whisper import WhisperModel

    print("Loading Whisper large-v3-turbo (CPU int8)...", flush=True)
    with stage_timeout("Whisper transcription", TRANSCRIBE_TIMEOUT_SECONDS, heartbeat):
        model = WhisperModel(
            "large-v3-turbo", device="cpu", compute_type="int8",
            cpu_threads=4, num_workers=1,
        )
        segments, info = model.transcribe(
            str(audio_path), language=language, beam_size=5,
            vad_filter=True, condition_on_previous_text=True,
        )
        segments = list(segments)

    def stamp(seconds):
        ms = round(seconds * 1000)
        hours, ms = divmod(ms, 3600000)
        minutes, ms = divmod(ms, 60000)
        secs, ms = divmod(ms, 1000)
        return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"

    srt_lines, text_lines = [], []
    for index, segment in enumerate(segments, 1):
        value = segment.text.strip()
        if not value:
            continue
        srt_lines.extend([
            str(index),
            f"{stamp(segment.start)} --> {stamp(segment.end)}",
            value, "",
        ])
        text_lines.append(value)
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    txt_path.write_text("\n".join(text_lines), encoding="utf-8")
    return {
        "model": "large-v3-turbo",
        "language": info.language,
        "language_probability": info.language_probability,
        "segment_count": len(segments),
        "status": "success",
    }


def build_router():
    key_map = {
        "groq": "GROQ_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
    }
    present = [name for name, env in key_map.items() if os.environ.get(env, "").strip()]
    if not present:
        print("No AI provider keys: using heuristic verification.")
        return None
    try:
        from router.adapters import build_router as make_router
    except ModuleNotFoundError as exc:
        # Heuristic verification is an intentional fallback only when the
        # repository's optional router package is unavailable. Missing
        # nested dependencies must surface instead of silently disabling AI.
        if exc.name == "router":
            print(
                "AI Router package is unavailable; continuing with "
                "heuristic verification (no AI provider call).",
                file=sys.stderr,
                flush=True,
            )
            return None
        raise
    print("AI router providers available:", ", ".join(present))
    return make_router(order=present)


def validate_task_payload(task: dict) -> tuple[str, str, str, int]:
    payload = task.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("Task payload must be an object")

    video_name = payload.get("video")
    if (not isinstance(video_name, str) or not video_name.strip()
            or video_name in {".", ".."}
            or "/" in video_name or "\\" in video_name
            or video_name != Path(video_name).name
            or "://" in video_name):
        raise ValueError("video must be a plain filename in Google Drive INPUT")

    job_id = payload.get("job_id") or task.get("id")
    if (not isinstance(job_id, str) or job_id in {".", ".."}
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", job_id)):
        raise ValueError("Invalid job_id")

    language = payload.get("language", "id")
    if not isinstance(language, str) or not re.fullmatch(r"[A-Za-z0-9_-]{2,12}", language):
        raise ValueError("Invalid language")
    max_clips = payload.get("max_clips", 5)
    if isinstance(max_clips, bool) or not isinstance(max_clips, int) or not 1 <= max_clips <= 5:
        raise ValueError("max_clips must be an integer from 1 to 5")
    if set(payload) - {"video", "job_id", "language", "max_clips"}:
        raise ValueError("Unsupported process parameter")
    return video_name, job_id, language, max_clips


def probe_source_media(video_path: Path, heartbeat: Heartbeat | None = None) -> dict:
    """Fail fast on corrupt or unusable source media before Whisper/FFmpeg work."""
    result = run_capture(
        [
            "ffprobe", "-v", "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,duration",
            "-of", "json", str(video_path),
        ],
        timeout=60,
        heartbeat=heartbeat,
    )
    try:
        metadata = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError):
        raise RuntimeError("Source media preflight: ffprobe returned invalid JSON") from None
    if not isinstance(metadata, dict):
        raise RuntimeError("Source media preflight: ffprobe metadata must be an object")

    streams = metadata.get("streams")
    if not isinstance(streams, list):
        raise RuntimeError("Source media preflight: stream metadata is missing")
    video_streams = [
        stream for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type") == "video"
    ]
    audio_streams = [
        stream for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type") == "audio"
    ]
    if not video_streams:
        raise RuntimeError("Source media preflight: source has no video stream")
    if not audio_streams:
        raise RuntimeError(
            "Source media preflight: source has no audio stream for transcription"
        )

    video = video_streams[0]
    width = video.get("width")
    height = video.get("height")
    if (
        isinstance(width, bool) or not isinstance(width, int) or width <= 0
        or isinstance(height, bool) or not isinstance(height, int) or height <= 0
    ):
        raise RuntimeError("Source media preflight: invalid video dimensions")

    format_data = metadata.get("format")
    if not isinstance(format_data, dict):
        format_data = {}
    raw_duration = format_data.get("duration")
    if raw_duration in (None, "", "N/A"):
        durations = []
        for stream in video_streams + audio_streams:
            try:
                value = float(stream.get("duration"))
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(value) and value > 0:
                durations.append(value)
        raw_duration = max(durations) if durations else None
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError("Source media preflight: invalid media duration") from None
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Source media preflight: invalid media duration")

    return {
        "status": "valid",
        "duration_seconds": round(duration, 3),
        "width": width,
        "height": height,
        "video_codec": str(video.get("codec_name") or "unknown"),
        "audio_codec": str(audio_streams[0].get("codec_name") or "unknown"),
    }


def verify_subtitle_runtime(heartbeat: Heartbeat | None = None):
    """Fail closed unless FFmpeg subtitles/libass and the configured font are usable."""
    filters = run_capture(
        ["ffmpeg", "-hide_banner", "-filters"], timeout=60, heartbeat=heartbeat,
    ).stdout
    if not re.search(r"(?m)^\s*[.A-Z]{3}\s+subtitles\s+", filters):
        raise RuntimeError(
            "FFmpeg subtitles filter is unavailable; refusing to render clips without subtitles"
        )
    font = run_capture(
        ["fc-match", "-f", "%{family}", "DejaVu Sans"],
        timeout=30, heartbeat=heartbeat,
    ).stdout.strip()
    if "DejaVu Sans" not in font:
        raise RuntimeError(
            "DejaVu Sans font is unavailable; refusing to render with an unpredictable subtitle fallback"
        )
    return {"subtitle_filter": "available", "font_family": font}


def prepare_runtime(heartbeat: Heartbeat):
    """Install only missing cloud dependencies, then verify the media runtime."""
    required_commands = {
        "ffmpeg": "ffmpeg",
        "ffprobe": "ffmpeg",
        "rclone": "rclone",
        "fc-match": "fontconfig",
    }
    missing_packages = sorted({
        package for command, package in required_commands.items()
        if shutil.which(command) is None
    })
    if missing_packages:
        run_command(["sudo", "apt-get", "update"], heartbeat=heartbeat)
        heartbeat.check()
        run_command(
            ["sudo", "apt-get", "install", "-y", *missing_packages,
             "fonts-dejavu-core"],
            heartbeat=heartbeat,
        )
        heartbeat.check()

    subtitle_runtime = verify_subtitle_runtime(heartbeat)
    print("Subtitle runtime verified:", json.dumps(subtitle_runtime), flush=True)

    missing_python = [
        module for module in ("faster_whisper", "av")
        if importlib.util.find_spec(module) is None
    ]
    if missing_python:
        run_command([
            sys.executable, "-m", "pip", "install",
            "-r", "requirements-cloud.txt",
        ], heartbeat=heartbeat)
        heartbeat.check()
    else:
        print("Cloud Python dependencies already available; skipping pip install.", flush=True)


def require_successful_pipeline(report: dict) -> str:
    """Require a rendered terminal state and at least one clip for artifact delivery.

    QC warnings remain attached to the report and never become PASS. Drive
    publication has its own stricter eligibility gate and separate consent.
    """
    if not isinstance(report, dict):
        raise RuntimeError("Pipeline returned a malformed report")
    status = report.get("status", "failed")
    if status not in {"completed", "completed_with_qc_warnings"}:
        raise RuntimeError(f"Pipeline ended with status: {status}")
    counts = report.get("counts")
    if not isinstance(counts, dict):
        raise RuntimeError(
            "Pipeline produced no rendered clips (output counts are missing); "
            "refusing to upload or mark the task successful"
        )
    clips_rendered = counts.get("clips_rendered")
    if isinstance(clips_rendered, bool) or not isinstance(clips_rendered, int) or clips_rendered < 1:
        raise RuntimeError(
            "Pipeline produced no rendered clips; refusing to upload or mark the task successful"
        )
    return status


def verify_drive_upload(local_path: Path, remote_path: str, expected_clip_count: int, heartbeat: Heartbeat | None = None) -> list[str]:
    """Verify byte equality and exact remote inventory before publishing success."""
    run_capture(
        ["rclone", "check", str(local_path), remote_path, "--one-way", "--download"],
        heartbeat=heartbeat,
    )
    listing = run_capture(
        ["rclone", "lsjson", remote_path, "--recursive", "--files-only"],
        heartbeat=heartbeat,
    )
    try:
        remote_entries = json.loads(listing.stdout)
    except (TypeError, json.JSONDecodeError):
        raise RuntimeError("Could not parse uploaded Drive inventory; refusing completion") from None
    if not isinstance(remote_entries, list):
        raise RuntimeError("Uploaded Drive inventory is not a list; refusing completion")

    local_inventory = {}
    for item in Path(local_path).rglob("*"):
        if item.is_file():
            relative = item.relative_to(local_path).as_posix()
            if relative == SUCCESS_MANIFEST_NAME:
                continue
            local_inventory[relative] = item.stat().st_size

    remote_inventory = {}
    for item in remote_entries:
        if not isinstance(item, dict):
            raise RuntimeError("Malformed uploaded Drive inventory entry")
        relative, size = item.get("Path"), item.get("Size")
        if (not isinstance(relative, str) or not relative or relative.startswith("/")
                or "\\" in relative
                or any(part in ("", ".", "..") for part in relative.split("/"))
                or isinstance(size, bool) or not isinstance(size, int) or size < 0):
            raise RuntimeError("Unsafe or invalid uploaded Drive inventory entry")
        if relative in remote_inventory:
            raise RuntimeError("Duplicate path in uploaded Drive inventory")
        remote_inventory[relative] = size

    if remote_inventory != local_inventory:
        missing = sorted(set(local_inventory) - set(remote_inventory))[:5]
        unexpected = sorted(set(remote_inventory) - set(local_inventory))[:5]
        changed = sorted(
            path for path in set(local_inventory) & set(remote_inventory)
            if local_inventory[path] != remote_inventory[path]
        )[:5]
        raise RuntimeError(
            "Uploaded Drive inventory differs from local output; refusing success "
            f"(missing={missing}, unexpected={unexpected}, size_mismatch={changed})"
        )

    clips = sorted(
        path.rsplit("/", 1)[-1] for path in remote_inventory
        if path.startswith("clips/") and path.lower().endswith(".mp4")
    )
    if len(clips) != expected_clip_count:
        raise RuntimeError(
            f"Drive upload verification found {len(clips)} MP4 clips; "
            f"expected {expected_clip_count}"
        )
    print(
        f"Drive upload verified: exact inventory matches and {len(clips)} MP4 clips are present.",
        flush=True,
    )
    return clips


def verify_local_clips(
    output_dir: Path, expected_clip_count: int,
    heartbeat: Heartbeat | None = None,
) -> list[str]:
    """Reject empty, malformed, or non-video MP4 outputs before Drive upload."""
    if (
        isinstance(expected_clip_count, bool)
        or not isinstance(expected_clip_count, int)
        or expected_clip_count < 0
    ):
        raise ValueError("expected_clip_count must be a non-negative integer")

    clips_dir = Path(output_dir) / "clips"
    clips = sorted(clips_dir.glob("*.mp4")) if clips_dir.is_dir() else []
    if len(clips) != expected_clip_count:
        raise RuntimeError(
            f"Local QC found {len(clips)} MP4 clips; expected {expected_clip_count}"
        )

    for clip in clips:
        if not clip.is_file() or clip.stat().st_size <= 0:
            raise RuntimeError(f"Local QC found an empty or missing clip: {clip.name}")

        probe = run_capture(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration:stream=codec_type,width,height,sample_rate,channels,duration",
                "-of", "json", str(clip),
            ],
            timeout=60,
            heartbeat=heartbeat,
        )
        try:
            metadata = json.loads(probe.stdout)
        except (TypeError, json.JSONDecodeError):
            raise RuntimeError(f"Local QC could not parse ffprobe output: {clip.name}") from None
        if not isinstance(metadata, dict):
            raise RuntimeError(f"Local QC received invalid ffprobe metadata: {clip.name}")

        streams = metadata.get("streams")
        video_streams = [
            stream for stream in streams
            if isinstance(stream, dict) and stream.get("codec_type") == "video"
        ] if isinstance(streams, list) else []
        if not video_streams:
            raise RuntimeError(f"Local QC found no video stream: {clip.name}")
        audio_streams = [
            stream for stream in streams
            if isinstance(stream, dict) and stream.get("codec_type") == "audio"
        ] if isinstance(streams, list) else []
        if not audio_streams:
            raise RuntimeError(f"Local QC found no audio stream: {clip.name}")
        for stream in audio_streams:
            try:
                sample_rate = int(stream.get("sample_rate"))
                channels = int(stream.get("channels"))
            except (TypeError, ValueError, OverflowError):
                raise RuntimeError(f"Local QC found invalid audio metadata: {clip.name}") from None
            if sample_rate < 8000 or not 1 <= channels <= 8:
                raise RuntimeError(f"Local QC found implausible audio format: {clip.name}")
        for stream in video_streams:
            width, height = stream.get("width"), stream.get("height")
            if (
                isinstance(width, bool) or not isinstance(width, int) or width <= 0
                or isinstance(height, bool) or not isinstance(height, int) or height <= 0
            ):
                raise RuntimeError(f"Local QC found invalid video dimensions: {clip.name}")
            if (width, height) != (720, 1280):
                raise RuntimeError(
                    f"Local QC found non-standard resolution {width}x{height}: {clip.name}; "
                    "expected 720x1280"
                )

        try:
            duration = float((metadata.get("format") or {}).get("duration"))
        except (AttributeError, TypeError, ValueError):
            raise RuntimeError(f"Local QC found invalid duration: {clip.name}") from None
        if not math.isfinite(duration) or duration <= 0:
            raise RuntimeError(f"Local QC found invalid duration: {clip.name}")

        # Stream durations are optional in some containers. When ffprobe
        # provides them, reject materially truncated/misaligned A/V streams
        # while allowing AAC encoder padding and timestamp rounding.
        tolerance = max(1.0, duration * 0.05)
        for stream in video_streams + audio_streams:
            raw_stream_duration = stream.get("duration")
            if raw_stream_duration in (None, "", "N/A"):
                continue
            try:
                stream_duration = float(raw_stream_duration)
            except (TypeError, ValueError, OverflowError):
                raise RuntimeError(
                    f"Local QC found invalid stream duration: {clip.name}"
                ) from None
            if (
                not math.isfinite(stream_duration) or stream_duration <= 0
                or abs(stream_duration - duration) > tolerance
            ):
                raise RuntimeError(
                    f"Local QC found audio/video stream duration mismatch: {clip.name}"
                )

        # ffprobe validates container metadata, but it does not guarantee that
        # every encoded packet can be decoded. Decode the complete video and
        # first audio stream before allowing the clip to pass QC.
        try:
            run_capture(
                [
                    "ffmpeg", "-v", "error", "-i", str(clip),
                    "-map", "0:v:0", "-map", "0:a:0?",
                    "-f", "null", "-",
                ],
                timeout=300,
                heartbeat=heartbeat,
            )
        except (subprocess.CalledProcessError, TimeoutError) as exc:
            raise RuntimeError(
                f"Local QC could not fully decode clip: {clip.name}"
            ) from exc

    return [clip.name for clip in clips]


def ensure_local_space_for_source(
    remote_path: str,
    min_free_bytes: int | None = None,
    heartbeat: Heartbeat | None = None,
) -> tuple[int, int]:
    """Check remote source size and local free space before downloading from Drive."""
    reserve = (
        min_free_bytes if min_free_bytes is not None
        else int(os.environ.get("CLOUD_MIN_FREE_BYTES", str(2 * 1024 ** 3)))
    )
    if isinstance(reserve, bool) or not isinstance(reserve, int) or reserve < 0:
        raise ValueError("CLOUD_MIN_FREE_BYTES must be a non-negative integer")
    result = run_capture(
        ["rclone", "lsjson", "--stat", remote_path],
        timeout=120,
        heartbeat=heartbeat,
    )
    try:
        source_size = json.loads(result.stdout).get("Size")
    except (json.JSONDecodeError, AttributeError):
        raise RuntimeError("Could not read source video size from Drive; refusing download") from None
    if isinstance(source_size, bool) or not isinstance(source_size, int) or source_size < 0:
        raise RuntimeError("Source video size unavailable; refusing download")
    # The runner workspace may not exist on a fresh GitHub-hosted runner.
    # Create it before querying disk usage so read-only preflight can run safely.
    WORK.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(WORK).free
    required = source_size + reserve
    print(
        f"Local capacity check: free={free} source={source_size} "
        f"reserve={reserve} required={required}",
        file=sys.stderr,
        flush=True,
    )
    if free < required:
        raise RuntimeError(
            f"Insufficient local cloud-runner disk space: free={free}, "
            f"source={source_size}, safety_reserve={reserve}; refusing download"
        )
    return free, source_size


def ensure_drive_space(path: Path, min_free_bytes: int | None = None, heartbeat: Heartbeat | None = None) -> tuple[int, int]:
    """Fail closed unless Drive has room for the upload plus a safety reserve."""
    reserve = (
        min_free_bytes if min_free_bytes is not None
        else int(os.environ.get("DRIVE_MIN_FREE_BYTES", str(1024 ** 3)))
    )
    if isinstance(reserve, bool) or not isinstance(reserve, int) or reserve < 0:
        raise ValueError("DRIVE_MIN_FREE_BYTES must be a non-negative integer")
    result = run_capture(["rclone", "about", "gdrive:", "--json"], heartbeat=heartbeat)
    try:
        free = json.loads(result.stdout).get("free")
    except (json.JSONDecodeError, AttributeError):
        raise RuntimeError("Could not read Google Drive free space; refusing upload") from None
    if isinstance(free, bool) or not isinstance(free, int) or free < 0:
        raise RuntimeError("Google Drive free-space value unavailable; refusing upload")
    upload_bytes = sum(
        item.stat().st_size for item in path.rglob("*") if item.is_file()
    )
    required = upload_bytes + reserve
    print(
        f"Drive capacity check: free={free} upload={upload_bytes} "
        f"reserve={reserve} required={required}",
        flush=True,
    )
    if free < required:
        raise RuntimeError(
            f"Insufficient Google Drive space: free={free}, "
            f"upload={upload_bytes}, safety_reserve={reserve}; refusing upload"
        )
    return free, upload_bytes



SUCCESS_MANIFEST_NAME = "AUTOCLIP_SUCCESS_MANIFEST.json"


def sha256_file(path: Path, heartbeat: Heartbeat | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            if heartbeat is not None:
                heartbeat.check()
    return digest.hexdigest()


def sha256_remote_file(remote_path: str, heartbeat: Heartbeat | None = None) -> str:
    """Hash a remote file via a temporary disk stream with a hard timeout."""
    with tempfile.TemporaryFile() as downloaded:
        process = subprocess.Popen(
            ["rclone", "cat", remote_path],
            stdout=downloaded, stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + COMMAND_TIMEOUT_SECONDS
            while True:
                if heartbeat is not None:
                    heartbeat.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Remote checksum exceeded its {COMMAND_TIMEOUT_SECONDS}s timeout")
                try:
                    _stdout, stderr = process.communicate(timeout=min(1.0, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if process.poll() is None:
                process.kill()
            process.communicate()
            raise
        if process.returncode:
            detail = (stderr or b"").decode("utf-8", "replace")[:300]
            raise RuntimeError(
                f"Could not hash remote Drive file {remote_path}: {detail}"
            )
        digest = hashlib.sha256()
        downloaded.seek(0)
        for chunk in iter(lambda: downloaded.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def remote_output_exists(job_id: str, heartbeat: Heartbeat | None = None) -> bool:
    """Check for an existing job without treating a missing OUTPUT folder as an error."""
    root = run_capture(
        ["rclone", "lsf", DRIVE_ROOT, "--dirs-only"],
        heartbeat=heartbeat,
    )
    root_dirs = {
        entry.strip().rstrip("/")
        for entry in root.stdout.splitlines() if entry.strip()
    }
    if "OUTPUT" not in root_dirs:
        return False

    result = run_capture(
        ["rclone", "lsf", f"{DRIVE_ROOT}OUTPUT", "--dirs-only"],
        heartbeat=heartbeat,
    )
    existing = {
        entry.strip().rstrip("/")
        for entry in result.stdout.splitlines() if entry.strip()
    }
    return job_id in existing


def build_success_manifest(
    task_id: str, job_id: str, source_sha256: str, report: dict,
    local_output: Path, heartbeat: Heartbeat | None = None,
) -> dict:
    files = []
    for path in sorted(item for item in local_output.rglob("*") if item.is_file()):
        relative = path.relative_to(local_output).as_posix()
        if relative == SUCCESS_MANIFEST_NAME:
            continue
        files.append({
            "path": relative,
            "size": path.stat().st_size,
            "sha256": sha256_file(path, heartbeat),
        })
    return {
        "schema_version": 1,
        "task_id": task_id,
        "job_id": job_id,
        "source_sha256": source_sha256,
        "pipeline_status": report.get("status"),
        "counts": report.get("counts", {}),
        "ai_verified": report.get("ai_verified", False),
        "files": files,
    }


def publish_success_manifest(manifest: dict, local_output: Path, remote_output: str, heartbeat: Heartbeat | None = None) -> None:
    """Publish the completion marker only after the output upload has been verified."""
    marker = local_output / SUCCESS_MANIFEST_NAME
    marker.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    remote_marker = f"{remote_output}/{SUCCESS_MANIFEST_NAME}"
    run_command(["rclone", "copyto", str(marker), remote_marker], heartbeat=heartbeat)
    check = run_capture(["rclone", "cat", remote_marker], heartbeat=heartbeat)
    if json.loads(check.stdout) != manifest:
        raise RuntimeError("Drive success manifest read-back did not match the published marker")


def reconcile_existing_output(
    task_id: str, job_id: str, source_sha256: str, remote_output: str,
    heartbeat: Heartbeat | None = None,
) -> dict:
    """Accept an existing output only when its completion manifest and every byte match."""
    marker = f"{remote_output}/{SUCCESS_MANIFEST_NAME}"
    try:
        raw = run_capture(["rclone", "cat", marker], heartbeat=heartbeat).stdout
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.output or "").strip().replace("\\n", " ")[:180]
        suffix = f" Drive response: {detail}" if detail else ""
        raise RuntimeError(
            "Existing Drive OUTPUT has no readable success manifest; refusing reuse "
            "or overwrite. Preserve the folder for manual reconciliation." + suffix
        ) from None
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError:
        raise RuntimeError("Existing Drive OUTPUT has a malformed success manifest; refusing reuse") from None
    if not isinstance(manifest, dict):
        raise RuntimeError("Existing Drive OUTPUT success manifest is not an object; refusing reuse")
    if (manifest.get("schema_version") != 1
            or manifest.get("task_id") != task_id
            or manifest.get("job_id") != job_id
            or manifest.get("source_sha256") != source_sha256):
        raise RuntimeError("Existing Drive OUTPUT manifest identity mismatch; refusing reuse")

    expected = manifest.get("files")
    if not isinstance(expected, list) or not expected:
        raise RuntimeError("Existing Drive OUTPUT manifest has no file inventory; refusing reuse")
    expected_by_path = {}
    for item in expected:
        if not isinstance(item, dict):
            raise RuntimeError("Invalid file entry in Drive success manifest")
        path = item.get("path")
        size = item.get("size")
        digest = item.get("sha256")
        if (not isinstance(path, str) or not path or path.startswith("/")
                or "\\" in path or any(part in ("", ".", "..") for part in path.split("/"))
                or path == SUCCESS_MANIFEST_NAME
                or isinstance(size, bool) or not isinstance(size, int) or size < 0
                or not isinstance(digest, str) or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)):
            raise RuntimeError("Unsafe or invalid file entry in Drive success manifest")
        if path in expected_by_path:
            raise RuntimeError("Duplicate file path in Drive success manifest")
        expected_by_path[path] = (size, digest)

    listing = run_capture(
        ["rclone", "lsjson", remote_output, "--recursive", "--files-only"],
        heartbeat=heartbeat,
    )
    try:
        remote_entries = json.loads(listing.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("Could not parse Drive OUTPUT file inventory; refusing reuse") from None
    if not isinstance(remote_entries, list):
        raise RuntimeError("Drive OUTPUT file inventory is not a list; refusing reuse")
    actual = {}
    for item in remote_entries:
        if not isinstance(item, dict):
            raise RuntimeError("Malformed remote Drive output inventory entry")
        path = item.get("Path")
        size = item.get("Size")
        if (not isinstance(path, str) or not path or path.startswith("/")
                or "\\" in path
                or any(part in ("", ".", "..") for part in path.split("/"))
                or isinstance(size, bool) or not isinstance(size, int) or size < 0):
            raise RuntimeError("Invalid or unsafe remote Drive output inventory entry")
        if path == SUCCESS_MANIFEST_NAME:
            continue
        if path in actual:
            raise RuntimeError("Invalid or duplicate remote Drive output path")
        actual[path] = size
    if actual != {path: size for path, (size, _digest) in expected_by_path.items()}:
        raise RuntimeError("Drive OUTPUT file inventory differs from success manifest; refusing reuse")

    for path, (_size, expected_digest) in expected_by_path.items():
        actual_digest = sha256_remote_file(f"{remote_output}/{path}", heartbeat)
        if actual_digest != expected_digest:
            raise RuntimeError(f"Drive OUTPUT checksum mismatch for {path}; refusing reuse")

    counts = manifest.get("counts")
    pipeline_status = manifest.get("pipeline_status")
    if (not isinstance(counts, dict)
            or pipeline_status not in SUCCESS_PIPELINE_STATES
            or not isinstance(manifest.get("ai_verified", False), bool)):
        raise RuntimeError("Drive success manifest result metadata is invalid")
    return {
        "returncode": 0,
        "job_id": job_id,
        "pipeline_status": pipeline_status,
        "counts": counts,
        "ai_verified": manifest.get("ai_verified", False),
        "verified_drive_clips": sorted(
            path.rsplit("/", 1)[-1] for path in expected_by_path
            if path.startswith("clips/") and path.lower().endswith(".mp4")
        ),
        "output": f"OUTPUT/{job_id}/PIPELINE",
        "reconciled_existing_output": True,
    }


def report_success_with_retry(task_id: str, token: str, result: dict, retries: int = 3) -> bool:
    """Retry an uncertain success report and reconcile lost HTTP responses via task status."""
    if retries < 1:
        raise ValueError("retries must be at least 1")

    for attempt in range(retries):
        try:
            api("POST", f"/v1/agent/tasks/{task_id}/result", {
                "status": "succeeded", "lease_token": token, "result": result,
            })
            return True
        except Exception as exc:
            # A response may be lost after Bridge committed the result. Check
            # server state before retrying; never convert an uploaded success
            # into a failed task just because its acknowledgement was lost.
            try:
                current = api("GET", f"/v1/tasks/{task_id}")
                if current.get("task", {}).get("status") == "succeeded":
                    print("Task success confirmed by Bridge status after uncertain response.", flush=True)
                    return True
            except Exception as status_exc:
                print(
                    f"RESULT STATUS CHECK {attempt + 1}/{retries} failed: "
                    f"{type(status_exc).__name__}: {status_exc}",
                    file=sys.stderr,
                    flush=True,
                )

            print(
                f"RESULT REPORT RETRY {attempt + 1}/{retries}: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            if attempt + 1 < retries:
                time.sleep(min(2 ** attempt, 8))

    return False


def is_retryable_failure(exc: Exception) -> bool:
    """Retry only errors with concrete evidence of a transient condition."""
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, ConnectionError, subprocess.TimeoutExpired)):
            return True
        if isinstance(reason, OSError):
            if isinstance(reason, socket.gaierror) and reason.errno == socket.EAI_AGAIN:
                return True
            transient_url_errnos = {
                errno.EAGAIN, errno.EINTR, errno.ETIMEDOUT, errno.ECONNRESET,
                errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH,
                errno.ENETDOWN,
            }
            return reason.errno in transient_url_errnos
        reason_text = str(reason).lower()
        permanent_url_markers = (
            "certificate verify failed", "certificate verification failed",
            "self signed certificate", "unknown certificate authority",
            "x509: certificate signed by unknown authority",
            "name or service not known", "no such host",
        )
        if any(marker in reason_text for marker in permanent_url_markers):
            return False
        transient_url_markers = (
            "temporary dns failure", "temporary failure in name resolution",
            "timed out", "timeout", "connection reset", "connection refused",
            "network is unreachable", "temporarily unavailable", "try again",
        )
        return any(marker in reason_text for marker in transient_url_markers)
    if isinstance(exc, (TimeoutError, ConnectionError, subprocess.TimeoutExpired)):
        return True
    if isinstance(exc, FileNotFoundError):
        return False
    if isinstance(exc, RuntimeError):
        # api() converts HTTPError responses into RuntimeError. Retry only
        # status codes that indicate throttling or a transient server failure.
        match = re.search(r"\bBridge HTTP (\d{3})\b", str(exc))
        if match:
            status = int(match.group(1))
            return status in {408, 425, 429} or 500 <= status <= 599
        return False
    if isinstance(exc, OSError):
        transient_errnos = {
            errno.EAGAIN, errno.EINTR, errno.ETIMEDOUT, errno.ECONNRESET,
            errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH,
            errno.ENETDOWN,
        }
        return exc.errno in transient_errnos
    if isinstance(exc, subprocess.CalledProcessError):
        detail = " ".join(
            str(value or "") for value in (exc.stdout, exc.stderr, exc.output)
        ).lower()
        permanent_markers = (
            "unauthorized", "authentication failed", "invalid_grant",
            "permission denied", "insufficient storage", "quota exceeded",
            "no space left on device", "not found", "doesn't exist",
            "invalid configuration", "failed to create file system",
            "certificate verify failed", "certificate verification failed",
            "self signed certificate", "unknown certificate authority",
            "x509: certificate signed by unknown authority",
            "name or service not known", "no such host",
        )
        if any(marker in detail for marker in permanent_markers):
            return False
        transient_markers = (
            "timed out", "timeout", "temporarily unavailable",
            "connection reset", "connection refused", "network is unreachable",
            "could not resolve host", "failed to connect", "tls handshake",
            "try again", "temporary failure in name resolution",
            "temporary dns failure",
        )
        if any(marker in detail for marker in transient_markers):
            return True
        return False
    return False


def report_failure_with_retry(task_id: str, token: str, message: str, retries: int = 3, retryable: bool = False, attempt_count: int | None = None) -> bool:
    """Retry a failed-task report and reconcile lost acknowledgements via Bridge status."""
    if retries < 1:
        raise ValueError("retries must be at least 1")

    for attempt in range(retries):
        try:
            api("POST", f"/v1/agent/tasks/{task_id}/result", {
                "status": "failed", "lease_token": token, "error": message,
                "retryable": retryable,
            })
            return True
        except Exception as exc:
            # The Bridge may have committed the failure before its response was lost.
            try:
                current = api("GET", f"/v1/tasks/{task_id}")
                current_task = current.get("task", {})
                accepted_statuses = {"failed", "queued"} if retryable else {"failed"}
                reclaimed = (
                    retryable
                    and current_task.get("status") == "running"
                    and isinstance(attempt_count, int)
                    and current_task.get("attempt_count", 0) > attempt_count
                )
                if current_task.get("status") in accepted_statuses or reclaimed:
                    print("Task failure/retry disposition confirmed by Bridge status after uncertain response.", flush=True)
                    return True
            except Exception as status_exc:
                print(
                    f"FAILURE STATUS CHECK {attempt + 1}/{retries} failed: "
                    f"{type(status_exc).__name__}: {status_exc}",
                    file=sys.stderr,
                    flush=True,
                )

            print(
                f"FAILURE REPORT RETRY {attempt + 1}/{retries}: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            if attempt + 1 < retries:
                time.sleep(min(2 ** attempt, 8))

    return False



def write_supervisor_failure_report(task: dict, exc: Exception) -> dict:
    """Write a bounded advisory report; never execute its recommended action."""
    from scripts.ai_supervisor import supervise_event

    retryable = is_retryable_failure(exc)
    task_id = str(task.get("id") or "unknown")
    attempt_count = task.get("attempt_count", 0)
    if isinstance(attempt_count, bool) or not isinstance(attempt_count, int) or attempt_count < 0:
        attempt_count = 0

    checkpoint_available = (
        (CHECKPOINTS / task_id).is_dir()
        or (CHECKPOINT_RESTORE / task_id).is_dir()
    )
    event = {
        "stage": ACTIVE_STAGE,
        "status": "transient_error" if retryable else "fatal",
        "error": f"{type(exc).__name__}: {exc}",
        "retry_count": attempt_count,
        "max_retries": 2,
        "checkpoint_available": checkpoint_available,
    }

    advisory_router = None
    provider_keys = ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY")
    if any(os.environ.get(key, "").strip() for key in provider_keys):
        # Keep this diagnostic-only call bounded and separate from pipeline AI calls.
        old_retries = os.environ.get("AI_ROUTER_MAX_RETRIES")
        old_timeout = os.environ.get("AI_ROUTER_TIMEOUT_S")
        try:
            os.environ["AI_ROUTER_MAX_RETRIES"] = "0"
            os.environ["AI_ROUTER_TIMEOUT_S"] = "8"
            advisory_router = build_router()
        except Exception as router_exc:
            print(
                "AI Supervisor router unavailable; using local fallback: "
                + type(router_exc).__name__,
                file=sys.stderr,
                flush=True,
            )
        finally:
            if old_retries is None:
                os.environ.pop("AI_ROUTER_MAX_RETRIES", None)
            else:
                os.environ["AI_ROUTER_MAX_RETRIES"] = old_retries
            if old_timeout is None:
                os.environ.pop("AI_ROUTER_TIMEOUT_S", None)
            else:
                os.environ["AI_ROUTER_TIMEOUT_S"] = old_timeout

    decision = supervise_event(event, router=advisory_router)
    decision["stage_elapsed_seconds"] = round(
        max(0.0, time.monotonic() - ACTIVE_STAGE_STARTED), 3
    )
    decision["bridge_retryable"] = retryable
    decision["automatic_recovery_executed"] = False

    reports_dir = WORK / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / "supervisor_report.json"
    report_path.write_text(
        json.dumps(decision, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        "AI Supervisor advisory:",
        json.dumps({
            "stage": decision["stage"],
            "action": decision["action"],
            "reason_code": decision["reason_code"],
            "assistant_provider": decision.get("assistant_provider", "local_fallback"),
            "report": str(report_path),
        }, ensure_ascii=False),
        flush=True,
    )
    return decision


def process(task: dict, heartbeat: Heartbeat) -> dict:
    set_active_stage("task_validation")
    video_name, job_id, language, max_clips = validate_task_payload(task)

    INPUT.mkdir(parents=True, exist_ok=True)
    out_dir = OUTPUT / job_id / "PIPELINE"
    out_dir.mkdir(parents=True, exist_ok=True)
    video_path = INPUT / video_name
    audio_path = INPUT / "audio.wav"
    srt_path = out_dir / "transcript.srt"
    txt_path = out_dir / "transcript.txt"

    remote_source = f"{DRIVE_ROOT}INPUT/{video_name}"
    remote_output = f"{DRIVE_ROOT}OUTPUT/{job_id}/PIPELINE"

    # Check the destination before downloading a potentially large source file.
    # Existing output is not trusted or overwritten: after hashing the source,
    # reconcile its manifest and every remote byte before deciding whether it
    # can be reused. Recheck after download to catch an external writer race.
    output_preexisting = remote_output_exists(job_id, heartbeat)
    heartbeat.check()
    set_active_stage("source_download")
    ensure_local_space_for_source(remote_source, heartbeat=heartbeat)
    heartbeat.check()
    run_command([
        "rclone", "copyto",
        remote_source, str(video_path),
    ], heartbeat=heartbeat)
    heartbeat.check()
    source_sha256 = sha256_file(video_path, heartbeat)
    if output_preexisting or remote_output_exists(job_id, heartbeat):
        # Retry path: verify task identity, source identity, exact inventory and
        # SHA-256 of every remote file before reusing any prior result.
        return reconcile_existing_output(
            str(task.get("id")), job_id, source_sha256, remote_output, heartbeat,
        )

    set_active_stage("source_validation")
    source_media = probe_source_media(video_path, heartbeat)
    print("Source media preflight:", json.dumps(source_media), flush=True)

    set_active_stage("transcription_checkpoint")
    from scripts.transcription_checkpoint import (
        restore_transcription_checkpoint, write_transcription_checkpoint,
    )
    checkpoint_restored = restore_transcription_checkpoint(
        CHECKPOINT_RESTORE, str(task.get("id")), job_id, source_sha256, language,
        srt_path, txt_path,
    )
    if checkpoint_restored:
        print("Restored verified Whisper transcription checkpoint; skipping audio extraction and transcription.", flush=True)
        # Re-publish verified inputs into this run's checkpoint artifact so
        # recovery can be chained across multiple interrupted attempts.
        write_transcription_checkpoint(
            CHECKPOINTS, str(task.get("id")), job_id, source_sha256,
            language, srt_path, txt_path,
        )
        whisper_report = {
            "model": "large-v3-turbo", "language": language,
            "language_probability": None, "segment_count": None,
            "status": "success", "restored_from_checkpoint": True,
        }
    else:
        run_command([
            "ffmpeg", "-y", "-i", str(video_path), "-vn",
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(audio_path),
        ], heartbeat=heartbeat)
        heartbeat.check()
        set_active_stage("whisper_transcription")
        whisper_report = transcribe(audio_path, srt_path, txt_path, language, heartbeat)
        write_transcription_checkpoint(
            CHECKPOINTS, str(task.get("id")), job_id, source_sha256,
            language, srt_path, txt_path,
        )
        whisper_report["restored_from_checkpoint"] = False
    whisper_report["source_media"] = source_media
    (out_dir / "whisper_report.json").write_text(
        json.dumps(whisper_report, indent=2), encoding="utf-8"
    )
    heartbeat.check()

    set_active_stage("analysis_and_render")
    router = build_router()
    from scripts.pipeline.full_pipeline import run_pipeline
    with stage_timeout("Clip analysis and rendering", PIPELINE_TIMEOUT_SECONDS, heartbeat):
        report = run_pipeline(
            video_path=video_path,
            transcript_srt_path=srt_path,
            output_dir=out_dir,
            router=router,
            job_id=job_id,
            max_clips=max_clips,
            checkpoint_dir=CHECKPOINTS / job_id,
            checkpoint_restore_dir=CHECKPOINT_RESTORE / job_id,
            checkpoint_identity={
                "task_id": str(task.get("id")),
                "source_sha256": source_sha256,
            },
        )
    heartbeat.check()

    # Refuse to upload failed/incomplete results; only successful final outputs
    # may consume Drive storage.
    set_active_stage("output_quality_control")
    status = require_successful_pipeline(report)
    heartbeat.check()
    expected_clips = report["counts"]["clips_rendered"]
    verified_local_clips = verify_local_clips(out_dir, expected_clips, heartbeat)
    heartbeat.check()

    set_active_stage("drive_publication_preflight")
    # Recheck the destination immediately before upload. The initial check
    # avoids wasted compute; this second check narrows the external-writer race.
    if remote_output_exists(job_id, heartbeat):
        raise RuntimeError(
            f"Drive OUTPUT job appeared during processing: {job_id}; refusing to upload"
        )

    # Check quota immediately before writing anything to Drive. Never delete
    # existing INPUT or OUTPUT files to make room automatically.
    ensure_drive_space(out_dir, heartbeat=heartbeat)
    set_active_stage("drive_upload")
    run_command_with_heartbeat(
        ["rclone", "copy", str(out_dir), remote_output, "--stats", "10s"],
        heartbeat,
    )
    heartbeat.check()
    verified_clips = verify_drive_upload(out_dir, remote_output, len(verified_local_clips), heartbeat)
    heartbeat.check()
    manifest = build_success_manifest(
        str(task.get("id")), job_id, source_sha256, report, out_dir, heartbeat,
    )
    publish_success_manifest(manifest, out_dir, remote_output, heartbeat)
    return {
        "returncode": 0,
        "job_id": job_id,
        "pipeline_status": status,
        "counts": report.get("counts", {}),
        "ai_verified": report.get("ai_verified", False),
        "verified_drive_clips": verified_clips,
        "output": f"OUTPUT/{job_id}/PIPELINE",
    }


def expected_task_id_from_env() -> str | None:
    """Return a validated task ID when a workflow requires an exact claim."""
    value = os.environ.get("CLOUD_AGENT_TASK_ID", "").strip()
    if not value:
        return None
    if not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        value,
        re.IGNORECASE,
    ):
        raise ValueError("CLOUD_AGENT_TASK_ID must be a Bridge UUID")
    return value


def main() -> int:
    expected_task_id = expected_task_id_from_env()
    poll_payload = {
        "agent_id": AGENT_ID,
        "actions": ["process"],
    }
    if expected_task_id:
        poll_payload["task_id"] = expected_task_id
    response = api("POST", "/v1/agent/poll", poll_payload)
    task = response.get("task")
    if not task:
        if expected_task_id:
            raise RuntimeError(
                f"Requested task {expected_task_id} was not available to claim; refusing to report a false success."
            )
        print("Queue empty; no process task claimed.")
        return 0

    task_id, token = task.get("id"), task.get("lease_token")
    if not isinstance(task_id, str) or not isinstance(token, str):
        raise RuntimeError("Bridge claim omitted task ID or lease token")
    if expected_task_id and task_id != expected_task_id:
        raise RuntimeError("Bridge returned a task different from the requested task ID")

    print("Claimed process task:", task_id)
    heartbeat = Heartbeat(task_id, token)
    heartbeat.start()
    try:
        set_active_stage("runtime_setup")
        prepare_runtime(heartbeat)
        result = process(task, heartbeat)
        heartbeat.close()
        if not report_success_with_retry(task_id, token, result):
            print(
                "OUTPUT UPLOADED AND VERIFIED, BUT BRIDGE SUCCESS ACKNOWLEDGEMENT "
                "IS UNKNOWN; leaving lease recovery to Bridge without overwriting Drive.",
                file=sys.stderr,
                flush=True,
            )
            return 2
        print("Task completed:", task_id, result)
        return 0
    except LeaseLost:
        print("Lease lost; task result was not submitted.", file=sys.stderr)
        return 2
    except Exception as exc:
        try:
            write_supervisor_failure_report(task, exc)
        except Exception as supervisor_exc:
            print(
                "AI Supervisor report failed; preserving original task failure: "
                + type(supervisor_exc).__name__,
                file=sys.stderr,
                flush=True,
            )
        try:
            heartbeat.close()
        except LeaseLost:
            print("Lease lost while handling failure; no result submitted.", file=sys.stderr)
            return 2
        message = f"{type(exc).__name__}: {exc}"[:300]
        retryable = is_retryable_failure(exc)
        if not report_failure_with_retry(
            task_id, token, message, retryable=retryable,
            attempt_count=task.get("attempt_count"),
        ):
            print(
                "TASK FAILED LOCALLY, BUT BRIDGE FAILURE ACKNOWLEDGEMENT IS UNKNOWN; "
                "leaving lease recovery to Bridge.",
                file=sys.stderr,
                flush=True,
            )
            return 2
        print("Task failed:", message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "scripts" / "pipeline"))
    sys.exit(main())
