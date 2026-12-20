"""Full test suite T1-T12 (from docs/FAILOVER_DESIGN.md)."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from router import (
    AIClipRouter,
    AllProvidersExhausted,
    ProviderStatus,
    RouterConfig,
    RouterFatal,
)
from router.adapters import MockAdapter, error_response, ok_response


def mk_router(order, adapters, max_retries=1):
    cfg = RouterConfig(order=order, max_retries=max_retries, timeout_s=5.0)
    return AIClipRouter(adapters, cfg)


class TestRouterT1toT6(unittest.TestCase):
    def test_T1_happy_path(self):
        m1 = MockAdapter("groq", [ok_response("hello", 10)])
        r = mk_router(["groq"], {"groq": m1})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "hello")

    @patch("router.core.time.sleep", return_value=None)
    def test_T2_429_short_retry(self, _sleep):
        m1 = MockAdapter("groq", [
            error_response(429, "rate_limit", retry_after_s=2.0),
            ok_response("retried", 20),
        ])
        r = mk_router(["groq"], {"groq": m1})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "retried")
        _sleep.assert_called_once()

    def test_T3_429_long_switch(self):
        m1 = MockAdapter("groq", [error_response(429, "quota", retry_after_s=60.0)])
        m2 = MockAdapter("gemini", [ok_response("from_gemini", 15)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "from_gemini")
        self.assertEqual(r.states["groq"].status, ProviderStatus.OPEN)

    def test_T4_429_no_header(self):
        m1 = MockAdapter("groq", [error_response(429, "rate_limit")])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        st = r.states["groq"]
        self.assertEqual(st.status, ProviderStatus.OPEN)
        self.assertGreater(st.cooldown_until, 0)

    def test_T5_500_switch(self):
        m1 = MockAdapter("groq", [error_response(500, "server_error")])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(r.states["groq"].status, ProviderStatus.DEGRADED)

    @patch("router.core.time.sleep", return_value=None)
    def test_T6_timeout_retry_switch(self, _sleep):
        m1 = MockAdapter("groq", [
            error_response(None, "timeout"),
            error_response(None, "timeout"),
        ])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(len(m1.calls), 2)
        self.assertEqual(r.states["groq"].status, ProviderStatus.DEGRADED)


class TestRouterT7toT12(unittest.TestCase):
    def test_T7_401_auth_fail(self):
        m1 = MockAdapter("groq", [error_response(401, "auth_error")])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(r.states["groq"].status, ProviderStatus.DISABLED)

    def test_T8_400_bad_request_fatal(self):
        m1 = MockAdapter("groq", [error_response(400, "bad_request")])
        m2 = MockAdapter("gemini", [ok_response("never", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        with self.assertRaises(RouterFatal):
            r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(len(m2.calls), 0)

    def test_T9_all_exhausted(self):
        order = ["groq", "gemini", "cerebras", "openrouter", "hf"]
        adapters = {
            name: MockAdapter(name, [error_response(429, "quota", retry_after_s=60.0)])
            for name in order
        }
        r = mk_router(order, adapters)
        with self.assertRaises(AllProvidersExhausted) as ctx:
            r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(len(ctx.exception.reasons), 5)

    def test_T10_cooldown_expiry(self):
        import time
        m1 = MockAdapter("groq", [ok_response("back_online", 10)])
        r = mk_router(["groq"], {"groq": m1})
        st = r.states["groq"]
        st.status = ProviderStatus.OPEN
        st.cooldown_until = time.time() - 1.0
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "back_online")
        self.assertEqual(len(m1.calls), 1)

    def test_T11_circuit_breaker(self):
        m1 = MockAdapter("groq", [
            error_response(500, "e1"),
            error_response(500, "e2"),
            error_response(500, "e3"),
        ])
        r = mk_router(["groq"], {"groq": m1})
        for _ in range(3):
            with self.assertRaises(AllProvidersExhausted):
                r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(r.states["groq"].status, ProviderStatus.OPEN)
        with self.assertRaises(AllProvidersExhausted):
            r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(len(m1.calls), 3)

    def test_T12_daily_reset(self):
        m1 = MockAdapter("groq", [ok_response("ok", 10)])
        r = mk_router(["groq"], {"groq": m1})
        st = r.states["groq"]
        st.status = ProviderStatus.OPEN
        st.last_error = "quota exhausted"
        st.quota_hits_today = 5
        st.reset_daily_quota()
        self.assertEqual(st.quota_hits_today, 0)
        self.assertEqual(st.status, ProviderStatus.HEALTHY)
