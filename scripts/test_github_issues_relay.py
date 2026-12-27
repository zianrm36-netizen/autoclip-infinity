import json
import unittest
from pathlib import Path

from scripts.github_issues_relay import (
    ISSUE_TITLE,
    OWNER,
    PREFLIGHT_SENTINEL,
    REPOSITORY,
    RelayValidationError,
    validate_event,
)


def event_for(command=None):
    if command is None:
        command = {
            "command": "preflight",
            "job_id": "RELAY-SMOKE-001",
            "video_file": PREFLIGHT_SENTINEL,
            "language": "id",
            "confirm_processing": False,
            "confirm_drive_upload": False,
        }
    return {
        "action": "opened",
        "repository": {"full_name": REPOSITORY},
        "sender": {"login": OWNER},
        "issue": {
            "title": ISSUE_TITLE,
            "body": json.dumps(command),
            "user": {"login": OWNER},
        },
    }


class RelayValidationTests(unittest.TestCase):
    def test_accepts_safe_preflight_without_processing_or_upload(self):
        result = validate_event(event_for())
        self.assertEqual(result["job_id"], "RELAY-SMOKE-001")
        self.assertEqual(result["video_file"], PREFLIGHT_SENTINEL)
        self.assertEqual(result["confirm_processing"], "false")
        self.assertEqual(result["confirm_drive_upload"], "false")

    def test_accepts_explicit_process_and_keeps_upload_consent_separate(self):
        command = {
            "command": "process",
            "job_id": "ADV150-001",
            "video_file": "source.mp4",
            "language": "id",
            "confirm_processing": True,
            "confirm_drive_upload": False,
        }
        result = validate_event(event_for(command))
        self.assertEqual(result["confirm_processing"], "true")
        self.assertEqual(result["confirm_drive_upload"], "false")

    def test_rejects_non_owner_sender(self):
        payload = event_for()
        payload["sender"]["login"] = "someone-else"
        with self.assertRaises(RelayValidationError):
            validate_event(payload)

    def test_rejects_non_owner_issue_author(self):
        payload = event_for()
        payload["issue"]["user"]["login"] = "someone-else"
        with self.assertRaises(RelayValidationError):
            validate_event(payload)

    def test_rejects_wrong_repository(self):
        payload = event_for()
        payload["repository"]["full_name"] = "someone/other-repo"
        with self.assertRaises(RelayValidationError):
            validate_event(payload)

    def test_rejects_pull_request_payload(self):
        payload = event_for()
        payload["issue"]["pull_request"] = {"url": "https://api.github.com/example"}
        with self.assertRaises(RelayValidationError):
            validate_event(payload)

    def test_rejects_extra_keys_and_shell_injection_fields(self):
        command = event_for()
        body = json.loads(command["issue"]["body"])
        body["run"] = "echo unsafe"
        command["issue"]["body"] = json.dumps(body)
        with self.assertRaises(RelayValidationError):
            validate_event(command)

    def test_rejects_control_character_output_injection(self):
        command = {
            "command": "process",
            "job_id": "JOB-1",
            "video_file": "source.mp4\nconfirm_processing=true",
            "language": "id",
            "confirm_processing": True,
            "confirm_drive_upload": False,
        }
        with self.assertRaises(RelayValidationError):
            validate_event(event_for(command))

    def test_rejects_unsupported_language(self):
        command = event_for()
        body = json.loads(command["issue"]["body"])
        body["language"] = "auto"
        command["issue"]["body"] = json.dumps(body)
        with self.assertRaises(RelayValidationError):
            validate_event(command)

    def test_rejects_path_traversal_filename(self):
        command = {
            "command": "process",
            "job_id": "JOB-1",
            "video_file": "../secret.mp4",
            "language": "id",
            "confirm_processing": True,
            "confirm_drive_upload": False,
        }
        with self.assertRaises(RelayValidationError):
            validate_event(event_for(command))

    def test_rejects_preflight_with_processing_consent(self):
        command = event_for()
        body = json.loads(command["issue"]["body"])
        body["confirm_processing"] = True
        command["issue"]["body"] = json.dumps(body)
        with self.assertRaises(RelayValidationError):
            validate_event(command)

    def test_rejects_process_without_processing_consent(self):
        command = {
            "command": "process",
            "job_id": "JOB-1",
            "video_file": "source.mp4",
            "language": "id",
            "confirm_processing": False,
            "confirm_drive_upload": False,
        }
        with self.assertRaises(RelayValidationError):
            validate_event(event_for(command))

    def test_rejects_string_true_instead_of_json_boolean(self):
        command = event_for()
        body = json.loads(command["issue"]["body"])
        body["confirm_processing"] = "true"
        command["issue"]["body"] = json.dumps(body)
        with self.assertRaises(RelayValidationError):
            validate_event(command)

    def test_rejects_non_opened_issue_event(self):
        payload = event_for()
        payload["action"] = "edited"
        with self.assertRaises(RelayValidationError):
            validate_event(payload)


class RelayWorkflowContractTests(unittest.TestCase):
    def test_duplicate_issue_delivery_is_consumed_before_dispatch(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github" / "workflows" / "github-issues-relay.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("issues: write", workflow)
        self.assertIn("Consume one-shot relay issue and ignore duplicate delivery", workflow)
        self.assertIn("RELAY_DUPLICATE_IGNORED", workflow)
        self.assertIn("state=closed", workflow)
        self.assertIn("if: steps.consume.outputs.proceed == 'true' && steps.active.outputs.proceed == 'true'", workflow)
        self.assertIn("group: autoclip-issues-relay-global", workflow)
        self.assertIn("Skip when another staging pipeline run is queued or active", workflow)
        self.assertIn("RELAY_SKIPPED_ACTIVE_PIPELINE", workflow)
        self.assertIn('status == "pending"', workflow)
        self.assertLess(
            workflow.index("Consume one-shot relay issue"),
            workflow.index("Dispatch the staging full pipeline"),
        )


if __name__ == "__main__":
    unittest.main()
