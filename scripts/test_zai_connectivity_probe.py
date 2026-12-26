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
        with patch.dict(os.environ, {"ZAI_API_KEY": secret, "ZAI_MODEL": "glm-test"}, clear=True):
            with patch("scripts.zai_connectivity_probe.urlopen", return_value=response) as urlopen:
                code, result = probe()

        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["provider"], "zai")
        self.assertEqual(result["model"], "glm-test")
        self.assertEqual(result["reply_preview"], "ZAI_OK")
        urlopen.assert_called_once()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.z.ai/api/paas/v4/chat/completions")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {secret}")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["max_tokens"], 12)
        self.assertFalse(body["stream"])
        self.assertNotIn(secret, json.dumps(result))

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
