"""Tests for OpenAI-compatible adapters (mocked HTTP, no API keys)."""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from router.adapters import GroqAdapter, OpenRouterAdapter, ZAIAdapter


def mk_resp(status, data=None, headers=None):
    m = MagicMock()
    m.status_code = status
    m.json.return_value = data or {}
    m.headers = headers or {}
    return m


class TestOpenAICompatAdapters(unittest.TestCase):
    ADAPTERS = [
        (GroqAdapter, "https://api.groq.com/openai/v1/chat/completions",
         "openai/gpt-oss-20b", "GROQ_API_KEY"),
        (OpenRouterAdapter, "https://openrouter.ai/api/v1/chat/completions",
         "openrouter/free", "OPENROUTER_API_KEY"),
        (ZAIAdapter, "https://api.z.ai/api/paas/v4/chat/completions",
         "glm-5.3-flash", "ZAI_API_KEY"),
    ]

    def test_200_ok_for_all(self):
        for cls, expected_url, expected_model, env in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.return_value = mk_resp(200, {
                        "choices": [{"message": {"content": "ok"}}]
                    })
                    a = cls()
                    r = a.call([{"role": "user", "content": "x"}])
                    self.assertTrue(r.ok)
                    self.assertEqual(r.content, "ok")
                    self.assertEqual(post.call_args[0][0], expected_url)
                    self.assertEqual(post.call_args[1]["json"]["model"], expected_model)

    def test_zai_model_can_be_overridden(self):
        with patch.dict("os.environ", {"ZAI_MODEL": "glm-custom"}):
            with patch("router.adapters.openai_compat.requests.post") as post:
                post.return_value = mk_resp(200, {"choices": [{"message": {"content": "ok"}}]})
                ZAIAdapter().call([{"role": "user", "content": "x"}])
                self.assertEqual(post.call_args[1]["json"]["model"], "glm-custom")

    def test_429_with_retry_after(self):
        for cls, *_ in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.return_value = mk_resp(429, headers={"Retry-After": "5"})
                    r = cls().call([{"role": "user", "content": "x"}])
                    self.assertFalse(r.ok)
                    self.assertEqual(r.http_status, 429)
                    self.assertEqual(r.retry_after_s, 5.0)
                    self.assertEqual(r.reason, "rate_limit")

    def test_401_auth_error(self):
        for cls, *_ in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.return_value = mk_resp(401)
                    r = cls().call([{"role": "user", "content": "x"}])
                    self.assertEqual(r.reason, "auth_error")

    def test_500_server_error(self):
        for cls, *_ in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.return_value = mk_resp(500)
                    r = cls().call([{"role": "user", "content": "x"}])
                    self.assertEqual(r.reason, "server_error")

    def test_openrouter_extra_headers(self):
        with patch("router.adapters.openai_compat.requests.post") as post:
            post.return_value = mk_resp(200, {
                "choices": [{"message": {"content": "ok"}}]
            })
            OpenRouterAdapter().call([{"role": "user", "content": "x"}])
            headers = post.call_args[1]["headers"]
            self.assertIn("HTTP-Referer", headers)
            self.assertEqual(headers["X-Title"], "AUTOCLIP INFINITY")

    def test_timeout(self):
        import requests
        for cls, *_ in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.side_effect = requests.Timeout()
                    r = cls().call([{"role": "user", "content": "x"}])
                    self.assertFalse(r.ok)
                    self.assertIsNone(r.http_status)
                    self.assertEqual(r.reason, "timeout")

    def test_network_error(self):
        import requests
        for cls, *_ in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.side_effect = requests.ConnectionError("dns fail")
                    r = cls().call([{"role": "user", "content": "x"}])
                    self.assertFalse(r.ok)
                    self.assertIn("network_error", r.reason)


if __name__ == "__main__":
    unittest.main()
