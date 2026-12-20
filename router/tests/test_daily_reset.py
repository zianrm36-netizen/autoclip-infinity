"""Daily reset scheduler tests (M3.2)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from router import AIClipRouter, ProviderStatus, RouterConfig
from router.adapters import MockAdapter, ok_response
from router.persistence import load_state


def mk_router(order, adapters, state_path=None):
    cfg = RouterConfig(order=order, max_retries=1, timeout_s=5.0)
    return AIClipRouter(adapters, cfg, state_path=state_path)


class TestDailyReset(unittest.TestCase):
    def test_first_call_sets_day_but_not_counted(self):
        m = MockAdapter("groq", [ok_response("hi", 10)])
        r = mk_router(["groq"], {"groq": m})
        self.assertEqual(r.states["groq"].last_reset_day, "")
        count = r.maybe_daily_reset("2026-12-20")
        self.assertEqual(count, 0)  # first-time, prev == ""
        self.assertEqual(r.states["groq"].last_reset_day, "2026-12-20")

    def test_same_day_no_double_reset(self):
        m = MockAdapter("groq", [ok_response("hi", 10)])
        r = mk_router(["groq"], {"groq": m})
        r.maybe_daily_reset("2026-12-20")
        r.states["groq"].quota_hits_today = 3
        count = r.maybe_daily_reset("2026-12-20")
        self.assertEqual(count, 0)
        self.assertEqual(r.states["groq"].quota_hits_today, 3)

    def test_day_change_resets_quota_counter(self):
        m = MockAdapter("groq", [ok_response("hi", 10)])
        r = mk_router(["groq"], {"groq": m})
        r.states["groq"].last_reset_day = "2026-12-19"
        r.states["groq"].quota_hits_today = 5
        count = r.maybe_daily_reset("2026-12-20")
        self.assertEqual(count, 1)
        self.assertEqual(r.states["groq"].quota_hits_today, 0)
        self.assertEqual(r.states["groq"].last_reset_day, "2026-12-20")

    def test_day_change_reopens_quota_open_provider(self):
        m = MockAdapter("groq", [ok_response("hi", 10)])
        r = mk_router(["groq"], {"groq": m})
        st = r.states["groq"]
        st.last_reset_day = "2026-12-19"
        st.mark_open(3600, "quota exhausted")
        st.failure_count = 3
        self.assertEqual(st.status, ProviderStatus.OPEN)
        r.maybe_daily_reset("2026-12-20")
        self.assertEqual(st.status, ProviderStatus.HEALTHY)
        self.assertEqual(st.cooldown_until, 0.0)
        self.assertEqual(st.failure_count, 0)

    def test_day_change_does_not_reopen_non_quota_open(self):
        m = MockAdapter("groq", [ok_response("hi", 10)])
        r = mk_router(["groq"], {"groq": m})
        st = r.states["groq"]
        st.last_reset_day = "2026-12-19"
        st.mark_open(3600, "rate_limit")
        st.quota_hits_today = 5
        r.maybe_daily_reset("2026-12-20")
        # Not quota-OPEN — status remains OPEN
        self.assertEqual(st.status, ProviderStatus.OPEN)
        # quota counter reset anyway
        self.assertEqual(st.quota_hits_today, 0)

    def test_route_call_auto_resets(self):
        m = MockAdapter("groq", [ok_response("hi", 10)])
        r = mk_router(["groq"], {"groq": m})
        st = r.states["groq"]
        st.last_reset_day = "2020-01-01"
        st.quota_hits_today = 7
        r.route_call([{"role": "user", "content": "x"}])
        self.assertEqual(st.quota_hits_today, 0)
        self.assertNotEqual(st.last_reset_day, "2020-01-01")

    def test_persist_after_reset(self):
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "state.json"
            m = MockAdapter("groq", [ok_response("hi", 10)])
            r = mk_router(["groq"], {"groq": m}, state_path=state_file)
            r.states["groq"].last_reset_day = "2026-12-19"
            r.maybe_daily_reset("2026-12-20")
            r._persist()
            loaded = load_state(state_file)
            self.assertEqual(loaded["groq"].last_reset_day, "2026-12-20")
