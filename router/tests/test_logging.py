"""Log file output tests (M3.3)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from router import AIClipRouter, RouterConfig, get_log_file, set_log_file
from router.adapters import MockAdapter, error_response, ok_response


def mk_router(order, adapters, log_file=None, state_path=None):
    cfg = RouterConfig(order=order, max_retries=1, timeout_s=5.0, log_file=log_file)
    return AIClipRouter(adapters, cfg, state_path=state_path)


class TestLogging(unittest.TestCase):
    def setUp(self):
        set_log_file(None)

    def tearDown(self):
        set_log_file(None)

    def test_no_log_file_no_file_created(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "logs" / "router.log"
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, log_file=None)
            r.route_call([{"role": "user", "content": "x"}])
            self.assertFalse(log_path.exists())

    def test_log_file_created_and_contains_events(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "router.log"
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, log_file=str(log_path))
            r.route_call([{"role": "user", "content": "x"}])
            self.assertTrue(log_path.exists())
            lines = log_path.read_text().strip().split("\n")
            self.assertGreater(len(lines), 0)
            events = [json.loads(l)["event"] for l in lines]
            self.assertIn("call_start", events)
            self.assertIn("call_ok", events)

    def test_log_file_captures_switch(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "router.log"
            m1 = MockAdapter("groq", [error_response(429, "quota", retry_after_s=60.0)])
            m2 = MockAdapter("gemini", [ok_response("ok", 10)])
            r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2}, log_file=str(log_path))
            r.route_call([{"role": "user", "content": "x"}])
            lines = log_path.read_text().strip().split("\n")
            events = [json.loads(l)["event"] for l in lines]
            self.assertIn("switch", events)
            switch_line = [json.loads(l) for l in lines if json.loads(l)["event"] == "switch"][0]
            self.assertEqual(switch_line["provider"], "groq")
            self.assertEqual(switch_line["http_status"], 429)

    def test_log_file_auto_creates_parent_dir(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "nested" / "dir" / "router.log"
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, log_file=str(log_path))
            r.route_call([{"role": "user", "content": "x"}])
            self.assertTrue(log_path.exists())

    def test_set_log_file_none_disables(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "router.log"
            set_log_file(str(log_path))
            self.assertEqual(get_log_file(), log_path)
            set_log_file(None)
            self.assertIsNone(get_log_file())

    def test_log_file_persists_across_route_calls(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "router.log"
            m = MockAdapter("groq", [ok_response("hi", 10), ok_response("hi2", 10)])
            r = mk_router(["groq"], {"groq": m}, log_file=str(log_path))
            r.route_call([{"role": "user", "content": "x"}])
            size_after_1 = log_path.stat().st_size
            r.route_call([{"role": "user", "content": "x"}])
            size_after_2 = log_path.stat().st_size
            self.assertGreater(size_after_2, size_after_1)
