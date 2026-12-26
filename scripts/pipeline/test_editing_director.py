import json
import unittest

from scripts.pipeline.editing_director import direct_candidates, parse_directions


class FakeResponse:
    def __init__(self, content, ok=True):
        self.content = content
        self.ok = ok


class FakeRouter:
    def __init__(self, content, ok=True):
        self.content = content
        self.ok = ok
        self.calls = []

    def route_call(self, messages):
        self.calls.append(messages)
        return FakeResponse(self.content, self.ok)


class EditingDirectorTests(unittest.TestCase):
    def test_validates_and_orders_directions(self):
        raw = json.dumps({"directions": [
            {"index": 1, "on_screen_text": "HASIL AKHIR", "text_placement": "lower_third",
             "visual_direction": "Tampilkan hasil", "subtitle_style": "tebal"},
            {"index": 0, "on_screen_text": "MOTOR INI BERUBAH", "text_placement": "upper_third",
             "visual_direction": "Sorot bodi", "subtitle_style": "kontras"},
        ]})
        result = parse_directions(raw, 2)
        self.assertEqual([item["index"] for item in result], [0, 1])

    def test_rejects_unknown_placement_and_duplicate_index(self):
        invalid = {"directions": [
            {"index": 0, "on_screen_text": "HOOK", "text_placement": "outside",
             "visual_direction": "detail", "subtitle_style": "tebal"}
        ]}
        with self.assertRaises(ValueError):
            parse_directions(json.dumps(invalid), 1)
        invalid["directions"][0]["text_placement"] = "top"
        invalid["directions"].append(dict(invalid["directions"][0]))
        with self.assertRaises(ValueError):
            parse_directions(json.dumps(invalid), 2)

    def test_provider_result_attaches_only_advisory_fields(self):
        content = json.dumps({"directions": [
            {"index": 0, "on_screen_text": "RESTORASI TOTAL", "text_placement": "upper_third",
             "visual_direction": "Sorot bodi motor", "subtitle_style": "tebal dan kontras"}
        ]})
        candidate = {"category": "HOOK", "start_seconds": 1, "end_seconds": 10, "evidence": "cat"}
        strategy = {"campaign_type": "restoration_transformation", "primary_angle": "before and after"}
        router = FakeRouter(content)
        result = direct_candidates([candidate], router, strategy)
        self.assertIn("restoration_transformation", router.calls[0][0]["content"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["candidates"][0]["on_screen_text"], "RESTORASI TOTAL")
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_invalid_provider_output_keeps_original_candidate_unmodified(self):
        candidate = {"category": "HOOK", "start_seconds": 1, "end_seconds": 10}
        result = direct_candidates([candidate], FakeRouter('{"directions":[]}'))
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("on_screen_text", result["candidates"][0])


if __name__ == "__main__":
    unittest.main()
