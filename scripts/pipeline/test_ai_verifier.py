#!/usr/bin/env python3
"""Tests for ai_verifier (M5.3)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import ai_verifier as V


def mk_cand(cat="HOOK", text="test text", score=35, start=10.0, end=12.0):
    return {
        "category": cat,
        "start_seconds": start,
        "end_seconds": end,
        "rule_score": score,
        "evidence": text,
    }


class TestBuildPrompt(unittest.TestCase):
    def test_includes_all_categories(self):
        p = V.build_prompt([mk_cand()])
        for cat in ("HOOK", "ATTENTION", "REVEAL", "PAYOFF", "CTA"):
            self.assertIn(cat, p)

    def test_includes_candidate_index_and_text(self):
        p = V.build_prompt([
            mk_cand("HOOK", "first candidate text"),
            mk_cand("PAYOFF", "second candidate text"),
        ])
        self.assertIn("[0] HOOK", p)
        self.assertIn("first candidate text", p)
        self.assertIn("[1] PAYOFF", p)
        self.assertIn("second candidate text", p)

    def test_preserves_complete_candidate_evidence_within_bound(self):
        long_text = "x" * (V.EVIDENCE_MAX_CHARS + 500)
        p = V.build_prompt([mk_cand("HOOK", long_text)])
        self.assertIn("x" * V.EVIDENCE_MAX_CHARS, p)
        self.assertNotIn("x" * (V.EVIDENCE_MAX_CHARS + 1), p)

    def test_includes_all_harp_story_stages_for_verification(self):
        candidate = mk_cand("HOOK", "Kodak Pix Pro P1 waterproof shockproof hasil foto alam juara")
        candidate["segmen"] = {
            "hook": {"start": 66.0, "end": 68.0, "teks": "Kodak Pix Pro P1"},
            "attention": {"start": 68.0, "end": 78.9, "teks": "Waterproof dan shockproof"},
            "reveal": {"start": 78.9, "end": 86.4, "teks": "Hasil foto ombak dan alam"},
            "payoff": {"start": 86.4, "end": 87.4, "teks": "Foto alam juara"},
        }
        prompt = V.build_prompt([candidate])
        for stage in ("HOOK", "ATTENTION", "REVEAL", "PAYOFF"):
            self.assertIn(stage, prompt)
        self.assertIn("Foto alam juara", prompt)
        self.assertIn("same clip contains a grounded demonstration or verdict", prompt)
        self.assertIn("feature -> demonstration -> verdict", prompt)
        self.assertIn("same named product", prompt)
        self.assertIn("generic wide shot", prompt)

    def test_product_review_challenge_is_valid_hook_not_category_mismatch(self):
        candidate = mk_cand(
            "HOOK",
            "kamera Kodak Fix Pro mana yang hasil fotonya paling vintage "
            "fitur 16MP optical zoom contoh foto tone yellowish",
        )
        candidate["tipe"] = "ai_editorial"
        candidate["ai_discovery_reason"] = "Tantangan memilih kamera berdasarkan hasil foto vintage."
        candidate["segmen"] = {
            "hook": {"start": 8.66, "end": 11.06, "teks": "kamera Kodak Fix Pro mana yang hasil fotonya paling vintage"},
            "attention": {"start": 11.06, "end": 36.16, "teks": "fitur dan contoh hasil foto"},
            "reveal": {"start": 36.16, "end": 53.18, "teks": "perbandingan hasil foto"},
            "payoff": {"start": 53.18, "end": 55.98, "teks": "Tonenya juga ngedukung sih, agak kuning-kuning yellowish"},
        }
        prompt = V.build_prompt([candidate])
        self.assertIn("opening stage, not the genre of the whole clip", prompt)
        self.assertIn("concise selection challenge or comparative question is a valid HOOK", prompt)
        self.assertIn("[0] HOOK | type=ai_editorial", prompt)
        self.assertIn("Tantangan memilih kamera", prompt)

    def test_prompt_separates_confidence_from_validity(self):
        prompt = V.build_prompt([mk_cand("ATTENTION", "kita lihat hasil fotonya")])
        self.assertIn("confidence score means you are confident in your judgment", prompt)
        self.assertIn("confident rejection", prompt)
        self.assertIn("generic", prompt)

    def test_includes_json_format_example(self):
        p = V.build_prompt([mk_cand()])
        self.assertIn('"results"', p)
        self.assertIn('"verified"', p)
        self.assertIn('"confidence"', p)
    def test_includes_timestamped_visual_evidence_when_available(self):
        candidate = mk_cand()
        candidate["visual_context"] = [{
            "timestamp_seconds": 12.5,
            "description": "close-up panel motor",
            "action": "kamera bergerak mendekat",
        }]
        prompt = V.build_prompt([candidate])
        self.assertIn("visual_frame@12.5s", prompt)
        self.assertIn("close-up panel motor", prompt)
        self.assertIn("kamera bergerak mendekat", prompt)


class TestParseResponse(unittest.TestCase):
    def test_valid_response(self):
        text = '{"results":[{"index":0,"verified":true,"confidence":9,"reason":"clear hook"}]}'
        parsed = V.parse_response(text)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["verified"], True)
        self.assertEqual(parsed[0]["confidence"], 9)
        self.assertEqual(parsed[0]["reason"], "clear hook")


    def test_single_result_object_is_normalized_only_for_one_candidate(self):
        text = '{"verified":true,"confidence":9,"reason":"clear product review story"}'
        with self.assertRaisesRegex(ValueError, "results field"):
            V.parse_response(text)
        parsed = V.parse_response(text, expected_count=1)
        self.assertEqual(parsed[0]["verified"], True)
        self.assertEqual(parsed[0]["confidence"], 9)

    def test_common_candidates_array_alias_is_normalized(self):
        text = '{"candidates":[{"index":0,"verified":true,"confidence":8,"reason":"ok"}]}'
        parsed = V.parse_response(text, expected_count=1)
        self.assertEqual(parsed[0]["verified"], True)

    def test_multiple_entries(self):
        text = '{"results":[{"index":0,"verified":true,"confidence":8,"reason":"ok"},{"index":1,"verified":false,"confidence":3,"reason":"not hook"}]}'
        parsed = V.parse_response(text)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[1]["verified"], False)
        self.assertEqual(parsed[1]["confidence"], 3)

    def test_markdown_fences_stripped(self):
        text = '```json\n{"results":[{"index":0,"verified":true,"confidence":8,"reason":"ok"}]}\n```'
        parsed = V.parse_response(text)
        self.assertEqual(len(parsed), 1)

    def test_extra_prose_around_json(self):
        text = 'Here is my analysis:\n{"results":[{"index":0,"verified":true,"confidence":7,"reason":"ok"}]}\nHope this helps.'
        parsed = V.parse_response(text)
        self.assertEqual(len(parsed), 1)

    def test_json_payload_followed_by_second_json_object(self):
        text = '{"results":[{"index":0,"verified":true,"confidence":8,"reason":"ok"}]}\\n{"usage":{"tokens":123}}'
        parsed = V.parse_response(text)
        self.assertEqual(parsed[0]["verified"], True)
        self.assertEqual(parsed[0]["confidence"], 8)

    def test_json_payload_with_trailing_structured_text(self):
        text = '{"results":[{"index":0,"verified":false,"confidence":9,"reason":"not supported"}]}\\n{ "provider_note": "complete" }'
        parsed = V.parse_response(text)
        self.assertEqual(parsed[0]["verified"], False)
        self.assertEqual(parsed[0]["reason"], "not supported")

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            V.parse_response("")
        with self.assertRaises(ValueError):
            V.parse_response("   ")

    def test_no_json_raises(self):
        with self.assertRaises(ValueError):
            V.parse_response("just plain text no json here")

    def test_malformed_json_raises(self):
        with self.assertRaises(ValueError):
            V.parse_response('{"results": [invalid')

    def test_missing_results_field_raises(self):
        with self.assertRaises(ValueError):
            V.parse_response('{"other": []}')

    def test_missing_index_raises(self):
        text = '{"results":[{"verified":true,"confidence":8},{"index":1,"verified":true,"confidence":8,"reason":"ok"}]}'
        with self.assertRaisesRegex(ValueError, "invalid index"):
            V.parse_response(text)

    def test_non_boolean_verified_raises(self):
        for value in ('"false"', '"true"', '0', '1', 'null'):
            text = '{"results":[{"index":0,"verified":' + value + ',"confidence":8,"reason":"ok"}]}'
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "boolean"):
                V.parse_response(text)

    def test_confidence_must_be_integer_in_range(self):
        for value in ('"8"', '8.5', '-1', '11', 'true', 'null'):
            text = '{"results":[{"index":0,"verified":true,"confidence":' + value + ',"reason":"ok"}]}'
            with self.subTest(value=value), self.assertRaises(ValueError):
                V.parse_response(text)

    def test_duplicate_indices_raise(self):
        text = '{"results":[{"index":0,"verified":true,"confidence":8},{"index":0,"verified":false,"confidence":9}]}'
        with self.assertRaisesRegex(ValueError, "duplicate"):
            V.parse_response(text)

    def test_negative_and_boolean_indices_raise(self):
        for value in ('-1', 'true', '"0"', '1.0'):
            text = '{"results":[{"index":' + value + ',"verified":true,"confidence":8}]}'
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "index"):
                V.parse_response(text)


class FakeState:
    def __init__(self, last_success_ts=0.0):
        self.last_success_ts = last_success_ts


class FakeResponse:
    def __init__(self, ok=True, content="", reason=""):
        self.ok = ok
        self.content = content
        self.reason = reason


class FakeRouter:
    def __init__(self, response=None, raise_exc=None, states=None):
        self.response = response
        self.raise_exc = raise_exc
        self.states = states or {}
        self.calls = []

    def route_call(self, messages, model_hint=None):
        self.calls.append(messages)
        if self.raise_exc:
            raise self.raise_exc
        return self.response


class TestVerifyCandidates(unittest.TestCase):
    def test_empty_candidates(self):
        result = V.verify_candidates([], FakeRouter())
        self.assertTrue(result["ai_verified"])
        self.assertEqual(result["candidates_before"], 0)
        self.assertEqual(result["candidates_after"], 0)

    def test_happy_path_all_verified(self):
        cands = [mk_cand("HOOK", "t1"), mk_cand("PAYOFF", "t2")]
        content = '{"results":[{"index":0,"verified":true,"confidence":9,"reason":"ok"},{"index":1,"verified":true,"confidence":8,"reason":"ok"}]}'
        r = FakeRouter(response=FakeResponse(ok=True, content=content))
        result = V.verify_candidates(cands, r)
        self.assertTrue(result["ai_verified"])
        self.assertEqual(result["candidates_after"], 2)
        self.assertEqual(len(result["rejected_candidates"]), 0)
        self.assertIsNone(result["fallback_reason"])


    def test_retries_once_after_invalid_response_schema(self):
        class SequentialRouter:
            def __init__(self):
                self.calls = []
                self.states = {}
                self.responses = [
                    FakeResponse(ok=True, content='{"other":[]}'),
                    FakeResponse(ok=True, content='{"results":[{"index":0,"verified":true,"confidence":9,"reason":"grounded story"}]}'),
                ]
            def route_call(self, messages, model_hint=None):
                self.calls.append(messages)
                return self.responses.pop(0)

        router = SequentialRouter()
        result = V.verify_candidates([mk_cand("HOOK", "grounded story")], router)
        self.assertTrue(result["ai_verified"])
        self.assertEqual(result["candidates_after"], 1)
        self.assertEqual(len(router.calls), 2)
        self.assertIn("FORMAT REPAIR REQUIRED", router.calls[1][0]["content"])
        self.assertIsNone(result["fallback_reason"])

    def test_threshold_cutoff(self):
        cands = [mk_cand()]
        content = '{"results":[{"index":0,"verified":true,"confidence":5,"reason":"low"}]}'
        r = FakeRouter(response=FakeResponse(ok=True, content=content))
        result = V.verify_candidates(cands, r, min_confidence=7)
        self.assertEqual(result["candidates_after"], 0)
        self.assertEqual(len(result["rejected_candidates"]), 1)

    def test_verified_false_rejected(self):
        cands = [mk_cand()]
        content = '{"results":[{"index":0,"verified":false,"confidence":9,"reason":"not hook"}]}'
        r = FakeRouter(response=FakeResponse(ok=True, content=content))
        result = V.verify_candidates(cands, r)
        self.assertEqual(result["candidates_after"], 0)

    def test_mixed_results(self):
        cands = [mk_cand() for _ in range(3)]
        content = '{"results":[{"index":0,"verified":true,"confidence":9,"reason":"ok"},{"index":1,"verified":false,"confidence":3,"reason":"no"},{"index":2,"verified":true,"confidence":8,"reason":"ok"}]}'
        r = FakeRouter(response=FakeResponse(ok=True, content=content))
        result = V.verify_candidates(cands, r)
        self.assertEqual(result["candidates_after"], 2)
        self.assertEqual(len(result["rejected_candidates"]), 1)

    def test_missing_index_in_response_uses_complete_safe_fallback(self):
        cands = [mk_cand() for _ in range(3)]
        content = '{"results":[{"index":0,"verified":true,"confidence":9,"reason":"ok"}]}'
        r = FakeRouter(response=FakeResponse(ok=True, content=content))
        result = V.verify_candidates(cands, r)
        self.assertFalse(result["ai_verified"])
        self.assertIn("incomplete_response", result["fallback_reason"])
        self.assertEqual(result["candidates_before"], 3)
        self.assertEqual(result["candidates_after"], 3)
        self.assertEqual(len(result["verified_candidates"]), 3)
        self.assertEqual(result["rejected_candidates"], [])
        self.assertTrue(all(not item["ai_verified"] for item in result["verified_candidates"]))

    def test_out_of_order_complete_response_is_accepted(self):
        cands = [mk_cand() for _ in range(2)]
        content = '{"results":[{"index":1,"verified":true,"confidence":8,"reason":"ok"},{"index":0,"verified":true,"confidence":9,"reason":"ok"}]}'
        result = V.verify_candidates(cands, FakeRouter(response=FakeResponse(content=content)))
        self.assertTrue(result["ai_verified"])
        self.assertEqual(result["candidates_after"], 2)

    def test_router_error_fallback(self):
        cands = [mk_cand(), mk_cand("PAYOFF")]
        r = FakeRouter(raise_exc=RuntimeError("boom"))
        result = V.verify_candidates(cands, r)
        self.assertFalse(result["ai_verified"])
        self.assertIn("router_error", result["fallback_reason"])
        self.assertEqual(result["candidates_after"], 2)

    def test_router_fail_response_fallback(self):
        cands = [mk_cand()]
        r = FakeRouter(response=FakeResponse(ok=False, content="", reason="rate_limit"))
        result = V.verify_candidates(cands, r)
        self.assertFalse(result["ai_verified"])
        self.assertIn("router_fail", result["fallback_reason"])
        self.assertIn("rate_limit", result["fallback_reason"])

    def test_empty_response_fallback(self):
        cands = [mk_cand()]
        r = FakeRouter(response=FakeResponse(ok=True, content="   "))
        result = V.verify_candidates(cands, r)
        self.assertFalse(result["ai_verified"])
        self.assertEqual(result["fallback_reason"], "empty_response")

    def test_parse_error_fallback(self):
        cands = [mk_cand()]
        r = FakeRouter(response=FakeResponse(ok=True, content="not json at all"))
        result = V.verify_candidates(cands, r)
        self.assertFalse(result["ai_verified"])
        self.assertIn("parse_error", result["fallback_reason"])

    def test_parse_empty_results_fallback(self):
        cands = [mk_cand()]
        r = FakeRouter(response=FakeResponse(ok=True, content='{"results":[]}'))
        result = V.verify_candidates(cands, r)
        self.assertFalse(result["ai_verified"])
        self.assertIn("no valid entries", result["fallback_reason"])

    def test_out_of_range_index_uses_safe_fallback(self):
        cands = [mk_cand()]
        content = '{"results":[{"index":3,"verified":true,"confidence":10,"reason":"ok"}]}'
        result = V.verify_candidates(cands, FakeRouter(response=FakeResponse(content=content)))
        self.assertFalse(result["ai_verified"])
        self.assertIn("index out of range", result["fallback_reason"])
        self.assertEqual(result["candidates_after"], 1)
        self.assertFalse(result["verified_candidates"][0]["ai_verified"])

    def test_invalid_min_confidence_raises(self):
        for value in (-1, 11, 7.5, True, "7"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                V.verify_candidates([mk_cand()], FakeRouter(), min_confidence=value)

    def test_custom_threshold(self):
        cands = [mk_cand()]
        content = '{"results":[{"index":0,"verified":true,"confidence":8,"reason":"ok"}]}'
        r = FakeRouter(response=FakeResponse(ok=True, content=content))
        result = V.verify_candidates(cands, r, min_confidence=8)
        self.assertEqual(result["candidates_after"], 1)
        result2 = V.verify_candidates(cands, r, min_confidence=9)
        self.assertEqual(result2["candidates_after"], 0)

    def test_provider_used_tracking(self):
        cands = [mk_cand()]
        content = '{"results":[{"index":0,"verified":true,"confidence":9,"reason":"ok"}]}'
        states = {
            "groq": FakeState(last_success_ts=100.0),
            "gemini": FakeState(last_success_ts=50.0),
        }
        r = FakeRouter(response=FakeResponse(ok=True, content=content), states=states)
        result = V.verify_candidates(cands, r)
        self.assertEqual(result["ai_provider_used"], "groq")


class TestVerificationLogging(unittest.TestCase):
    def test_parse_error_does_not_log_raw_model_response(self):
        import contextlib
        import io

        secret_text = "PRIVATE_TRANSCRIPT_SENTINEL_7391"
        router = FakeRouter(response=FakeResponse(
            ok=True, content=f"invalid response containing {secret_text}"
        ))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = V.verify_candidates([mk_cand()], router)
        self.assertFalse(result["ai_verified"])
        self.assertIn("parse_error", result["fallback_reason"])
        self.assertNotIn(secret_text, stderr.getvalue())
        self.assertEqual(stderr.getvalue(), "")


class TestIntegrationWithRouter(unittest.TestCase):
    def test_full_flow_with_mock_adapter(self):
        import sys as _sys
        from pathlib import Path as _Path
        repo_root = _Path(__file__).resolve().parent.parent.parent
        if str(repo_root) not in _sys.path:
            _sys.path.insert(0, str(repo_root))
        from router import AIClipRouter, RouterConfig
        from router.adapters import MockAdapter, ok_response

        cands = [mk_cand("HOOK", "text1"), mk_cand("PAYOFF", "text2")]
        content = '{"results":[{"index":0,"verified":true,"confidence":9,"reason":"ok"},{"index":1,"verified":true,"confidence":8,"reason":"ok"}]}'
        adapter = MockAdapter("groq", [ok_response(content, 100)])
        cfg = RouterConfig(order=["groq"], max_retries=0, timeout_s=5.0)
        router = AIClipRouter({"groq": adapter}, cfg)
        result = V.verify_candidates(cands, router)
        self.assertTrue(result["ai_verified"])
        self.assertEqual(result["candidates_after"], 2)
        self.assertEqual(result["ai_provider_used"], "groq")
