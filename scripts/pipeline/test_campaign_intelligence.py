import json
import unittest

from scripts.pipeline.campaign_intelligence import (
    analyze_campaign, parse_campaign_strategy,
)


VALID = {
    "campaign_type": "restoration_transformation",
    "confidence": 9,
    "evidence_basis": "both",
    "evidence": ["Motor awalnya rusak", "motor sedang dicat"],
    "audience_promise": "Melihat perubahan motor dari awal hingga akhir",
    "primary_angle": "Transformasi visual sebelum dan sesudah",
    "hook_strategy": "Tampilkan hasil akhir lalu tarik ke kondisi awal",
    "narrative_arc": "Kondisi awal, proses perbaikan, lalu hasil akhir",
    "cta_strategy": "Ajak penonton menilai hasil restorasi",
}


class Response:
    ok = True
    content = json.dumps(VALID, ensure_ascii=False)


class Router:
    def __init__(self, response=None):
        self.response = response or Response()
        self.calls = []

    def route_call(self, messages):
        self.calls.append(messages)
        return self.response


class CampaignIntelligenceTests(unittest.TestCase):
    def test_parse_valid_strategy(self):
        result = parse_campaign_strategy(json.dumps(VALID, ensure_ascii=False))
        self.assertEqual(result["campaign_type"], "restoration_transformation")
        self.assertEqual(result["confidence"], 9)

    def test_rejects_unknown_campaign_and_invalid_confidence(self):
        for field, value in (("campaign_type", "medical_advice"), ("confidence", True),
                             ("confidence", 11), ("evidence_basis", "guess")):
            invalid = dict(VALID)
            invalid[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                parse_campaign_strategy(json.dumps(invalid))

    def test_blank_strategy_copy_uses_safe_neutral_defaults(self):
        invalid = dict(VALID, audience_promise="", cta_strategy=None)
        result = parse_campaign_strategy(json.dumps(invalid, ensure_ascii=False))
        self.assertEqual(result["audience_promise"], "Membantu penonton memahami isi video.")
        self.assertEqual(result["cta_strategy"], "Tutup tanpa CTA promosi.")

    def test_rejects_ungrounded_evidence(self):
        with self.assertRaisesRegex(ValueError, "tidak ditemukan"):
            parse_campaign_strategy(
                json.dumps(VALID, ensure_ascii=False),
                allowed_evidence=["Motor awalnya rusak", "Sekarang hasilnya kinclong"],
            )

    def test_rejects_unbounded_or_missing_strategy_fields(self):
        invalid = dict(VALID, hook_strategy="x" * 121)
        with self.assertRaises(ValueError):
            parse_campaign_strategy(json.dumps(invalid))
        invalid = dict(VALID)
        invalid["evidence"] = ["x" * 141]
        with self.assertRaises(ValueError):
            parse_campaign_strategy(json.dumps(invalid))
        invalid["evidence"] = []
        with self.assertRaises(ValueError):
            parse_campaign_strategy(json.dumps(invalid))

    def test_analysis_uses_bounded_evidence_and_is_advisory(self):
        router = Router()
        result = analyze_campaign(
            [{"text": "Motor awalnya rusak"}, {"text": "Sekarang hasilnya kinclong"}],
            [{"timestamp_seconds": 10, "description": "motor sedang dicat",
              "action": "pengecatan", "objects": ["motor"]}],
            [{"category": "HOOK", "evidence": "lihat kondisi awal"}],
            router,
        )
        self.assertEqual(result["status"], "success")
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])
        prompt = router.calls[0][0]["content"]
        self.assertIn("restoration_transformation", prompt)
        self.assertIn("motor sedang dicat", prompt)

    def test_evidence_normalization_ignores_punctuation_only(self):
        result = parse_campaign_strategy(
            json.dumps(dict(VALID, evidence=["Motor awalnya rusak"]), ensure_ascii=False),
            allowed_evidence=["Motor, awalnya rusak!"],
        )
        self.assertEqual(result["evidence"], ["Motor awalnya rusak"])

    def test_evidence_can_span_adjacent_transcript_segments(self):
        router = Router()
        class JoinedEvidenceResponse:
            ok = True
            content = json.dumps(dict(VALID, evidence=["potongan pertama dilanjutkan potongan kedua"]), ensure_ascii=False)
        router = Router(JoinedEvidenceResponse())
        result = analyze_campaign(
            [{"text": "potongan pertama"}, {"text": "dilanjutkan potongan kedua"}],
            [], [], router,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["strategy"]["evidence"], ["potongan pertama dilanjutkan potongan kedua"])

    def test_transcript_sampling_covers_full_source(self):
        router = Router()
        segments = [{"text": f"segmen-{index}"} for index in range(80)]
        grounded = dict(VALID, evidence=["segmen-0", "segmen-79"])
        class GroundedResponse:
            ok = True
            content = json.dumps(grounded, ensure_ascii=False)
        router = Router(GroundedResponse())
        result = analyze_campaign(segments, [], [], router)
        self.assertEqual(result["status"], "success")
        prompt = router.calls[0][0]["content"]
        self.assertIn("segmen-0", prompt)
        self.assertIn("segmen-79", prompt)

    def test_evidence_mismatch_uses_grounded_product_review_fallback(self):
        class Ungrounded:
            ok = True
            content = json.dumps(dict(VALID, evidence=["Kamera ini paling murah"]), ensure_ascii=False)
        segments = [
            {"text": "10 orang menentukan kamera Kodak mana yang hasil fotonya paling vintage"},
            {"text": "Kamera Kodak pertama adalah Kodak Fix Pro FZ55"},
            {"text": "Ini udah 16MP, optical zoom 5x"},
            {"text": "Sekarang kamera kedua ya"},
            {"text": "Tapi kalau foto alam sih dia juara"},
        ]
        result = analyze_campaign(segments, [], [], Router(Ungrounded()))
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["strategy"]["campaign_type"], "product_review")
        self.assertEqual(result["provider"], "deterministic_grounded_fallback")
        self.assertTrue(result["strategy"]["evidence"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_provider_failure_uses_transcript_grounded_degraded_strategy(self):
        class Failed:
            ok = False
            content = ""
        segments = [
            {"text": "Proses restorasi motor ini dimulai dari kondisi awal."},
            {"text": "Bagian bodi sedang dicat dan diperbaiki."},
            {"text": "Setelah proses pengecatan, tampilannya berubah."},
        ]
        result = analyze_campaign(segments, [], [], Router(Failed()))
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["strategy"]["campaign_type"], "restoration_transformation")
        self.assertEqual(result["provider"], "deterministic_grounded_fallback")
        self.assertTrue(result["strategy"]["evidence"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_empty_evidence_does_not_call_provider(self):
        router = Router()
        result = analyze_campaign([], [], [], router)
        self.assertEqual(result["reason"], "no_evidence")
        self.assertEqual(router.calls, [])


if __name__ == "__main__":
    unittest.main()
