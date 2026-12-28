from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess

from scripts.pipeline import campaign_brief_ingest as ingest


class CampaignBriefIngestTests(unittest.TestCase):
    def test_extracts_plain_text_and_caps_content(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.txt"
            path.write_text("Must include Honda ADV 150.\nDo not mention unsupported claims.", encoding="utf-8")
            result = ingest.extract_campaign_brief(path)
        self.assertEqual(result["method"], "plain_text")
        self.assertIn("Honda ADV 150", result["text"])

    def test_real_tesseract_ocr_extracts_campaign_text_from_generated_image(self):
        import shutil
        if not shutil.which("ffmpeg") or not shutil.which("tesseract"):
            self.skipTest("FFmpeg and Tesseract are required for real OCR integration")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.png"
            font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
            if not font.is_file():
                self.skipTest("DejaVu Sans test font is unavailable")
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=white:s=1400x500",
                "-vf", f"drawtext=fontfile={font}:text='MUST INCLUDE HONDA ADV 150':fontcolor=black:fontsize=72:x=(w-text_w)/2:y=(h-text_h)/2",
                "-frames:v", "1", str(path),
            ], check=True, capture_output=True, text=True)
            result = ingest.extract_campaign_brief(path)
        self.assertEqual(result["method"], "image_ocr")
        self.assertIn("HONDA ADV 150", result["text"].upper())

    def test_extracts_image_with_free_ocr_tool(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.png"
            path.write_bytes(b"synthetic-image")
            completed = subprocess.CompletedProcess(["tesseract"], 0, "Must include #Honda", "")
            with patch.object(ingest, "_run", return_value=completed) as run:
                result = ingest.extract_campaign_brief(path)
        self.assertEqual(result["method"], "image_ocr")
        self.assertIn("#Honda", result["text"])
        self.assertIn("ind+eng", run.call_args.args[0])

    def test_text_pdf_page_count_is_checked_before_text_is_returned(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.pdf"
            path.write_bytes(b"synthetic-pdf")
            responses = [
                subprocess.CompletedProcess(["pdfinfo"], 0, "Pages: 2\n", ""),
                subprocess.CompletedProcess(["pdftotext"], 0, "Campaign brief " + "X" * 100, ""),
            ]
            with patch.object(ingest, "_run", side_effect=responses):
                text, method, pages = ingest._extract_pdf(path)
        self.assertEqual(method, "pdftotext")
        self.assertEqual(pages, 2)
        self.assertIn("Campaign brief", text)

    def test_extracts_pdf_text_or_ocr_report(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.pdf"
            path.write_bytes(b"synthetic-pdf")
            with patch.object(ingest, "_extract_pdf", return_value=("Must include Honda ADV 150", "pdf_ocr", 2)):
                result = ingest.extract_campaign_brief(path)
        self.assertEqual(result["method"], "pdf_ocr")
        self.assertEqual(result["pages_processed"], 2)

    def test_rejects_unsupported_extension(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.docx"
            path.write_bytes(b"document")
            with self.assertRaisesRegex(ValueError, "unsupported"):
                ingest.extract_campaign_brief(path)

    def test_rejects_oversized_brief(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.txt"
            path.write_bytes(b"x" * (ingest.MAX_BRIEF_BYTES + 1))
            with self.assertRaisesRegex(ValueError, "exceeds"):
                ingest.extract_campaign_brief(path)

    def test_rejects_empty_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "brief.txt"
            path.write_text("   ", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no extractable text"):
                ingest.extract_campaign_brief(path)

    def test_rejects_pdf_over_page_limit(self):
        with patch.object(ingest, "_run", return_value=subprocess.CompletedProcess(
            ["pdfinfo"], 0, "Pages: 11\n", ""
        )):
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "brief.pdf"
                path.write_bytes(b"pdf")
                with self.assertRaisesRegex(ValueError, "10 pages"):
                    ingest._extract_pdf(path)


if __name__ == "__main__":
    unittest.main()
