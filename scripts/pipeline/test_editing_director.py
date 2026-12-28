import json
import unittest

from scripts.pipeline.editing_director import (
    direct_candidates, parse_adaptive_directions, parse_directions,
)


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



class SequenceRouter:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = []

    def route_call(self, messages):
        self.calls.append(messages)
        index = min(len(self.calls) - 1, len(self.contents) - 1)
        return FakeResponse(self.contents[index])


def harp_candidate():
    return {
        "tipe": "harp",
        "skor_harp": 8.4,
        "start_seconds": 10.0,
        "end_seconds": 42.5,
        "segmen": {
            "hook": {"start": 10.0, "end": 12.0, "teks": "Lihat perubahan motor ini", "skor": 8},
            "attention": {"start": 12.0, "end": 24.0, "teks": "Kondisi awalnya rusak dan banyak bagian retak", "skor": 7},
            "reveal": {"start": 24.0, "end": 30.0, "teks": "Proses pengecatan akhirnya dimulai", "skor": 8},
            "payoff": {"start": 30.0, "end": 42.0, "teks": "Hasil akhirnya sekarang mengkilap", "skor": 9},
        },
        "evidence": "Lihat perubahan motor ini",
        "visual_context": [{
            "timestamp_seconds": 25.0, "description": "motor sedang dicat",
            "text_regions": ["upper left", "lower third"],
        }],
    }


def ai_editorial_candidate():
    candidate = harp_candidate()
    candidate["tipe"] = "ai_editorial"
    candidate["editorial_framework"] = "AI_EDITORIAL_1.0"
    candidate["editorial_score"] = 8.4
    candidate.pop("skor_harp", None)
    return candidate


def adaptive_payload(stage_names=("hook", "attention", "reveal", "payoff")):
    return {"directions": [{
        "index": 0,
        "subtitle_style": "bold",
        "stages": [{
            "stage": name,
            "on_screen_text": f"TEKS {name.upper()}",
            "text_placement": "upper_third" if name in {"hook", "reveal"} else "lower_third",
            "visual_direction": f"Fokus visual {name}",
        } for name in stage_names],
    }]}


class EditingDirectorTests(unittest.TestCase):
    def test_legacy_parser_validates_and_orders_directions(self):
        raw = json.dumps({"directions": [
            {"index": 1, "on_screen_text": "HASIL AKHIR", "text_placement": "lower_third",
             "visual_direction": "Tampilkan hasil", "subtitle_style": "clean"},
            {"index": 0, "on_screen_text": "MOTOR INI BERUBAH", "text_placement": "upper_third",
             "visual_direction": "Sorot bodi", "subtitle_style": "bold"},
        ]})
        result = parse_directions(raw, 2)
        self.assertEqual([item["index"] for item in result], [0, 1])

    def test_rejects_unknown_placement_and_duplicate_index(self):
        invalid = {"directions": [
            {"index": 0, "on_screen_text": "HOOK", "text_placement": "outside",
             "visual_direction": "detail", "subtitle_style": "bold"}
        ]}
        with self.assertRaises(ValueError):
            parse_directions(json.dumps(invalid), 1)
        invalid["directions"][0]["text_placement"] = "top"
        invalid["directions"].append(dict(invalid["directions"][0]))
        with self.assertRaises(ValueError):
            parse_directions(json.dumps(invalid), 2)

    def test_adaptive_direction_uses_exact_harp_stage_set(self):
        candidate = harp_candidate()
        parsed = parse_adaptive_directions(json.dumps(adaptive_payload()), [candidate])
        self.assertEqual([item["stage"] for item in parsed[0]["stages"]],
                         ["hook", "attention", "reveal", "payoff"])
        invalid = adaptive_payload(("hook", "attention", "reveal"))
        with self.assertRaisesRegex(ValueError, "jumlah arahan tahap"):
            parse_adaptive_directions(json.dumps(invalid), [candidate])

    def test_provider_result_creates_timed_stage_overlays_without_changing_harp_times(self):
        candidate = harp_candidate()
        original_start, original_end = candidate["start_seconds"], candidate["end_seconds"]
        router = FakeRouter(json.dumps(adaptive_payload()))
        result = direct_candidates(
            [candidate], router,
            {"campaign_type": "restoration_transformation", "primary_angle": "before and after"},
        )
        self.assertEqual(result["status"], "success")
        enriched = result["candidates"][0]
        self.assertEqual(enriched["start_seconds"], original_start)
        self.assertEqual(enriched["end_seconds"], original_end)
        self.assertEqual(
            [(event["stage"], event["start_seconds"], event["end_seconds"])
             for event in enriched["overlay_events"]],
            [
                ("hook", 10.0, 12.0),
                ("attention", 12.0, 14.5),
                ("reveal", 24.0, 26.5),
                ("payoff", 30.0, 32.5),
            ],
        )
        self.assertEqual(enriched["subtitle_style"], "bold")
        self.assertIn("restoration_transformation", router.calls[0][0]["content"])
        self.assertIn("text_regions", router.calls[0][0]["content"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_director_targets_the_same_score_selected_clip_not_first_five(self):
        candidates = [harp_candidate() for _ in range(6)]
        for index, candidate in enumerate(candidates):
            candidate["start_seconds"] = 10.0 + index * 50
            candidate["end_seconds"] = candidate["start_seconds"] + 32.5
            candidate["segmen"]["hook"]["start"] = candidate["start_seconds"]
            candidate["segmen"]["hook"]["end"] = candidate["start_seconds"] + 2.0
            candidate["segmen"]["attention"]["start"] = candidate["start_seconds"] + 2.0
            candidate["segmen"]["attention"]["end"] = candidate["start_seconds"] + 14.0
            candidate["segmen"]["reveal"]["start"] = candidate["start_seconds"] + 14.0
            candidate["segmen"]["reveal"]["end"] = candidate["start_seconds"] + 20.0
            candidate["segmen"]["payoff"]["start"] = candidate["start_seconds"] + 20.0
            candidate["segmen"]["payoff"]["end"] = candidate["start_seconds"] + 32.0
            candidate["rule_score"] = 10 + index
        candidates[5]["rule_score"] = 99
        payload = adaptive_payload()
        result = direct_candidates(candidates, FakeRouter(json.dumps(payload)), max_candidates=1)
        self.assertEqual(result["status"], "success")
        self.assertNotIn("overlay_events", result["candidates"][0])
        self.assertIn("overlay_events", result["candidates"][5])


    def test_ai_editorial_candidate_uses_same_bounded_stage_direction_contract(self):
        candidate = ai_editorial_candidate()
        router = FakeRouter(json.dumps(adaptive_payload()))
        result = direct_candidates([candidate], router)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["candidates"][0]["tipe"], "ai_editorial")
        self.assertEqual(
            [event["stage"] for event in result["candidates"][0]["overlay_events"]],
            ["hook", "attention", "reveal", "payoff"],
        )
        self.assertIn("AI-selected editorial candidates", router.calls[0][0]["content"])
        self.assertNotIn("Verified HARP candidates", router.calls[0][0]["content"])

    def test_validated_ai_producer_blueprint_is_included_as_advisory_editing_context(self):
        blueprint = {
            "schema_version": 1,
            "creative_concept": "Tampilkan perubahan bodi secara bertahap",
            "clips": [{"category": "HOOK", "on_screen_text": "MOTOR INI BERUBAH"}],
            "campaign_rules": {
                "must_include": ["Honda ADV 150"],
                "must_avoid": ["klaim termurah"],
                "required_cta": "Cek link di bio",
                "max_clip_duration_seconds": 45,
            },
        }
        campaign = {"confidence": 0, "producer_blueprint": blueprint}
        router = FakeRouter(json.dumps(adaptive_payload()))
        result = direct_candidates([harp_candidate()], router, campaign)
        self.assertEqual(result["status"], "success")
        self.assertIn("Tampilkan perubahan bodi secara bertahap", router.calls[0][0]["content"])
        self.assertIn("Honda ADV 150", router.calls[0][0]["content"])
        self.assertIn("campaign_rules", router.calls[0][0]["content"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_moment_gets_single_moment_direction_not_fake_harp_stages(self):
        candidate = {
            "tipe": "moment", "start_seconds": 5.0, "end_seconds": 34.0,
            "segmen": {"hook": {"start": 5.0, "end": 6.5, "teks": "Wkwk lucu banget"}},
            "evidence": "Wkwk lucu banget",
        }
        payload = adaptive_payload(("moment",))
        result = direct_candidates([candidate], FakeRouter(json.dumps(payload)))
        self.assertEqual(result["status"], "success")
        self.assertEqual([event["stage"] for event in result["candidates"][0]["overlay_events"]], ["moment"])
        self.assertEqual(result["candidates"][0]["overlay_events"][0]["start_seconds"], 5.0)

    def test_invalid_provider_output_keeps_original_candidate_unmodified(self):
        candidate = harp_candidate()
        result = direct_candidates([candidate], FakeRouter('{"directions":[]}'))
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("jumlah adaptive directions", result["reason"])
        self.assertEqual(result["repair_attempts"], 2)
        self.assertNotIn("overlay_events", result["candidates"][0])
        self.assertNotIn("on_screen_text", result["candidates"][0])


    def test_adaptive_parser_accepts_fenced_json(self):
        parsed = parse_adaptive_directions(
            " ```json" + chr(10) + json.dumps(adaptive_payload()) + chr(10) + "``` ",
            [harp_candidate()],
        )
        self.assertEqual(parsed[0]["stages"][0]["stage"], "hook")

    def test_director_repairs_one_invalid_schema_response(self):
        router = SequenceRouter(['{"directions":[]}', json.dumps(adaptive_payload())])
        result = direct_candidates([harp_candidate()], router)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["repair_attempts"], 2)
        self.assertEqual(len(router.calls), 2)
        self.assertIn("FORMAT REPAIR REQUIRED", router.calls[1][0]["content"])

    def test_rejects_model_authored_timing_fields(self):
        candidate = harp_candidate()
        payload = adaptive_payload()
        payload["directions"][0]["stages"][0]["start_seconds"] = 999
        parsed = parse_adaptive_directions(json.dumps(payload), [candidate])
        self.assertNotIn("start_seconds", parsed[0]["stages"][0])


if __name__ == "__main__":
    unittest.main()
