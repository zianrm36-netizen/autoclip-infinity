from __future__ import annotations

import unittest

from scripts.pipeline.campaign_compliance import assess_campaign_compliance


def candidate(
    *,
    transcript: str = "Proses restorasi motor terlihat jelas",
    overlay: str = "MOTOR INI BERUBAH",
    start: float = 0.0,
    end: float = 30.0,
):
    return {
        "start_seconds": start,
        "end_seconds": end,
        "evidence": transcript,
        "segmen": {"hook": {"teks": transcript}},
        "on_screen_text": overlay,
        "overlay_events": [{"on_screen_text": overlay}],
    }


class CampaignComplianceTests(unittest.TestCase):
    def test_no_rules_preserve_candidates_without_authorizing_execution(self):
        items, report = assess_campaign_compliance([candidate()], {})
        self.assertEqual(len(items), 1)
        self.assertEqual(report["status"], "not_required")
        self.assertFalse(report["execution_authorized"])
        self.assertFalse(report["drive_write_authorized"])

    def test_visual_only_campaign_rules_are_reported_as_advisory(self):
        items, report = assess_campaign_compliance(
            [candidate()], {"visual_requirements": ["Tampilkan before-after"]}
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(report["status"], "pending_post_render_verification")
        self.assertIn("post-render AI QC fail-closed", report["visual_requirements_enforcement"])

    def test_required_phrase_can_be_grounded_in_transcript_or_overlay(self):
        items, report = assess_campaign_compliance(
            [candidate()], {"must_include": ["Proses restorasi motor"]}
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(report["status"], "passed")

    def test_missing_mandatory_phrase_rejects_candidate(self):
        items, report = assess_campaign_compliance(
            [candidate()], {"must_include": ["Honda ADV 150"]}
        )
        self.assertEqual(items, [])
        self.assertEqual(report["status"], "rejected")
        self.assertIn("required_phrase_missing", report["items"][0]["reasons"][0])

    def test_compliance_does_not_stitch_separate_story_stages_into_fake_phrase(self):
        item = candidate(transcript="")
        item["segmen"] = {
            "hook": {"teks": "Honda"},
            "payoff": {"teks": "ADV 150"},
        }
        items, report = assess_campaign_compliance(
            [item], {"must_include": ["Honda ADV 150"]}
        )
        self.assertEqual(items, [])
        self.assertIn("required_phrase_missing", report["items"][0]["reasons"][0])

    def test_prohibited_phrase_in_source_transcript_rejects_candidate(self):
        items, report = assess_campaign_compliance(
            [candidate(transcript="Produk ini dijamin paling murah")],
            {"must_avoid": ["dijamin paling murah"]},
        )
        self.assertEqual(items, [])
        self.assertIn("prohibited_phrase_present", report["items"][0]["reasons"][0])

    def test_required_cta_and_hashtags_are_recorded_for_caption_metadata(self):
        items, report = assess_campaign_compliance(
            [candidate(overlay="Follow untuk lihat hasil restorasi")],
            {
                "required_cta": "Follow untuk lihat hasil restorasi",
                "required_hashtags": ["#restorasi", "#honda"],
                "platform": "tiktok",
            },
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(report["caption_text"], "Follow untuk lihat hasil restorasi #restorasi #honda")
        self.assertEqual(report["platform"], "tiktok")

    def test_required_cta_missing_rejects_candidate(self):
        items, report = assess_campaign_compliance(
            [candidate()], {"required_cta": "Klik keranjang kuning"}
        )
        self.assertEqual(items, [])
        self.assertIn("required_cta_missing", report["items"][0]["reasons"])

    def test_max_clip_duration_is_enforced(self):
        items, report = assess_campaign_compliance(
            [candidate(start=0, end=35)], {"max_clip_duration_seconds": 30}
        )
        self.assertEqual(items, [])
        self.assertIn("clip_duration_exceeds_campaign_limit", report["items"][0]["reasons"])

    def test_partial_compliance_keeps_only_passing_candidates(self):
        good = candidate()
        bad = candidate(transcript="Tidak ada nama produk")
        items, report = assess_campaign_compliance(
            [good, bad], {"must_include": ["Proses restorasi motor"]}
        )
        self.assertEqual(items, [good])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["rejected"], 1)


if __name__ == "__main__":
    unittest.main()
