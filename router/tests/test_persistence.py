"""Persistence tests — state save/load + restart simulation."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from router import AIClipRouter, ProviderStatus, RouterConfig
from router.adapters import MockAdapter, error_response, ok_response
from router.persistence import load_state


def mk_router(order, adapters, state_path=None):
    cfg = RouterConfig(order=order, max_retries=1, timeout_s=5.0)
    return AIClipRouter(adapters, cfg, state_path=state_path)


class TestPersistence(unittest.TestCase):
    def test_no_state_path_no_file(self):
        with tempfile.TemporaryDirectory() as td:
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, state_path=None)
            r.route_call([{"role": "user", "content": "x"}])
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_state_file_created_after_route_call(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "state.json"
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, state_path=state_file)
            self.assertFalse(state_file.exists())
            r.route_call([{"role": "user", "content": "x"}])
            self.assertTrue(state_file.exists())

    def test_restart_preserves_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "state.json"
            m1 = MockAdapter("groq", [error_response(401, "auth_error")])
            m2 = MockAdapter("gemini", [ok_response("gem_ok", 10)])
            r1 = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2}, state_path=state_file)
            resp1 = r1.route_call([{"role": "user", "content": "x"}])
            self.assertTrue(resp1.ok)
            self.assertEqual(r1.states["groq"].status, ProviderStatus.DISABLED)

            # Simulate restart: new router + new adapters, same state file
            m1b = MockAdapter("groq", [ok_response("should_not_be_called", 10)])
            m2b = MockAdapter("gemini", [ok_response("gem_ok2", 10)])
            r2 = mk_router(["groq", "gemini"], {"groq": m1b, "gemini": m2b}, state_path=state_file)
            self.assertEqual(r2.states["groq"].status, ProviderStatus.DISABLED)
            resp2 = r2.route_call([{"role": "user", "content": "x"}])
            self.assertTrue(resp2.ok)
            self.assertEqual(resp2.content, "gem_ok2")
            # groq adapter never called (was DISABLED)
            self.assertEqual(len(m1b.calls), 0)

    def test_restart_preserves_quota_counter(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "state.json"
            m1 = MockAdapter("groq", [error_response(429, "quota", retry_after_s=60.0)])
            m2 = MockAdapter("gemini", [ok_response("gem_ok", 10)])
            r1 = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2}, state_path=state_file)
            r1.route_call([{"role": "user", "content": "x"}])
            self.assertEqual(r1.states["groq"].quota_hits_today, 1)

            r2 = mk_router(
                ["groq", "gemini"],
                {"groq": MockAdapter("groq", []), "gemini": MockAdapter("gemini", [])},
                state_path=state_file,
            )
            self.assertEqual(r2.states["groq"].quota_hits_today, 1)
            self.assertEqual(r2.states["groq"].status, ProviderStatus.OPEN)

    def test_corrupt_state_file_graceful(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "state.json"
            state_file.write_text("not valid json {{{")
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, state_path=state_file)
            self.assertEqual(r.states["groq"].status, ProviderStatus.HEALTHY)
            resp = r.route_call([{"role": "user", "content": "x"}])
            self.assertTrue(resp.ok)

    def test_persist_after_success(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "state.json"
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, state_path=state_file)
            r.route_call([{"role": "user", "content": "x"}])
            loaded = load_state(state_file)
            self.assertIn("groq", loaded)
            self.assertEqual(loaded["groq"].status, ProviderStatus.HEALTHY)
            self.assertGreater(loaded["groq"].last_success_ts, 0)
