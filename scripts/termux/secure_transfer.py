"""Local GPG key management for encrypted public-repository workflow artifacts.

Only the public key is sent to GitHub Actions. The private key stays on the
Termux device; downloaded artifacts are decrypted locally.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

KEY_HOME = Path.home() / ".config" / "autoclip-infinity" / "gpg"
KEY_UID = "autoclip-transfer@localhost"


class SecureTransferError(RuntimeError):
    """Raised when a local encrypted transfer cannot be prepared or opened."""


def ensure_transfer_keypair(home: Path = KEY_HOME, gpg_binary: str | None = None) -> str:
    binary = gpg_binary or shutil.which("gpg")
    if not binary:
        raise SecureTransferError("GnuPG belum terpasang di Termux.")
    home.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(home, 0o700)
        listing = subprocess.run(
            [binary, "--homedir", str(home), "--batch", "--with-colons", "--list-secret-keys", KEY_UID],
            check=False, capture_output=True, text=True, timeout=30,
        )
        if listing.returncode != 0 or not any(line.startswith("sec:") for line in listing.stdout.splitlines()):
            subprocess.run(
                [binary, "--homedir", str(home), "--batch", "--pinentry-mode", "loopback",
                 "--passphrase", "", "--quick-generate-key", KEY_UID, "rsa3072", "encr", "0"],
                check=True, capture_output=True, text=True, timeout=180,
            )
        exported = subprocess.run(
            [binary, "--homedir", str(home), "--batch", "--armor", "--export", KEY_UID],
            check=True, capture_output=True, text=True, timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise SecureTransferError(f"Gagal menyiapkan kunci transfer lokal ({type(exc).__name__}).") from exc
    if "BEGIN PGP PUBLIC KEY BLOCK" not in exported:
        raise SecureTransferError("Kunci publik transfer tidak dapat diekspor.")
    return exported


def decrypt_transfer_artifact(
    encrypted_path: Path,
    output_path: Path,
    home: Path = KEY_HOME,
    gpg_binary: str | None = None,
) -> None:
    binary = gpg_binary or shutil.which("gpg")
    if not binary:
        raise SecureTransferError("GnuPG belum terpasang di Termux.")
    if encrypted_path.is_symlink() or not encrypted_path.is_file() or encrypted_path.stat().st_size > 64 * 1024 * 1024:
        raise SecureTransferError("Artifact terenkripsi tidak valid atau melewati batas ukuran.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [binary, "--homedir", str(home), "--batch", "--yes", "--output", str(output_path),
             "--decrypt", str(encrypted_path)],
            check=False, capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SecureTransferError(f"Gagal membuka artifact terenkripsi ({type(exc).__name__}).") from exc
    if result.returncode != 0 or not output_path.is_file():
        output_path.unlink(missing_ok=True)
        raise SecureTransferError("Artifact tidak dapat didekripsi dengan kunci perangkat ini.")
    try:
        os.chmod(output_path, 0o600)
    except OSError:
        pass
