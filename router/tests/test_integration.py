"""Integration tests: build_router -> AIClipRouter -> real adapters -> mocked HTTP."""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import requests as real_requests

from router.adapters import ADAPTER_CLASSES, build_adapters, build_router


def mk_resp(status, data=None, headers=None):
    m = MagicMock()
    m.status_code = status
    m.json.return_value = data if data is not None else {}
    m.headers = headers or {}
    return m


def route_by_url(routes):
    """Return a side_effect fn: URL substring -> response (or exception)."""
    def _fn(url, **kwargs):
        for key, val in routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return val
        raise AssertionError(f"unexpected URL in test: {url}")
    return _fn


class TestIntegrationFullChain(unittest.TestCase):
    ALL_FIVE = ["groq", "gemini", "cerebras", "openrouter", "hf"]

    def test_registry_builds_all_five(self):
        self.assertEqual(len(ADAPTER_CLASSES), 5)
        adapters = build_adapters()
        self.assertEqual(set(adapters.keys()), set(self.ALL_FIVE))

    def test_first_provider_ok_short_circuit(self):
        r = build_router(order=self.ALL_FIVE)
        with patch("requests.post") as post:
            post.return_value = mk_resp(200, {
                "choices": [{"message": {"content": "from_groq"}}]
            })
            resp = r.route_call([{"role": "user", "content": "hi"}])
            self.assertTrue(resp.ok)
            self.assertEqual(resp.content, "from_groq")
            self.assertEqual(post.call_count, 1)
            self.assertIn("api.groq.com", post.call_args[0][0])
            self.assertEqual(r.states["groq"].status.value, "HEALTHY")
            for other in ["gemini", "cerebras", "openrouter", "hf"]:
                self.assertEqual(r.states[other].status.value, "HEALTHY")

    def test_cascade_groq_to_gemini(self):
        r = build_router(order=["groq", "gemini"])
        with patch("requests.post") as post:
            post.side_effect = route_by_url({
                "api.groq.com": mk_resp(429, headers={"Retry-After": "60"}),
                "generativelanguage.googleapis.com": mk_resp(200, {
                    "candidates": [{"content": {"parts": [{"text": "from_gemini"}]}}]
                }),
            })
            resp = r.route_call([{"role": "user", "content": "hi"}])
            self.assertTrue(resp.ok)
            self.assertEqual(resp.content, "from_gemini")
            self.assertEqual(r.states["groq"].status.value, "OPEN")
            self.assertEqual(r.states["groq"].quota_hits_today, 1)

    def test_five_provider_full_cascade(self):
        """groq 429, gemini 500, cerebras 401, openrouter 200, hf untouched."""
        r = build_router(order=self.ALL_FIVE)
        with patch("requests.post") as post:
            post.side_effect = route_by_url({
                "api.groq.com": mk_resp(429, headers={"Retry-After": "60"}),
                "generativelanguage.googleapis.com": mk_resp(500),
                "api.cerebras.ai": mk_resp(401),
                "openrouter.ai": mk_resp(200, {
                    "choices": [{"message": {"content": "from_openrouter"}}]
                }),
            })
            resp = r.route_call([{"role": "user", "content": "hi"}])
            self.assertTrue(resp.ok)
            self.assertEqual(resp.content, "from_openrouter")
            self.assertEqual(r.states["groq"].status.value, "OPEN")
            self.assertEqual(r.states["gemini"].status.value, "DEGRADED")
            self.assertEqual(r.states["cerebras"].status.value, "DISABLED")
            self.assertEqual(r.states["openrouter"].status.value, "HEALTHY")
            self.assertEqual(r.states["hf"].status.value, "HEALTHY")

    def test_all_five_fail_exhausted(self):
        r = build_router(order=self.ALL_FIVE)
        with patch("requests.post") as post:
            post.side_effect = route_by_url({
                "api.groq.com": mk_resp(429, headers={"Retry-After": "60"}),
                "generativelanguage.googleapis.com": mk_resp(429, headers={"Retry-After": "60"}),
                "api.cerebras.ai": mk_resp(429, headers={"Retry-After": "60"}),
                "openrouter.ai": mk_resp(429, headers={"Retry-After": "60"}),
                "api-inference.huggingface.co": mk_resp(429, headers={"Retry-After": "60"}),
            })
            from router import AllProvidersExhausted
            with self.assertRaises(AllProvidersExhausted) as ctx:
                r.route_call([{"role": "user", "content": "hi"}])
            self.assertEqual(len(ctx.exception.reasons), 5)

    def test_hf_503_model_loading_triggers_switch(self):
        r = build_router(order=["hf"])
        with patch("requests.post") as post:
            post.return_value = mk_resp(503)
            from router import AllProvidersExhausted
            with self.assertRaises(AllProvidersExhausted):
                r.route_call([{"role": "user", "content": "hi"}])
            self.assertEqual(r.states["hf"].status.value, "DEGRADED")
            self.assertIn("model_loading", r.states["hf"].last_error)
