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
         "glm-4.7-flash", "ZAI_API_KEY"),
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

    def test_zai_text_model_can_be_overridden_with_an_approved_free_model(self):
        with patch.dict("os.environ", {"ZAI_MODEL": "glm-4.5-flash"}, clear=True):
            with patch("router.adapters.openai_compat.requests.post") as post:
                post.return_value = mk_resp(200, {"choices": [{"message": {"content": "ok"}}]})
                ZAIAdapter().call([{"role": "user", "content": "x"}])
                self.assertEqual(post.call_args[1]["json"]["model"], "glm-4.5-flash")

    def test_zai_falls_back_once_to_other_free_text_model_on_overload(self):
        with patch("router.adapters.openai_compat.requests.post") as post:
            post.side_effect = [
                mk_resp(429, headers={"Retry-After": "60"}),
                mk_resp(200, {"choices": [{"message": {"content": "fallback-ok"}}]}),
            ]
            result = ZAIAdapter().call([{"role": "user", "content": "x"}])
        self.assertTrue(result.ok)
        self.assertEqual(result.content, "fallback-ok")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].kwargs["json"]["model"], "glm-4.7-flash")
        self.assertEqual(post.call_args_list[1].kwargs["json"]["model"], "glm-4.5-flash")
        self.assertIn("fallback_from_glm-4.7-flash", result.reason)

    def test_zai_does_not_fallback_for_auth_or_billing_errors(self):
        for status in (401, 402, 403):
            with self.subTest(status=status):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.return_value = mk_resp(status)
                    result = ZAIAdapter().call([{"role": "user", "content": "x"}])
                self.assertFalse(result.ok)
                post.assert_called_once()

    def test_zai_falls_back_on_empty_http_200_answer(self):
        with patch("router.adapters.openai_compat.requests.post") as post:
            post.side_effect = [
                mk_resp(200, {"choices": [{"message": {"content": None}}]}),
                mk_resp(200, {"choices": [{"message": {"content": "recovered"}}]}),
            ]
            result = ZAIAdapter().call([{"role": "user", "content": "x"}])
        self.assertTrue(result.ok)
        self.assertEqual(result.content, "recovered")
        self.assertEqual(post.call_count, 2)

    def test_unapproved_model_is_rejected_without_network_call(self):
        with patch("router.adapters.openai_compat.requests.post") as post:
            result = ZAIAdapter().call([{"role": "user", "content": "x"}], model="glm-5.3-flash")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "unsupported_model_not_in_free_allowlist")
        post.assert_not_called()

    def test_vision_content_uses_only_glm_4_6v_flash(self):
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "Describe this frame"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA=="}},
        ]}]
        with patch.dict("os.environ", {}, clear=True):
            with patch("router.adapters.openai_compat.requests.post") as post:
                post.return_value = mk_resp(200, {"choices": [{"message": {"content": "ok"}}]})
                result = ZAIAdapter().call(messages)
        self.assertTrue(result.ok)
        self.assertEqual(post.call_args[1]["json"]["model"], "glm-4.6v-flash")

    def test_vision_model_is_rejected_for_text_only_request(self):
        with patch("router.adapters.openai_compat.requests.post") as post:
            result = ZAIAdapter().call([{"role": "user", "content": "x"}], model="glm-4.6v-flash")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "glm_4_6v_flash_reserved_for_vision")
        post.assert_not_called()

    def test_429_with_retry_after(self):
        for cls, *_ in self.ADAPTERS:
            with self.subTest(adapter=cls.__name__):
                with patch("router.adapters.openai_compat.requests.post") as post:
                    post.return_value = mk_resp(429, headers={"Retry-After": "5"})
                    r = cls().call([{"role": "user", "content": "x"}])
                    self.assertFalse(r.ok)
                    self.assertEqual(r.http_status, 429)
                    self.assertEqual(r.retry_after_s, 5.0)
                    if cls is ZAIAdapter:
                        self.assertIn("rate_limit", r.reason)
                        self.assertEqual(post.call_count, 2)
                    else:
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
                    if cls is ZAIAdapter:
                        self.assertIn("server_error", r.reason)
                        self.assertEqual(post.call_count, 2)
                    else:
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
                    if cls is ZAIAdapter:
                        self.assertIn("timeout", r.reason)
                        self.assertEqual(post.call_count, 2)
                    else:
                        if cls is ZAIAdapter:
                        self.assertIn("timeout", r.reason)
                        self.assertEqual(post.call_count, 2)
                    else:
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
                    if cls is ZAIAdapter:
                        self.assertEqual(post.call_count, 2)
                    if cls is ZAIAdapter:
                        self.assertEqual(post.call_count, 2)


if __name__ == "__main__":
    unittest.main()
