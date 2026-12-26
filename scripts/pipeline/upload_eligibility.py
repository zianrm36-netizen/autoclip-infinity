#!/usr/bin/env python3
"""Fail-closed eligibility check before publishing full-pipeline output to Drive."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


class UploadEligibilityError(ValueError):
    """Raised when a pipeline report is not safe to publish as a finished result."""


def validate_upload_report(report: Any) -> dict[str, Any]:
    if not isinstance(report, dict):
        raise UploadEligibilityError("pipeline report must be a JSON object")

    if report.get("status") != "completed":
        raise UploadEligibilityError(
            f"only status='completed' is uploadable; got {report.get('status')!r}"
        )

    if report.get("ai_verified") is not True:
        raise UploadEligibilityError("AI verification must be explicitly successful")

    counts = report.get("counts")
    if not isinstance(counts, dict):
        raise UploadEligibilityError("pipeline report is missing clip counts")

    rendered = counts.get("clips_rendered")
    failed = counts.get("clips_failed")
    if isinstance(rendered, bool) or not isinstance(rendered, int) or rendered < 1:
        raise UploadEligibilityError("at least one successfully rendered clip is required")
    if isinstance(failed, bool) or not isinstance(failed, int) or failed != 0:
        raise UploadEligibilityError("failed clips must be zero before Drive publication")

    clips = report.get("clips")
    if not isinstance(clips, list) or len(clips) != rendered:
        raise UploadEligibilityError("rendered clip inventory does not match the report count")
    if any(not isinstance(clip, dict) or clip.get("ok") is not True for clip in clips):
        raise UploadEligibilityError("every rendered clip must have an explicit ok=true result")

    quality = report.get("quality_control")
    if not isinstance(quality, dict) or quality.get("status") != "passed":
        raise UploadEligibilityError("adaptive quality control must explicitly pass before Drive publication")
    quality_clips = quality.get("clips")
    if not isinstance(quality_clips, list) or len(quality_clips) != rendered:
        raise UploadEligibilityError("quality-control clip inventory does not match rendered clip count")
    for clip, quality_clip in zip(clips, quality_clips):
        if not isinstance(quality_clip, dict) or quality_clip.get("status") != "passed":
            raise UploadEligibilityError("every rendered clip must pass adaptive quality control")
        if quality_clip.get("filename") != clip.get("filename"):
            raise UploadEligibilityError("quality-control clip identity does not match rendered output")

    return {
        "eligible": True,
        "status": "completed",
        "ai_verified": True,
        "clips_rendered": rendered,
        "clips_failed": 0,
        "quality_control": "passed",
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("Usage: validate_upload_eligibility.py <pipeline_report.json>", file=sys.stderr)
        return 2
    try:
        report = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        result = validate_upload_report(report)
    except (OSError, json.JSONDecodeError, UploadEligibilityError) as exc:
        print(f"DRIVE UPLOAD BLOCKED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
