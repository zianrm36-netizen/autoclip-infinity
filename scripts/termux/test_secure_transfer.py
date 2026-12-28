import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.termux import secure_transfer


class SecureTransferTests(unittest.TestCase):
    def test_ensure_keypair_exports_only_the_public_key(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "gpg"
            outputs = [
                subprocess.CompletedProcess([], 0, "sec:u:3072:1:ABC:\n", ""),
                subprocess.CompletedProcess([], 0, "-----BEGIN PGP PUBLIC KEY BLOCK-----\npublic\n", ""),
            ]
            with patch.object(secure_transfer.shutil, "which", return_value="/usr/bin/gpg"), patch.object(
                secure_transfer.subprocess, "run", side_effect=outputs
            ) as run:
                public = secure_transfer.ensure_transfer_keypair(home)
            self.assertIn("BEGIN PGP PUBLIC KEY BLOCK", public)
            self.assertTrue(home.is_dir())
            self.assertEqual(run.call_count, 2)
            self.assertNotIn("secret", public.lower())

    def test_ensure_keypair_generates_missing_device_key(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "gpg"
            outputs = [
                subprocess.CompletedProcess([], 2, "", ""),
                subprocess.CompletedProcess([], 0, "", ""),
                subprocess.CompletedProcess([], 0, "-----BEGIN PGP PUBLIC KEY BLOCK-----\npublic\n", ""),
            ]
            with patch.object(secure_transfer.shutil, "which", return_value="/usr/bin/gpg"), patch.object(
                secure_transfer.subprocess, "run", side_effect=outputs
            ) as run:
                secure_transfer.ensure_transfer_keypair(home)
            self.assertEqual(run.call_count, 3)
            self.assertIn("--quick-generate-key", run.call_args_list[1].args[0])

    def test_missing_gpg_fails_closed(self):
        with patch.object(secure_transfer.shutil, "which", return_value=None):
            with self.assertRaises(secure_transfer.SecureTransferError):
                secure_transfer.ensure_transfer_keypair(Path("/tmp/unused-autoclip-gpg"))

    def test_decrypt_uses_device_local_keyring_and_restricts_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            encrypted = root / "inventory.gpg"
            encrypted.write_bytes(b"ciphertext")
            output = root / "inventory.json"
            home = root / "gpg"
            home.mkdir()
            def fake_run(args, **kwargs):
                output.write_text('{"schema_version":1}', encoding="utf-8")
                return subprocess.CompletedProcess(args, 0, "", "")
            with patch.object(secure_transfer.shutil, "which", return_value="/usr/bin/gpg"), patch.object(
                secure_transfer.subprocess, "run", side_effect=fake_run
            ) as run:
                secure_transfer.decrypt_transfer_artifact(encrypted, output, home)
            self.assertEqual(output.read_text(encoding="utf-8"), '{"schema_version":1}')
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.assertIn(str(home), run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
