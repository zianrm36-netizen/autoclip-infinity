"""Local GPG key management for encrypted public-repository workflow artifacts.

Only the public key is sent to GitHub Actions. The private key stays on the
Termux device; downloaded artifacts are decrypted locally.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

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
    max_bytes: int = 64 * 1024 * 1024,
) -> None:
    binary = gpg_binary or shutil.which("gpg")
    if not binary:
        raise SecureTransferError("GnuPG belum terpasang di Termux.")
    if (
        isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0
        or encrypted_path.is_symlink() or not encrypted_path.is_file()
        or encrypted_path.stat().st_size > max_bytes
        or output_path.is_symlink()
    ):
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


def extract_pipeline_archive(
    archive_path: Path,
    destination: Path,
    max_uncompressed_bytes: int = 2 * 1024 * 1024 * 1024,
    max_members: int = 10000,
) -> list[Path]:
    """Extract only regular files/directories from the pipeline tarball without path traversal."""
    if archive_path.is_symlink() or not archive_path.is_file():
        raise SecureTransferError("Arsip hasil render tidak valid.")
    if destination.is_symlink():
        raise SecureTransferError("Folder tujuan hasil render tidak boleh berupa symbolic link.")
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    extracted: list[Path] = []
    try:
        with tarfile.open(archive_path, mode="r:gz") as archive:
            members = archive.getmembers()
            if len(members) > max_members:
                raise SecureTransferError("Arsip hasil render memiliki terlalu banyak file.")
            total_size = sum(member.size for member in members if member.isfile())
            if total_size > max_uncompressed_bytes:
                raise SecureTransferError("Arsip hasil render melewati batas ukuran ekstraksi.")
            for member in members:
                relative = PurePosixPath(member.name)
                if (
                    relative.is_absolute()
                    or not relative.parts
                    or any(part in {"", ".", ".."} or "\\\\" in part for part in relative.parts)
                    or not (member.isdir() or member.isfile())
                ):
                    raise SecureTransferError("Arsip berisi path atau tipe file yang tidak diizinkan.")
                target = root.joinpath(*relative.parts)
                resolved = target.resolve()
                if resolved != root and root not in resolved.parents:
                    raise SecureTransferError("Arsip mencoba menulis di luar folder hasil render.")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    os.chmod(target, 0o700)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() or target.is_symlink():
                    raise SecureTransferError("Arsip mencoba menimpa file hasil render yang sudah ada.")
                source = archive.extractfile(member)
                if source is None:
                    raise SecureTransferError("Isi file dalam arsip tidak dapat dibaca.")
                with source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                os.chmod(target, 0o600)
                extracted.append(target)
    except (OSError, tarfile.TarError) as exc:
        raise SecureTransferError(f"Arsip hasil render gagal diekstrak ({type(exc).__name__}).") from exc
    return extracted
