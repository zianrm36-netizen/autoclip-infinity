#!/usr/bin/env python3
"""Fixture-based tests for story_analyzer v3.3 (quality gate) — anti over-fit verification."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
FIXTURES = THIS_DIR / "fixtures"
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import story_analyzer as sa


def run_analyzer(srt_path: Path) -> dict:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out.json"
        old_argv = sys.argv
        sys.argv = ["story_analyzer.py", str(srt_path), "--output", str(out)]
        try:
            sa.main()
        finally:
            sys.argv = old_argv
        return json.loads(out.read_text())


class TestCookingTutorialFixture(unittest.TestCase):
    """Non-motor topic — verify analyzer works on completely different content."""

    @classmethod
    def setUpClass(cls):
        cls.data = run_analyzer(FIXTURES / "cooking_tutorial.srt")

    def test_version(self):
        self.assertEqual(self.data["analyzer_version"], "3.3")

    def test_all_categories_populated(self):
        for cat in ("HOOK", "ATTENTION", "REVEAL", "PAYOFF", "CTA"):
            self.assertGreaterEqual(
                self.data["category_summary"].get(cat, 0), 1,
                f"category {cat} missing on cooking fixture",
            )

    def test_has_complete_sequence(self):
        self.assertGreaterEqual(self.data["sequence_count"], 1)
        complete = [s for s in self.data["story_sequences"] if s["sequence_complete"]]
        self.assertGreaterEqual(len(complete), 1)


class TestTechReviewMixedFixture(unittest.TestCase):
    """Mixed Indonesian + English — verify analyzer works on non-pure Indonesian."""

    @classmethod
    def setUpClass(cls):
        cls.data = run_analyzer(FIXTURES / "tech_review_mixed.srt")

    def test_version(self):
        self.assertEqual(self.data["analyzer_version"], "3.3")

    def test_core_categories_present(self):
        for cat in ("HOOK", "REVEAL", "PAYOFF", "CTA"):
            self.assertGreaterEqual(
                self.data["category_summary"].get(cat, 0), 1,
                f"category {cat} missing on mixed-language fixture",
            )

    def test_candidate_count_reasonable(self):
        self.assertGreaterEqual(self.data["candidate_count"], 4)


class TestShortVlogFixture(unittest.TestCase):
    """Very short SRT — verify no crash and minimal detection."""

    @classmethod
    def setUpClass(cls):
        cls.data = run_analyzer(FIXTURES / "short_vlog.srt")

    def test_version(self):
        self.assertEqual(self.data["analyzer_version"], "3.3")

    def test_minimal_detection(self):
        self.assertGreaterEqual(self.data["candidate_count"], 2)
        self.assertGreaterEqual(self.data["category_summary"].get("HOOK", 0), 1)
        self.assertGreaterEqual(self.data["category_summary"].get("CTA", 0), 1)
