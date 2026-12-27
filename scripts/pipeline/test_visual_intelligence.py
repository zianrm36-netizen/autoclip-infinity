import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.pipeline.visual_intelligence import (
    VisualAnalysisError,
    _parse_model_json,
    analyze_video,
    attach_visual_context,
    sample_timestamps,
)


class FakeCompleted:
    def __init__(self, stdout=b"", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


class VisualIntelligenceTests(unittest.TestCase):
    def test_samples_are_bounded_and_inside_duration(self):
        stamps = sample_timestamps(1000, 6)
        self.assertEqual(len(stamps), 6)
        self.assertTrue(all(0 < value < 1000 for value in stamps))
        self.assertEqual(sample_timestamps(4), [2.0])
        self.assertEqual(len(sample_timestamps(48, 4)), 4)

    def test_rejects_invalid_sampling_arguments(self):
        for duration in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                sample_timestamps(duration)
        with self.assertRaises(ValueError):
            sample_timestamps(10, 7)

    def test_model_response_requires_exact_scene_count_and_fields(self):
        valid = json.dumps({"scenes": [
            {"description": "Motor terlihat dari samping", "action": "Diam", "objects": ["motor"], "text_regions": ["atas"]}
        ]})
        result = _parse_model_json(valid, [2.0])
        self.assertEqual(result[0]["timestamp_seconds"], 2.0)
        with self.assertRaises(VisualAnalysisError):
            _parse_model_json('{"scenes":[]}', [2.0])

    def test_model_response_accepts_fenced_json_and_surrounding_text(self):
        valid = json.dumps({"scenes": [
            {"description": "Motor terlihat dari samping", "action": "Diam", "objects": ["motor"], "text_regions": []}
        ]})
        result = _parse_model_json("Berikut hasil analisis:\n```json\n" + valid + "\n```", [2.0])
        self.assertEqual(result[0]["description"], "Motor terlihat dari samping")

    def test_attaches_only_temporally_local_frame_evidence(self):
        candidates = [{"start_seconds": 10, "end_seconds": 20}]
        scenes = [
            {"timestamp_seconds": 8.5, "description": "near opening"},
            {"timestamp_seconds": 15, "description": "panel motor"},
            {"timestamp_seconds": 21.5, "description": "near ending"},
            {"timestamp_seconds": 6.9, "description": "unrelated earlier scene"},
            {"timestamp_seconds": 23.1, "description": "unrelated later scene"},
            {"timestamp_seconds": 80, "description": "far away"},
        ]
        result = attach_visual_context(candidates, scenes)
        descriptions = [scene["description"] for scene in result[0]["visual_context"]]
        self.assertEqual(descriptions, ["panel motor", "near opening", "near ending"])
        self.assertNotIn("unrelated earlier scene", descriptions)
        self.assertNotIn("unrelated later scene", descriptions)

    def test_does_not_attach_a_distant_frame_before_candidate_start(self):
        candidates = [{"start_seconds": 66, "end_seconds": 91.88}]
        scenes = [
            {"timestamp_seconds": 54.2, "description": "unrelated earlier review segment"},
            {"timestamp_seconds": 90.333, "description": "participants reviewing sample photos"},
        ]
        result = attach_visual_context(candidates, scenes)
        self.assertEqual(
            [scene["description"] for scene in result[0]["visual_context"]],
            ["participants reviewing sample photos"],
        )

    def test_missing_key_fails_closed_without_video_access(self):
        result = analyze_video("missing.mp4", api_key="")
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason"], "missing_api_key")

    def test_zai_key_uses_only_glm_4_6v_flash_for_vision(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"40.0")
            return FakeCompleted(b"jpeg-bytes")

        response = Mock()
        response.status_code = 200
        response.json.return_value = {"choices": [{"message": {"content": json.dumps({
            "scenes": [
                {"description": f"Frame {i}", "action": "terlihat", "objects": ["motor"], "text_regions": []}
                for i in range(4)
            ]
        })}}]}
        post = Mock(return_value=response)
        with patch.dict("os.environ", {"ZAI_API_KEY": "zai-secret"}, clear=True):
            result = analyze_video("video.mp4", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "zai")
        self.assertEqual(result["model"], "glm-4.6v-flash")
        self.assertEqual(result["frames_analyzed"], 4)
        self.assertNotIn("zai-secret", json.dumps(result))
        self.assertEqual(post.call_args.args[0], "https://api.z.ai/api/paas/v4/chat/completions")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer zai-secret")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "glm-4.6v-flash")
        image_parts = [part for part in payload["messages"][0]["content"] if part["type"] == "image_url"]
        self.assertEqual(len(image_parts), 4)
        self.assertTrue(image_parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_zai_rate_limit_falls_back_to_gemini(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        zai_response = Mock()
        zai_response.status_code = 429
        gemini_response = Mock()
        gemini_response.status_code = 200
        gemini_response.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [
                {"description": "Kamera terlihat", "action": "dipegang", "objects": ["kamera"], "text_regions": []},
                {"description": "Kamera ditampilkan dari dekat", "action": "dipegang", "objects": ["kamera"], "text_regions": []}
            ]})
        }]}}]}
        post = Mock(side_effect=[zai_response, gemini_response])
        with patch.dict("os.environ", {
            "ZAI_API_KEY": "zai-secret",
            "GEMINI_API_KEY": "gemini-secret",
            "GEMINI_VISION_MODEL": "gemini-3.5-flash-lite",
        }, clear=True):
            result = analyze_video("video.mp4", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["primary_provider"], "zai")
        self.assertEqual(result["fallback_reason"], "zai_rate_limit")
        self.assertEqual(result["frames_analyzed"], 2)
        self.assertEqual(post.call_count, 2)
        self.assertNotIn("zai-secret", json.dumps(result))
        self.assertNotIn("gemini-secret", json.dumps(result))

    def test_zai_structured_scene_labels_are_normalized(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        response = Mock()
        response.status_code = 200
        response.json.return_value = {"choices": [{"message": {"content": json.dumps({
            "scenes": [{
                "description": "Kamera terlihat jelas",
                "action": "sedang dipegang",
                "objects": [{"name": "kamera"}, {"label": "tangan"}],
                "text_regions": [{"text": "Kodak"}, {"content": "16MP"}],
            }, {
                "description": "Kamera kedua terlihat jelas",
                "action": "sedang ditunjukkan",
                "objects": ["kamera"],
                "text_regions": ["Kodak"],
            }]
        })}}]}
        post = Mock(return_value=response)
        with patch.dict("os.environ", {"ZAI_API_KEY": "zai-secret", "GEMINI_API_KEY": ""}, clear=True):
            result = analyze_video("video.mp4", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "zai")
        self.assertEqual(result["scenes"][0]["objects"], ["kamera", "tangan"])
        self.assertEqual(result["scenes"][0]["text_regions"], ["Kodak", "16MP"])
        post.assert_called_once()

    def test_zai_malformed_scene_schema_falls_back_to_gemini(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        zai_response = Mock()
        zai_response.status_code = 200
        zai_response.json.return_value = {"choices": [{"message": {"content": json.dumps({
            "scenes": [{
                "description": "Kamera terlihat",
                "action": "dipegang",
                "objects": [123],
                "text_regions": [],
            }, {
                "description": "Kamera kedua terlihat",
                "action": "dipegang",
                "objects": ["kamera"],
                "text_regions": [],
            }]
        })}}]}
        gemini_response = Mock()
        gemini_response.status_code = 200
        gemini_response.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [{
                "description": "Kamera terlihat jelas",
                "action": "sedang dipegang",
                "objects": ["kamera"],
                "text_regions": [{"text": "Kodak logo"}],
            }, {
                "description": "Kamera kedua terlihat jelas",
                "action": "sedang dipegang",
                "objects": ["kamera"],
                "text_regions": [],
            }]})
        }]}}]}
        post = Mock(side_effect=[zai_response, gemini_response])
        with patch.dict("os.environ", {
            "ZAI_API_KEY": "zai-secret",
            "GEMINI_API_KEY": "gemini-secret",
            "GEMINI_VISION_MODEL": "gemini-3.5-flash-lite",
        }, clear=True):
            result = analyze_video("video.mp4", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["primary_provider"], "zai")
        self.assertEqual(result["fallback_reason"], "zai_invalid_response")
        self.assertEqual(result["frames_analyzed"], 2)
        self.assertEqual(post.call_count, 2)
        self.assertNotIn("zai-secret", json.dumps(result))
        self.assertNotIn("gemini-secret", json.dumps(result))

    def test_zai_timeout_falls_back_to_gemini(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        gemini_response = Mock()
        gemini_response.status_code = 200
        gemini_response.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [
                {"description": "Kamera sedang diuji", "action": "dipegang", "objects": ["kamera"], "text_regions": []},
                {"description": "Kamera ditunjukkan", "action": "dipegang", "objects": ["kamera"], "text_regions": []}
            ]})
        }]}}]}
        def post(url, **kwargs):
            if "api.z.ai" in url:
                raise __import__("requests").Timeout("read timed out")
            return gemini_response

        with patch.dict("os.environ", {
            "ZAI_API_KEY": "zai-secret",
            "GEMINI_API_KEY": "gemini-secret",
            "GEMINI_VISION_MODEL": "gemini-3.5-flash-lite",
        }, clear=True):
            result = analyze_video("video.mp4", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["primary_provider"], "zai")
        self.assertEqual(result["fallback_reason"], "zai_timeout")
        self.assertEqual(result["frames_analyzed"], 2)

    def test_gemini_503_retries_same_model_once_then_succeeds(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        unavailable = Mock(status_code=503)
        success = Mock(status_code=200)
        success.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [
                {"description": "Presenter memegang kamera", "action": "menunjukkan kamera", "objects": ["kamera"], "text_regions": []},
                {"description": "Foto contoh ditampilkan", "action": "memperlihatkan foto", "objects": ["foto"], "text_regions": []},
            ]})
        }]}}]}
        post = Mock(side_effect=[unavailable, success])
        with patch.dict("os.environ", {
            "GEMINI_VISION_MODEL": "gemini-primary",
            "GEMINI_VISION_FALLBACK_MODELS": "",
        }, clear=True), patch("scripts.pipeline.visual_intelligence.time.sleep"):
            result = analyze_video("video.mp4", api_key="gemini-secret", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["model"], "gemini-primary")
        self.assertEqual(result["frames_analyzed"], 2)
        self.assertEqual(post.call_count, 2)
        self.assertTrue(all("gemini-primary" in call.args[0] for call in post.call_args_list))

    def test_gemini_503_rotates_to_configured_fallback_model(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        unavailable = Mock(status_code=503)
        success = Mock(status_code=200)
        success.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [
                {"description": "Presenter memegang kamera", "action": "menunjukkan kamera", "objects": ["kamera"], "text_regions": []},
                {"description": "Foto contoh ditampilkan", "action": "memperlihatkan foto", "objects": ["foto"], "text_regions": []},
            ]})
        }]}}]}
        post = Mock(side_effect=[unavailable, success])
        with patch.dict("os.environ", {
            "GEMINI_VISION_MODEL": "gemini-primary",
            "GEMINI_VISION_FALLBACK_MODELS": "gemini-fallback",
        }, clear=True), patch("scripts.pipeline.visual_intelligence.time.sleep"):
            result = analyze_video("video.mp4", api_key="gemini-secret", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["model"], "gemini-fallback")
        self.assertEqual(post.call_count, 2)
        self.assertIn("gemini-primary", post.call_args_list[0].args[0])
        self.assertIn("gemini-fallback", post.call_args_list[1].args[0])

    def test_zai_http_503_falls_back_to_gemini(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"20.0")
            return FakeCompleted(b"jpeg-bytes")

        zai_unavailable = Mock(status_code=503)
        gemini_success = Mock(status_code=200)
        gemini_success.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [
                {"description": "Presenter memegang kamera", "action": "menunjukkan kamera", "objects": ["kamera"], "text_regions": []},
                {"description": "Foto contoh ditampilkan", "action": "memperlihatkan foto", "objects": ["foto"], "text_regions": []},
            ]})
        }]}}]}
        post = Mock(side_effect=[zai_unavailable, gemini_success])
        with patch.dict("os.environ", {
            "ZAI_API_KEY": "zai-secret",
            "GEMINI_API_KEY": "gemini-secret",
            "GEMINI_VISION_MODEL": "gemini-primary",
        }, clear=True):
            result = analyze_video("video.mp4", runner=runner, post=post)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["primary_provider"], "zai")
        self.assertEqual(result["fallback_reason"], "zai_http_503")
        self.assertEqual(result["frames_analyzed"], 2)
        self.assertEqual(post.call_count, 2)

    def test_live_request_uses_bounded_frames_and_redacts_api_key(self):
        def runner(args, **kwargs):
            if args[0] == "ffprobe":
                return FakeCompleted(b"40.0")
            return FakeCompleted(b"jpeg-bytes")

        response = Mock()
        response.status_code = 200
        response.json.return_value = {"candidates": [{"content": {"parts": [{
            "text": json.dumps({"scenes": [
                {"description": f"Frame {i}", "action": "terlihat", "objects": ["motor"], "text_regions": []}
                for i in range(4)
            ]})
        }]}}]}
        post = Mock(return_value=response)
        result = analyze_video("video.mp4", api_key="secret-test", runner=runner, post=post)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["frames_analyzed"], 4)
        self.assertNotIn("secret-test", json.dumps(result))
        payload = post.call_args.kwargs["json"]
        prompt_text = payload["contents"][0]["parts"][0]["text"]
        self.assertIn("teks/caption yang sudah terlihat atau tertanam", prompt_text)
        self.assertIn("bukan lokasi area kosong atau safe zone", prompt_text)
        self.assertLessEqual(len(payload["contents"][0]["parts"]), 1 + 2 * 4)


if __name__ == "__main__":
    unittest.main()
