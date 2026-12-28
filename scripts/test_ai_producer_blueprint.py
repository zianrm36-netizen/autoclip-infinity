import unittest

from scripts.ai_producer_blueprint import (
    BlueprintValidationError,
    format_blueprint,
    validate_blueprint,
)
from scripts.ai_producer_chat import parse_model_output


def valid_blueprint():
    return {
        "schema_version": 1,
        "campaign_type": "restorasi otomotif",
        "target_audience": "pengguna motor dan penggemar DIY",
        "objective": "menarik perhatian dan menjelaskan proses",
        "creative_concept": "transformasi sebelum dan sesudah",
        "clips": [{
            "clip_id": "CLIP_01",
            "category": "HOOK",
            "start_seconds": 1.0,
            "end_seconds": 12.5,
            "hook": "Motor ini berubah total dalam beberapa hari",
            "story_beat": "Tampilkan kondisi awal lalu potongan proses",
            "on_screen_text": "DARI KUSAM JADI BARU",
            "text_placement": "upper_third",
            "visual_direction": "Prioritaskan detail panel motor dan transisi before-after",
            "subtitle_style": "tebal, kontras tinggi, maksimal dua baris",
            "cta": "Lihat hasil akhirnya",
            "evidence": "Transkrip menyebut proses restorasi dan hasil pengecatan",
        }],
    }


class EditingBlueprintTests(unittest.TestCase):
    def test_validates_and_adds_non_authorizing_render_profile(self):
        result = validate_blueprint(valid_blueprint())
        self.assertEqual(result["render_profile"]["resolution"], "720x1280")
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])
        self.assertEqual(result["clips"][0]["start_seconds"], 1.0)

    def test_allows_missing_timestamps_without_inventing_them(self):
        data = valid_blueprint()
        data["clips"][0]["start_seconds"] = None
        data["clips"][0]["end_seconds"] = None
        result = validate_blueprint(data)
        self.assertIsNone(result["clips"][0]["start_seconds"])
        self.assertIn("timestamp perlu ditentukan", format_blueprint(result))

    def test_maximum_blueprint_text_stays_within_termux_and_workflow_input_budget(self):
        import json
        data = valid_blueprint()
        for field in ("campaign_type", "target_audience", "objective", "creative_concept"):
            data[field] = "X" * 250
        clip = data["clips"][0]
        for field in ("hook", "story_beat", "on_screen_text", "visual_direction", "subtitle_style", "cta", "evidence"):
            clip[field] = "X" * 250
        data["clips"] = [dict(clip, clip_id=f"CLIP_{index:02d}") for index in range(1, 6)]
        data["campaign_rules"] = {
            "must_include": ["I" + str(index) + "X" * 118 for index in range(10)],
            "must_avoid": ["A" + str(index) + "Y" * 118 for index in range(10)],
            "required_cta": "C" * 120,
            "required_hashtags": ["#" + "h" * 39 + str(index) for index in range(10)],
            "platform": "tiktok",
            "max_clip_duration_seconds": 60,
        }
        result = validate_blueprint(data)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))), 16000)

    def test_validates_and_formats_explicit_campaign_compliance_rules(self):
        data = valid_blueprint()
        data["campaign_rules"] = {
            "must_include": ["Honda ADV 150"],
            "must_avoid": ["klaim termurah"],
            "required_cta": "Cek link di bio",
            "required_hashtags": ["#honda", "#adv150"],
            "platform": "tiktok",
            "max_clip_duration_seconds": 45,
        }
        result = validate_blueprint(data)
        self.assertEqual(result["campaign_rules"]["must_include"], ["Honda ADV 150"])
        self.assertEqual(result["campaign_rules"]["max_clip_duration_seconds"], 45)
        formatted = format_blueprint(result)
        self.assertIn("ATURAN CAMPAIGN (WAJIB)", formatted)
        self.assertIn("Cek link di bio", formatted)

    def test_rejects_campaign_rules_that_require_and_prohibit_the_same_text(self):
        data = valid_blueprint()
        data["campaign_rules"] = {
            "must_include": ["Honda ADV"],
            "must_avoid": ["Honda"],
        }
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)

    def test_rejects_invalid_campaign_hashtag_and_duration(self):
        data = valid_blueprint()
        data["campaign_rules"] = {"required_hashtags": ["not-a-hashtag"]}
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)
        data["campaign_rules"] = {"max_clip_duration_seconds": 9}
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)

    def test_allows_empty_evidence_for_creative_only_blueprints(self):
        data = valid_blueprint()
        data["clips"][0]["evidence"] = ""
        result = validate_blueprint(data)
        self.assertEqual(result["clips"][0]["evidence"], "")
        self.assertIn("Belum ada kutipan sumber", format_blueprint(result))

    def test_rejects_one_sided_or_invalid_timestamp(self):
        data = valid_blueprint()
        data["clips"][0]["end_seconds"] = None
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)
        data = valid_blueprint()
        data["clips"][0]["end_seconds"] = 100
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)

    def test_rejects_unknown_category_and_placement(self):
        data = valid_blueprint()
        data["clips"][0]["category"] = "VIRAL"
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)
        data = valid_blueprint()
        data["clips"][0]["text_placement"] = "outside_frame"
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)

    def test_rejects_empty_or_oversized_clip_lists(self):
        data = valid_blueprint()
        data["clips"] = []
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)
        data = valid_blueprint()
        data["clips"] = data["clips"] * 6
        with self.assertRaises(BlueprintValidationError):
            validate_blueprint(data)

    def test_model_blueprint_envelope_is_validated(self):
        import json
        raw = json.dumps({"reply": "Ini rancangan editing.", "blueprint": valid_blueprint()})
        result = parse_model_output(raw)
        self.assertIn("EDITING BLUEPRINT", result["reply"])
        self.assertEqual(result["blueprint"]["clips"][0]["category"], "HOOK")

    def test_invalid_model_blueprint_is_rejected(self):
        import json
        data = valid_blueprint()
        data["clips"][0]["start_seconds"] = -5
        with self.assertRaises(BlueprintValidationError):
            parse_model_output(json.dumps({"reply": "Rancangan", "blueprint": data}))


if __name__ == "__main__":
    unittest.main()
