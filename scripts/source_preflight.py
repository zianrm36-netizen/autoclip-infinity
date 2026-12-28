#!/usr/bin/env python3
"""Shared, fail-closed source preflight for the full pipeline workflow."""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.cloud_runner import (  # noqa: E402
    ensure_local_space_for_source,
    probe_source_media,
    sha256_file,
)


def validate_remote_source(remote_path: str) -> dict:
    prefix = "gdrive:INPUT/"
    filename = remote_path[len(prefix):] if remote_path.startswith(prefix) else ""
    if (
        not filename
        or filename in {".", ".."}
        or Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
    ):
        raise ValueError("Remote source must be one exact filename inside gdrive:INPUT")
    # Keep Cloud Runner diagnostics off stdout so callers can parse the JSON report.
    with contextlib.redirect_stdout(sys.stderr):
        free_bytes, source_size = ensure_local_space_for_source(remote_path)
    if source_size <= 0:
        raise RuntimeError("Source file is empty; refusing download")
    return {
        "status": "capacity_ready",
        "source_file": filename,
        "size_bytes": source_size,
        "local_free_bytes": free_bytes,
    }


def validate_local_source(source_path: Path) -> dict:
    source = source_path.resolve()
    if not source.is_file():
        raise RuntimeError("Downloaded source is missing; refusing processing")
    size = source.stat().st_size
    if size <= 0:
        raise RuntimeError("Downloaded source is empty; refusing processing")
    media = probe_source_media(source)
    return {
        "status": "valid",
        "source_file": source.name,
        "size_bytes": size,
        "sha256": sha256_file(source),
        "media": media,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--remote", help="Exact gdrive:INPUT/<filename> source to capacity-check")
    mode.add_argument("--local", type=Path, help="Downloaded local source to probe and hash")
    parser.add_argument("--report", type=Path, help="Optional JSON report destination (local mode only)")
    parser.add_argument("--quiet", action="store_true", help="Suppress source metadata in public workflow logs")
    args = parser.parse_args()

    if args.report and args.remote:
        parser.error("--report is only valid with --local")

    report = validate_remote_source(args.remote) if args.remote else validate_local_source(args.local)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered + "\n", encoding="utf-8")
    if not args.quiet:
        print(rendered)
    else:
        print("SOURCE_PREFLIGHT_OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        quiet = "--quiet" in sys.argv[1:]
        detail = type(exc).__name__ if quiet else f"{type(exc).__name__}: {exc}"
        print(f"SOURCE PREFLIGHT FAILED: {detail}", file=sys.stderr)
        raise SystemExit(1)
