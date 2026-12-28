import io
import subprocess
import tarfile
import shutil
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


    @unittest.skipUnless(shutil.which("gpg"), "GnuPG is not installed")
    def test_real_gpg_public_key_encrypts_and_device_key_decrypts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            device_home = root / "device-gpg"
            runner_home = root / "runner-gpg"
            public_key = secure_transfer.ensure_transfer_keypair(device_home)
            runner_home.mkdir(mode=0o700)
            imported = subprocess.run(
                ["gpg", "--homedir", str(runner_home), "--batch", "--import"],
                input=public_key, check=True, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(imported.returncode, 0)
            fingerprint = subprocess.run(
                ["gpg", "--homedir", str(runner_home), "--batch", "--with-colons", "--list-keys"],
                check=True, capture_output=True, text=True, timeout=30,
            ).stdout
            fingerprint = next(
                line.split(":")[9] for line in fingerprint.splitlines()
                if line.startswith("fpr:")
            )
            source = root / "private-inventory.json"
            source.write_text('{"name":"private-source.mp4"}', encoding="utf-8")
            encrypted = root / "private-inventory.json.gpg"
            subprocess.run(
                ["gpg", "--homedir", str(runner_home), "--batch", "--yes",
                 "--trust-model", "always", "--output", str(encrypted),
                 "--encrypt", "--recipient", fingerprint, str(source)],
                check=True, capture_output=True, text=True, timeout=30,
            )
            decrypted = root / "decrypted.json"
            secure_transfer.decrypt_transfer_artifact(encrypted, decrypted, device_home)
            self.assertEqual(decrypted.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))

    def test_pipeline_archive_extracts_regular_files_safely(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "result.tar.gz"
            with tarfile.open(archive_path, "w:gz") as archive:
                payload = b"rendered-mp4"
                info = tarfile.TarInfo("PIPELINE/clips/clip_01.mp4")
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
            destination = root / "output"
            extracted = secure_transfer.extract_pipeline_archive(archive_path, destination)
            result = destination / "PIPELINE" / "clips" / "clip_01.mp4"
            self.assertEqual(result.read_bytes(), b"rendered-mp4")
            self.assertIn(result, extracted)
            self.assertEqual(result.stat().st_mode & 0o777, 0o600)

    def test_pipeline_archive_rejects_path_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "bad.tar.gz"
            with tarfile.open(archive_path, "w:gz") as archive:
                payload = b"escape"
                info = tarfile.TarInfo("../escape.txt")
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
            with self.assertRaises(secure_transfer.SecureTransferError):
                secure_transfer.extract_pipeline_archive(archive_path, root / "out")
            archive_path.unlink()
            with tarfile.open(archive_path, "w:gz") as archive:
                link = tarfile.TarInfo("PIPELINE/link")
                link.type = tarfile.SYMTYPE
                link.linkname = "../../escape"
                archive.addfile(link)
            with self.assertRaises(secure_transfer.SecureTransferError):
                secure_transfer.extract_pipeline_archive(archive_path, root / "out2")


if __name__ == "__main__":
    unittest.main()
