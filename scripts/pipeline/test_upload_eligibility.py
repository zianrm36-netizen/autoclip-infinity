"""Fail-closed tests for full-pipeline Google Drive publication eligibility."""
import unittest

from scripts.pipeline.upload_eligibility import UploadEligibilityError, validate_upload_report


def valid_report():
    return {
        "status": "completed",
        "ai_verified": True,
        "counts": {"clips_rendered": 2, "clips_failed": 0},
        "clips": [
            {"ok": True, "filename": "clip-01.mp4"},
            {"ok": True, "filename": "clip-02.mp4"},
        ],
        "quality_control": {
            "status": "passed",
            "clips": [
                {"status": "passed", "filename": "clip-01.mp4"},
                {"status": "passed", "filename": "clip-02.mp4"},
            ],
        },
    }


class UploadEligibilityTests(unittest.TestCase):
    def test_all_verified_clips_must_be_complete_before_upload(self):
        result = validate_upload_report(valid_report())
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["clips_rendered"], 2)
        self.assertTrue(result["eligible"])

    def test_blocks_missing_quality_control(self):
        report = valid_report()
        report.pop("quality_control")
        with self.assertRaisesRegex(UploadEligibilityError, "quality control"):
            validate_upload_report(report)

    def test_blocks_quality_review_or_rejection(self):
        for status in ("review", "rejected"):
            with self.subTest(status=status):
                report = valid_report()
                report["quality_control"]["status"] = status
                with self.assertRaisesRegex(UploadEligibilityError, "quality control"):
                    validate_upload_report(report)

    def test_blocks_any_clip_without_quality_pass(self):
        report = valid_report()
        report["quality_control"]["clips"][1]["status"] = "review"
        with self.assertRaisesRegex(UploadEligibilityError, "every rendered clip"):
            validate_upload_report(report)

    def test_blocks_quality_result_for_different_filename(self):
        report = valid_report()
        report["quality_control"]["clips"][0]["filename"] = "other.mp4"
        with self.assertRaisesRegex(UploadEligibilityError, "identity"):
            validate_upload_report(report)

    def test_blocks_partial_pipeline(self):
        report = valid_report()
        report["status"] = "completed_partial"
        with self.assertRaisesRegex(UploadEligibilityError, "only status"):
            validate_upload_report(report)

    def test_blocks_no_candidates(self):
        report = valid_report()
        report["status"] = "completed_no_candidates"
        report["counts"] = {}
        report["clips"] = []
        with self.assertRaises(UploadEligibilityError):
            validate_upload_report(report)

    def test_blocks_no_ai_verified_candidates(self):
        report = valid_report()
        report["status"] = "completed_no_verified_candidates"
        report["ai_verified"] = False
        report["counts"] = {}
        report["clips"] = []
        with self.assertRaises(UploadEligibilityError):
            validate_upload_report(report)

    def test_blocks_unverified_ai_result_even_if_clips_are_present(self):
        report = valid_report()
        report["ai_verified"] = False
        with self.assertRaisesRegex(UploadEligibilityError, "AI verification"):
            validate_upload_report(report)

    def test_blocks_zero_clips(self):
        report = valid_report()
        report["counts"]["clips_rendered"] = 0
        report["clips"] = []
        with self.assertRaisesRegex(UploadEligibilityError, "at least one"):
            validate_upload_report(report)

    def test_blocks_failed_clip_count(self):
        report = valid_report()
        report["counts"]["clips_failed"] = 1
        with self.assertRaisesRegex(UploadEligibilityError, "failed clips"):
            validate_upload_report(report)

    def test_blocks_mismatched_clip_inventory(self):
        report = valid_report()
        report["clips"].pop()
        with self.assertRaisesRegex(UploadEligibilityError, "inventory"):
            validate_upload_report(report)

    def test_blocks_clip_without_explicit_success(self):
        report = valid_report()
        report["clips"][1]["ok"] = False
        with self.assertRaisesRegex(UploadEligibilityError, "every rendered clip"):
            validate_upload_report(report)

    def test_rejects_boolean_clip_count(self):
        report = valid_report()
        report["counts"]["clips_rendered"] = True
        with self.assertRaisesRegex(UploadEligibilityError, "at least one"):
            validate_upload_report(report)

    def test_blocks_missing_clip_inventory(self):
        report = valid_report()
        del report["clips"]
        with self.assertRaisesRegex(UploadEligibilityError, "inventory"):
            validate_upload_report(report)

    def test_rejects_malformed_report_shape(self):
        with self.assertRaisesRegex(UploadEligibilityError, "JSON object"):
            validate_upload_report([])


if __name__ == "__main__":
    unittest.main()
