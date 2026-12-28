"""Free, bounded extraction of text campaign briefs from Drive INPUT files."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

SUPPORTED_BRIEF_EXTENSIONS = {".txt", ".md", ".pdf", ".png", ".jpg", ".jpeg", ".webp"}
MAX_BRIEF_BYTES = 15 * 1024 * 1024
MAX_BRIEF_CHARS = 30000
MAX_PDF_PAGES = 10


def _run(command: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError(f"required free extraction tool is unavailable: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"campaign brief extraction timed out: {command[0]}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown extraction error")[-300:]
        raise RuntimeError(f"campaign brief extraction failed ({command[0]}): {detail}")
    return result


def _limit_text(text: str) -> str:
    cleaned = "\n".join(line.rstrip() for line in text.replace("\x00", "").splitlines()).strip()
    if not cleaned:
        raise ValueError("campaign brief contains no extractable text")
    if len(cleaned) > MAX_BRIEF_CHARS:
        cleaned = cleaned[:MAX_BRIEF_CHARS]
    return cleaned


def _extract_pdf(path: Path) -> tuple[str, str, int | None]:
    info = _run(["pdfinfo", str(path)], timeout=20).stdout
    pages = None
    for line in info.splitlines():
        if line.lower().startswith("pages:"):
            try:
                pages = int(line.split(":", 1)[1].strip())
            except ValueError:
                pages = None
            break
    if pages is not None and pages > MAX_PDF_PAGES:
        raise ValueError(f"campaign PDF exceeds {MAX_PDF_PAGES} pages")

    text_result = _run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], timeout=45)
    text = text_result.stdout.strip()
    if len(text) >= 80:
        return text, "pdftotext", pages

    page_limit = min(pages or MAX_PDF_PAGES, MAX_PDF_PAGES)
    with tempfile.TemporaryDirectory(prefix="autoclip-brief-ocr-") as temp_dir:
        prefix = Path(temp_dir) / "page"
        _run([
            "pdftoppm", "-f", "1", "-l", str(page_limit), "-png", "-r", "160",
            str(path), str(prefix),
        ], timeout=60)
        pages_text = []
        for image_path in sorted(Path(temp_dir).glob("page-*.png")):
            pages_text.append(_run([
                "tesseract", str(image_path), "stdout", "-l", "ind+eng", "--psm", "6",
            ], timeout=15).stdout)
    return "\n".join(pages_text), "pdf_ocr", page_limit


def extract_campaign_brief(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise ValueError("campaign brief must be a regular local file")
    if source.suffix.lower() not in SUPPORTED_BRIEF_EXTENSIONS:
        raise ValueError("unsupported campaign brief format")
    if source.stat().st_size > MAX_BRIEF_BYTES:
        raise ValueError(f"campaign brief exceeds {MAX_BRIEF_BYTES} bytes")

    suffix = source.suffix.lower()
    pages = None
    if suffix in {".txt", ".md"}:
        text, method = source.read_text(encoding="utf-8-sig"), "plain_text"
    elif suffix == ".pdf":
        text, method, pages = _extract_pdf(source)
    else:
        text = _run([
            "tesseract", str(source), "stdout", "-l", "ind+eng", "--psm", "6",
        ], timeout=60).stdout
        method = "image_ocr"

    cleaned = _limit_text(text)
    return {
        "text": cleaned,
        "method": method,
        "source_name": source.name,
        "source_bytes": source.stat().st_size,
        "pages_processed": pages,
        "characters": len(cleaned),
        "max_characters": MAX_BRIEF_CHARS,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    result = extract_campaign_brief(args.input)
    Path(args.output).write_text(result["text"], encoding="utf-8")
    Path(args.report).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "text"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
