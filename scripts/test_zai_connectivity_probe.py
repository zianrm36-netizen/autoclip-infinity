import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scripts.zai_connectivity_probe import probe


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _limit=-1):
        return json.dumps(self.payload).encode("utf-8")


class ZAIConnectivityProbeTests(unittest.TestCase):
    def test_missing_key_fails_without_network_call(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "scripts.zai_connectivity_probe.urlopen"
        ) as urlopen:
            code, result = probe()
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "not_configured")
        urlopen.assert_not_called()

    def test_success_uses_one_direct_bounded_request_and_does_not_expose_key(self):
        secret = "do-not-print-this-secret"
        response = FakeResponse({
            "choices": [{"message": {"content": "ZAI_OK"}}]
        })
        with patch.dict(os.environ, {"ZAI_API_KEY": secret, "ZAI_MODEL": "glm-4.5-flash"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", return_value=response) as urlopen:
                code, result = probe()

        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["provider"], "zai")
        self.assertEqual(result["model"], "glm-4.5-flash")
        self.assertEqual(result["reply_preview"], "ZAI_OK")
        urlopen.assert_called_once()
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 45)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.z.ai/api/paas/v4/chat/completions")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {secret}")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["max_tokens"], 256)
        self.assertFalse(body["stream"])
        self.assertNotIn(secret, json.dumps(result))

    def test_content_parts_and_safe_usage_metadata_are_parsed(self):
        response = FakeResponse({
            "choices": [{"finish_reason": "stop", "message": {
                "content": [{"type": "text", "text": "ZAI_"}, {"type": "text", "text": "OK"}]
            }}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 2},
        })
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", return_value=response):
                code, result = probe()
        self.assertEqual(code, 0)
        self.assertEqual(result["reply_preview"], "ZAI_OK")
        self.assertEqual(result["finish_reason"], "stop")
        self.assertEqual(result["prompt_tokens"], 4)
        self.assertEqual(result["completion_tokens"], 2)

    def test_empty_content_reports_finish_reason_without_exposing_raw_body(self):
        response = FakeResponse({
            "choices": [{"finish_reason": "length", "message": {"content": ""}}],
            "usage": {"completion_tokens": 256},
        })
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", return_value=response):
                code, result = probe()
        self.assertEqual(code, 1)
        self.assertEqual(result["category"], "empty_or_unsuccessful_response")
        self.assertEqual(result["finish_reason"], "length")
        self.assertEqual(result["completion_tokens"], 256)

    def test_paid_or_unapproved_model_is_rejected_before_network_call(self):
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret", "ZAI_MODEL": "glm-5.3-flash"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen") as urlopen:
                code, result = probe()
        self.assertEqual(code, 2)
        self.assertEqual(result["category"], "model_not_in_free_allowlist")
        urlopen.assert_not_called()

    def test_default_model_is_glm_4_7_flash(self):
        response = FakeResponse({"choices": [{"message": {"content": "ZAI_OK"}}]})
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", return_value=response) as urlopen:
                code, result = probe()
        self.assertEqual(code, 0)
        self.assertEqual(result["model"], "glm-4.7-flash")
        urlopen.assert_called_once()

    def test_http_429_1113_is_classified_as_balance_not_rate_limit(self):
        body = {"error": {"code": "1113", "message": "secret-bearing provider text"}}
        error = HTTPError("https://api.z.ai/api/paas/v4/chat/completions", 429, "Too Many Requests", {}, io.BytesIO(json.dumps(body).encode()))
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", side_effect=error) as urlopen:
                code, result = probe()
        self.assertEqual(code, 1)
        self.assertEqual(result["category"], "insufficient_balance_or_package")
        self.assertEqual(result["provider_error_code"], "1113")
        self.assertNotIn("secret-bearing", json.dumps(result))
        self.assertNotIn("test-secret", json.dumps(result))
        urlopen.assert_called_once()

    def test_http_429_1302_is_classified_as_request_rate_limit(self):
        body = {"error": {"code": 1302, "message": "rate limit reached"}}
        error = HTTPError("https://api.z.ai/api/paas/v4/chat/completions", 429, "Too Many Requests", {}, io.BytesIO(json.dumps(body).encode()))
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", side_effect=error) as urlopen:
                code, result = probe()
        self.assertEqual(code, 1)
        self.assertEqual(result["category"], "request_rate_limited")
        self.assertEqual(result["provider_error_code"], "1302")
        urlopen.assert_called_once()

    def test_http_429_1315_identifies_wrong_key_product_type(self):
        body = {"error": {"code": "1315", "message": "do not echo this"}}
        error = HTTPError("https://api.z.ai/api/paas/v4/chat/completions", 429, "Too Many Requests", {}, io.BytesIO(json.dumps(body).encode()))
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", side_effect=error):
                code, result = probe()
        self.assertEqual(code, 1)
        self.assertEqual(result["category"], "wrong_key_product_type")
        self.assertNotIn("do not echo", json.dumps(result))

    def test_unknown_http_429_remains_sanitized_and_does_not_retry(self):
        error = HTTPError("https://api.z.ai/api/paas/v4/chat/completions", 429, "Too Many Requests", {}, io.BytesIO(b"private provider body"))
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", side_effect=error) as urlopen:
                code, result = probe()
        self.assertEqual(code, 1)
        self.assertEqual(result["category"], "unclassified_http_429")
        self.assertNotIn("private provider body", json.dumps(result))
        urlopen.assert_called_once()

    def test_auth_error_is_sanitized_and_never_retries(self):
        error = HTTPError(
            "https://api.z.ai/api/paas/v4/chat/completions",
            401,
            "Unauthorized",
            {},
            io.BytesIO(b"secret-bearing provider response"),
        )
        with patch.dict(os.environ, {"ZAI_API_KEY": "test-secret"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", side_effect=error) as urlopen:
                code, result = probe()
        self.assertEqual(code, 1)
        self.assertEqual(result["category"], "authentication_failed")
        self.assertNotIn("test-secret", json.dumps(result))
        self.assertNotIn("secret-bearing", json.dumps(result))
        urlopen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
