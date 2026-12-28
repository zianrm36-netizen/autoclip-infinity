import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from router.adapters.base import ok_response
from scripts.pipeline.public_trend_intelligence import PublicTrendError, parse_google_trends_rss

from scripts.ai_producer_chat import (
    configured_provider_order,
    create_router,
    extract_reply,
    generate_reply,
    validate_conversation,
    write_result,
    _extract_performance_command,
    _extract_public_trends_command,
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
        self.assertLessEqual(len(result[0]["content"]), 16000)

    def test_provider_order_includes_only_configured_providers(self):
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test",
            "GEMINI_API_KEY": "",
            "OPENROUTER_API_KEY": "test",
            "ZAI_API_KEY": "test-zai",
            "AI_ROUTER_ORDER": "gemini,zai,openrouter,groq",
        }, clear=True):
            self.assertEqual(configured_provider_order(), ["zai", "openrouter", "groq"])


    def test_create_router_uses_bounded_retry_count(self):
        from types import SimpleNamespace
        config = SimpleNamespace(max_retries=99, order=["groq"])
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test-key",
            "AI_ROUTER_ORDER": "groq",
            "AI_ROUTER_MAX_RETRIES": "99",
        }, clear=True), patch("scripts.ai_producer_chat.RouterConfig.from_env", return_value=config), patch(
            "scripts.ai_producer_chat.build_adapters", return_value={"groq": object()}
        ), patch("scripts.ai_producer_chat.AIClipRouter") as router:
            create_router()
        self.assertEqual(config.max_retries, 2)
        router.assert_called_once()

    def test_no_provider_keys_returns_safe_unavailable_message(self):
        with patch.dict(os.environ, {}, clear=True):
            result = generate_reply(json.dumps([{"role": "user", "content": "Halo"}]))
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("Tidak ada provider yang akan dipanggil", result["message"])

    def test_routes_with_system_prompt_and_returns_plain_text(self):
        fake = FakeRouter(ok_response("Halo, kita mulai dari campaign.", 5))
        result = generate_reply(
            json.dumps([{"role": "user", "content": "Bantu gue"}]),
            router_factory=lambda: fake,
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["reply"], "Halo, kita mulai dari campaign.")
        self.assertEqual(fake.messages[0]["role"], "system")
        self.assertIn("belum memiliki akses langsung", fake.messages[0]["content"])

    def test_extracts_json_reply_from_gemini_style_response(self):
        self.assertEqual(
            extract_reply('{"reply":"Kita mulai dari campaign otomotif."}'),
            "Kita mulai dari campaign otomotif.",
        )

    def test_performance_command_is_validated_and_reduced_to_advisory_context(self):
        rows = []
        for index in range(5):
            rows.append({
                "clip_id": f"clip-{index}",
                "platform": "tiktok",
                "campaign_type": "affiliate_promotion",
                "captured_at": "2026-12-27T00:00:00Z",
                "views": 500,
                "likes": 50,
                "comments": 5,
                "shares": 4,
                "saves": 6,
                "average_watch_seconds": 12,
                "video_duration_seconds": 20,
                "completion_rate": 0.35,
                "creative_features": {"hook_type": "curiosity"},
            })
        conversation = [{"role": "user", "content": "/performance " + json.dumps({"clips": rows})}]
        cleaned, context, error = _extract_performance_command(conversation)
        self.assertIsNone(error)
        self.assertEqual(cleaned[-1]["role"], "user")
        self.assertEqual(context["groups"][0]["status"], "learning_signal_available")
        self.assertTrue(context["advisory_only"])
        self.assertFalse(context["harp_override_authorized"])
        self.assertNotIn("clip-0", json.dumps(context))

    def test_generate_reply_passes_only_compact_performance_context_to_router(self):
        rows = []
        for index in range(5):
            rows.append({
                "clip_id": f"private-clip-{index}",
                "platform": "tiktok",
                "campaign_type": "affiliate_promotion",
                "captured_at": "2026-12-27T00:00:00Z",
                "views": 500,
                "likes": 50,
                "comments": 5,
                "shares": 4,
                "saves": 6,
                "creative_features": {"hook_type": "curiosity"},
            })
        fake = FakeRouter(ok_response("Coba variasikan hook curiosity.", 5))
        raw = json.dumps([{"role": "user", "content": "/performance " + json.dumps({"clips": rows})}])
        result = generate_reply(raw, router_factory=lambda: fake)
        self.assertEqual(result["status"], "ok")
        system_message = fake.messages[0]["content"]
        self.assertIn("learning_signal_available", system_message)
        self.assertIn("advisory only", system_message)
        self.assertNotIn("private-clip-0", system_message)

    def test_performance_command_rejects_invalid_metrics_without_calling_ai(self):
        conversation = [{"role": "user", "content": "/performance {not-json}"}]
        cleaned, context, error = _extract_performance_command(conversation)
        self.assertIsNone(context)
        self.assertIn("Data performa ditolak", error)

    def test_public_trends_command_only_accepts_exact_explicit_request(self):
        conversation = [{"role": "user", "content": "/public-trends please"}]
        cleaned, context, error = _extract_public_trends_command(conversation)
        self.assertIsNone(context)
        self.assertIsNone(error)
        self.assertEqual(cleaned, conversation)

    def test_public_trends_command_adds_fresh_public_evidence(self):
        rss = b"""<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
        <item><title>motor listrik</title><ht:approx_traffic>5000+</ht:approx_traffic></item>
        </channel></rss>"""
        report = parse_google_trends_rss(rss, fetched_at="2026-12-27T00:00:00Z")
        fake = FakeRouter(ok_response("Ada sinyal minat pada motor listrik; validasi relevansinya.", 5))
        raw = json.dumps([{"role": "user", "content": "/public-trends"}])
        with patch("scripts.pipeline.public_trend_intelligence.fetch_public_trends", return_value=report):
            result = generate_reply(raw, router_factory=lambda: fake)
        self.assertEqual(result["status"], "ok")
        prompt = fake.messages[0]["content"]
        self.assertIn("motor listrik", prompt)
        self.assertIn("Google Trends", prompt)
        self.assertIn("TikTok Creative Center", prompt)
        self.assertIn("bukan view", prompt)
        self.assertNotIn("posting_authorized", prompt)

    def test_public_trends_feed_failure_does_not_call_provider(self):
        raw = json.dumps([{"role": "user", "content": "/public-trends"}])
        with patch("scripts.pipeline.public_trend_intelligence.fetch_public_trends",
                   side_effect=PublicTrendError("feed offline")):
            result = generate_reply(raw, router_factory=lambda: self.fail("provider must not be called"))
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("TikTok Creative Center", result["message"])

    def test_cli_imports_router_when_launched_outside_repository_root(self):
        repo_root = Path(__file__).resolve().parents[1]
        script = repo_root / "scripts" / "ai_producer_chat.py"
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "response.json"
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            for key in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "ZAI_API_KEY"):
                env.pop(key, None)
            env["AI_PRODUCER_CONVERSATION_JSON"] = json.dumps([
                {"role": "user", "content": "Halo"}
            ])
            completed = subprocess.run(
                [sys.executable, str(script), str(output)],
                cwd=temp,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "unavailable")
            self.assertIn("API key AI provider", payload["message"])

    def test_writes_response_artifact_as_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "response.json"
            write_result(path, {"status": "ok", "reply": "Siap"})
            self.assertEqual(json.loads(path.read_text())["reply"], "Siap")


if __name__ == "__main__":
    unittest.main()
