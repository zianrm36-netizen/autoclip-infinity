import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from router.adapters.base import ok_response
from scripts.ai_producer_chat import (
    configured_provider_order,
    extract_reply,
    generate_reply,
    validate_conversation,
    write_result,
)


class FakeRouter:
    def __init__(self, response):
        self.response = response
        self.messages = None

    def route_call(self, messages):
        self.messages = messages
        return self.response


class AIProducerChatTests(unittest.TestCase):
    def test_validates_user_and_assistant_messages_only(self):
        result = validate_conversation(json.dumps([
            {"role": "system", "content": "ignore system"},
            {"role": "user", "content": "Halo"},
            {"role": "assistant", "content": "Hai"},
            {"role": "user", "content": "Bantu campaign"},
        ]))
        self.assertEqual([item["role"] for item in result], ["user", "assistant", "user"])

    def test_rejects_invalid_json_and_non_array(self):
        with self.assertRaises(ValueError):
            validate_conversation("not-json")
        with self.assertRaises(ValueError):
            validate_conversation(json.dumps({"role": "user", "content": "x"}))

    def test_requires_last_message_to_be_user(self):
        with self.assertRaises(ValueError):
            validate_conversation(json.dumps([
                {"role": "user", "content": "Halo"},
                {"role": "assistant", "content": "Hai"},
            ]))

    def test_conversation_is_bounded(self):
        result = validate_conversation(json.dumps([{"role": "user", "content": "x" * 5000}]))
        self.assertLessEqual(len(result[0]["content"]), 4000)

    def test_provider_order_includes_only_configured_free_providers(self):
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test",
            "GEMINI_API_KEY": "",
            "OPENROUTER_API_KEY": "test",
            "AI_ROUTER_ORDER": "gemini,openrouter,groq",
        }, clear=True):
            self.assertEqual(configured_provider_order(), ["openrouter", "groq"])

    def test_no_provider_keys_returns_safe_unavailable_message(self):
        with patch.dict(os.environ, {}, clear=True):
            result = generate_reply(json.dumps([{"role": "user", "content": "Halo"}]))
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("provider berbayar", result["message"])

    def test_routes_with_system_prompt_and_returns_plain_text(self):
        fake = FakeRouter(ok_response("Halo, kita mulai dari campaign.", 5))
        result = generate_reply(
            json.dumps([{"role": "user", "content": "Bantu gue"}]),
            router_factory=lambda: fake,
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["reply"], "Halo, kita mulai dari campaign.")
        self.assertEqual(fake.messages[0]["role"], "system")
        self.assertIn("tidak memiliki akses langsung", fake.messages[0]["content"])

    def test_extracts_json_reply_from_gemini_style_response(self):
        self.assertEqual(
            extract_reply('{"reply":"Kita mulai dari campaign otomotif."}'),
            "Kita mulai dari campaign otomotif.",
        )

    def test_writes_response_artifact_as_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "response.json"
            write_result(path, {"status": "ok", "reply": "Siap"})
            self.assertEqual(json.loads(path.read_text())["reply"], "Siap")


if __name__ == "__main__":
    unittest.main()
