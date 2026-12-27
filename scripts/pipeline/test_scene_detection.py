import unittest
from types import SimpleNamespace

from scripts.pipeline.scene_detection import detect_shot_boundaries


class Timecode:
    def __init__(self, seconds):
        self.seconds = seconds

    def get_seconds(self):
        return self.seconds


class SceneDetectionTests(unittest.TestCase):
    def test_returns_ordered_bounded_scene_intervals(self):
        scenes = [
            (Timecode(0), Timecode(4.5)),
            (Timecode(4.5), Timecode(9.0)),
            (Timecode(9.0), Timecode(9.1)),
        ]
        result = detect_shot_boundaries(
            "source.mp4",
            detector=object(),
            detect_fn=lambda path, detector: scenes,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["provider"], "pyscenedetect")
        self.assertEqual(result["scene_count"], 2)
        self.assertEqual(result["scenes"][0]["start_seconds"], 0.0)
        self.assertEqual(result["scenes"][1]["end_seconds"], 9.0)

    def test_detector_failure_is_non_fatal_and_explicit(self):
        def fail(path, detector):
            raise RuntimeError("decoder unavailable")

        result = detect_shot_boundaries("source.mp4", detector=object(), detect_fn=fail)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["scene_count"], 0)
        self.assertIn("RuntimeError", result["reason"])

    def test_invalid_timecodes_fail_closed_to_unavailable(self):
        scenes = [(Timecode(5), Timecode(2))]
        result = detect_shot_boundaries(
            "source.mp4",
            detector=object(),
            detect_fn=lambda path, detector: scenes,
        )
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["scenes"], [])


if __name__ == "__main__":
    unittest.main()
