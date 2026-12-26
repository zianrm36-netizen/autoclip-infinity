#!/usr/bin/env python3
"""Fixture-based tests for structure-first story_analyzer v4.0 — anti over-fit verification."""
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
        self.assertEqual(self.data["analyzer_version"], "4.0")

    def test_structured_candidates_have_four_stage_schema(self):
        self.assertGreaterEqual(self.data["candidate_count"], 1)
        for item in self.data["candidates"]:
            self.assertEqual(item["tipe"], "harp")
            self.assertEqual(set(item["segmen"]), {"hook", "attention", "reveal", "payoff"})
            self.assertTrue(item["harp_eligible"])
            self.assertTrue(25 <= item["duration_seconds"] <= 60)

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
        self.assertEqual(self.data["analyzer_version"], "4.0")

    def test_structured_harp_candidates(self):
        self.assertGreaterEqual(self.data["candidate_count"], 1)
        self.assertTrue(all(item["tipe"] == "harp" for item in self.data["candidates"]))

    def test_candidate_count_reasonable(self):
        self.assertGreaterEqual(self.data["candidate_count"], 1)


class TestShortVlogFixture(unittest.TestCase):
    """Very short SRT — verify no crash and minimal detection."""

    @classmethod
    def setUpClass(cls):
        cls.data = run_analyzer(FIXTURES / "short_vlog.srt")

    def test_version(self):
        self.assertEqual(self.data["analyzer_version"], "4.0")

    def test_short_source_is_not_forced_into_25_second_clip(self):
        self.assertEqual(self.data["candidate_count"], 0)
        self.assertGreaterEqual(self.data["quality_gate"]["rejected"], 1)
