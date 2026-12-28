#!/usr/bin/env python3
"""AUTOCLIP INFINITY's dedicated Termux:GUI project interface.

Drive inventory is read-only and retrieved through a manually dispatched
GitHub Actions workflow. Processing and Drive writes remain separate actions.
"""
from __future__ import annotations

import base64
import json
import os
import platform
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

try:
    from secure_transfer import SecureTransferError, decrypt_transfer_artifact, ensure_transfer_keypair, extract_pipeline_archive
except ImportError:
    from scripts.termux.secure_transfer import SecureTransferError, decrypt_transfer_artifact, ensure_transfer_keypair, extract_pipeline_archive

REPO = "zianrm36-netizen/autoclip-infinity"
DRIVE_REF = "cloud-agent-integration-staging"
SUPPORTED_VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".3gp", ".ts", ".mts", ".m2ts"})
SUPPORTED_BRIEF_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".png", ".jpg", ".jpeg", ".webp"})
ACTIONS_URL = f"https://github.com/{REPO}/actions"
CHAT_HISTORY_PATH = Path.home() / ".local" / "share" / "autoclip-infinity" / "ai-producer-chat.json"
BLUEPRINT_PATH = Path.home() / ".local" / "share" / "autoclip-infinity" / "last-editing-blueprint.json"
RENDER_STATE_PATH = Path.home() / ".local" / "share" / "autoclip-infinity" / "last-render-request.json"
OUTPUTS_DIR = Path.home() / ".local" / "share" / "autoclip-infinity" / "outputs"


def save_producer_blueprint(blueprint: object, path: Path = BLUEPRINT_PATH) -> bool:
    """Persist only a bounded server-validated AI Producer blueprint for explicit later use."""
    if not isinstance(blueprint, dict) or blueprint.get("schema_version") != 1:
        return False
    clips = blueprint.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= 5:
        return False
    try:
        encoded = json.dumps(blueprint, ensure_ascii=False, separators=(",", ":"))
        if len(encoded) > 16000:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            return False
        temporary = path.with_suffix(path.suffix + ".tmp")
        if temporary.is_symlink():
            return False
        temporary.write_text(encoded + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(path)
        return True
    except OSError:
        return False


def load_producer_blueprint(path: Path = BLUEPRINT_PATH) -> dict | None:
    """Load a bounded blueprint without following a symlink or trusting arbitrary local JSON."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 16000:
            return None
        if time.time() - path.stat().st_mtime > 7 * 24 * 60 * 60:
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (
        not isinstance(payload, dict) or payload.get("schema_version") != 1
        or not isinstance(payload.get("clips"), list)
        or not 1 <= len(payload["clips"]) <= 5
    ):
        return None
    return payload


def installation_info() -> str:
    """Show the exact installed source revision and active Python runtime."""
    version_file = Path(__file__).with_name("version.json")
    source_commit = "tidak tercatat"
    try:
        metadata = json.loads(version_file.read_text(encoding="utf-8"))
        if isinstance(metadata, dict):
            source_commit = str(metadata.get("source_commit") or source_commit)
    except (OSError, json.JSONDecodeError):
        pass
    short_commit = source_commit[:12] if source_commit != "tidak tercatat" else source_commit
    return f"Aplikasi: {short_commit}  |  Python: {platform.python_version()}"


def _gh(args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gh", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def read_only_status() -> str:
    try:
        result = _gh([
            "run", "list", "--repo", REPO, "--limit", "5",
            "--json", "workflowName,status,conclusion,headBranch,createdAt",
        ], timeout=20)
        return result.stdout.strip() or "Belum ada workflow run yang ditampilkan."
    except FileNotFoundError:
        return "GitHub CLI (gh) tidak ditemukan di Termux."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Tidak ada detail.").strip()
        return f"Gagal membaca status GitHub Actions: {detail[:500]}"
    except subprocess.TimeoutExpired:
        return "Permintaan status GitHub Actions timeout. Coba lagi nanti."


def open_url(url: str, fallback: str) -> str:
    try:
        subprocess.Popen(["termux-open-url", url], start_new_session=True)
        return fallback
    except (FileNotFoundError, OSError):
        return url


def open_repo() -> str:
    return open_url(f"https://github.com/{REPO}", "Repository AUTOCLIP INFINITY dibuka.")


def open_actions() -> str:
    return open_url(ACTIONS_URL, "GitHub Actions dibuka.")


def _format_size(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return "ukuran tidak diketahui"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{value} B"
        size /= 1024
    return f"{value} B"


def format_drive_inventory(data: object) -> str:
    """Validate and render the read-only JSON inventory for the small GUI."""
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return "Format inventaris Drive tidak dikenali. Coba refresh lagi."
    folders = data.get("folders")
    if not isinstance(folders, dict):
        return "Data folder Drive tidak lengkap. Coba refresh lagi."

    lines = [
        "GOOGLE DRIVE: TERHUBUNG",
        f"Diperiksa: {data.get('checked_at', 'waktu tidak tersedia')}",
        f"Root: {data.get('drive_root', 'AUTOCLIP_INFINITY')}",
    ]
    for folder in ("INPUT",):
        record = folders.get(folder)
        if not isinstance(record, dict) or not isinstance(record.get("files"), list):
            lines.extend(["", f"{folder}: data tidak tersedia"])
            continue
        files = record["files"]
        lines.extend(["", f"{folder} — {len(files)} file"])
        for item in files[:35]:
            if not isinstance(item, dict):
                continue
            name = item.get("path") or item.get("name") or "(nama tidak tersedia)"
            lines.append(f"• {name}  ({_format_size(item.get('size_bytes'))})")
        if len(files) > 35:
            lines.append(f"... dan {len(files) - 35} file lainnya.")
        if not files:
            lines.append("Folder kosong.")
    lines.extend(["", "Mode read-only: tidak ada file yang diunduh atau diubah."])
    return "\n".join(lines)


DRIVE_INVENTORY: dict | None = None


def format_drive_folder(data: object, folder: str) -> str:
    """Render one cached Drive folder without starting another workflow."""
    if folder not in {"INPUT", "OUTPUT"}:
        return "Folder Drive tidak dikenal."
    if folder == "OUTPUT":
        return "Inventaris Drive OUTPUT tidak diakses; ruang lingkup read-only hanya INPUT."
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return "Belum ada inventaris Drive. Tekan DRIVE ↻ untuk memuat daftar terbaru."
    folders = data.get("folders")
    record = folders.get(folder) if isinstance(folders, dict) else None
    if not isinstance(record, dict) or not isinstance(record.get("files"), list):
        return f"Data folder {folder} tidak tersedia. Tekan DRIVE ↻ untuk memeriksa ulang."
    files = record["files"]
    lines = [f"GOOGLE DRIVE — {folder}", f"Diperiksa: {data.get('checked_at', 'waktu tidak tersedia')}", f"{len(files)} file"]
    for item in files[:50]:
        if isinstance(item, dict):
            name = item.get("path") or item.get("name") or "(nama tidak tersedia)"
            lines.append(f"• {name}  ({_format_size(item.get('size_bytes'))})")
    if len(files) > 50:
        lines.append(f"... dan {len(files) - 50} file lainnya.")
    if not files:
        lines.append("Folder kosong.")
    lines.extend(["", "Mode read-only — tidak ada file yang diubah."])
    return "\n".join(lines)


def show_input_files() -> str:
    return format_drive_folder(DRIVE_INVENTORY, "INPUT")


def show_output_files() -> str:
    return "Inventaris Drive OUTPUT dinonaktifkan; ruang lingkup read-only hanya INPUT."


DRIVE_REQUESTED_AT: datetime | None = None


def publish_transfer_public_key(public_key: str) -> None:
    """Publish only the device public GPG key so the relay can encrypt results."""
    encoded = base64.b64encode(public_key.encode("utf-8")).decode("ascii")
    _gh(["variable", "set", "AUTOCLIP_CLIENT_PUBLIC_KEY_B64", "--repo", REPO, "--body", encoded], timeout=30)


def start_drive_inventory() -> str:
    """Dispatch a fresh INPUT-only read-only inventory without blocking the GUI."""
    global DRIVE_REQUESTED_AT
    try:
        public_key = ensure_transfer_keypair()
        publish_transfer_public_key(public_key)
        _gh([
            "workflow", "run", "drive-source-preflight.yml", "--repo", REPO, "--ref", DRIVE_REF,
            "-f", f"client_public_key_b64={base64.b64encode(public_key.encode('utf-8')).decode('ascii')}",
        ], timeout=25)
        DRIVE_REQUESTED_AT = datetime.now(timezone.utc).replace(microsecond=0)
        return "Permintaan inventaris INPUT dikirim. Kunci publik perangkat tersinkron untuk pengiriman hasil terenkripsi."
    except SecureTransferError as exc:
        return str(exc)
    except FileNotFoundError:
        return "GitHub CLI (gh) tidak ditemukan di Termux."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Tidak ada detail.").strip()
        return f"Gagal meminta inventaris Drive: {detail[:600]}"
    except subprocess.TimeoutExpired:
        return "Permintaan GitHub Actions timeout. Coba lagi nanti."


def check_drive_inventory() -> str:
    """Check one workflow status and fetch its artifact when complete."""
    global DRIVE_REQUESTED_AT, DRIVE_INVENTORY
    if DRIVE_REQUESTED_AT is None:
        return start_drive_inventory()
    try:
        result = _gh([
            "run", "list", "--repo", REPO,
            "--workflow", "drive-source-preflight.yml",
            "--branch", DRIVE_REF, "--limit", "5",
            "--json", "databaseId,status,conclusion,createdAt,headBranch,url,displayTitle",
        ], timeout=20)
        runs = json.loads(result.stdout or "[]")
        run = None
        for candidate in runs:
            if not isinstance(candidate, dict) or candidate.get("headBranch") != DRIVE_REF:
                continue
            created = candidate.get("createdAt")
            if not isinstance(created, str):
                continue
            try:
                created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
            except ValueError:
                continue
            if created_at >= DRIVE_REQUESTED_AT:
                run = candidate
                break
        if not run:
            return "Workflow sedang didaftarkan GitHub. Tekan DRIVE ↻ lagi sebentar."
        run_id = run.get("databaseId")
        if run.get("status") != "completed":
            return f"Inventaris Drive masih berjalan (run {run_id}). Tekan DRIVE ↻ lagi untuk memeriksa hasil."
        if run.get("conclusion") != "success":
            url = run.get("url") or ACTIONS_URL
            DRIVE_REQUESTED_AT = None
            return f"Inventaris Drive gagal (run {run_id}). Periksa token Google atau akses folder. Detail: {url}"
        with tempfile.TemporaryDirectory(prefix="autoclip-drive-") as temp_dir:
            _gh(["run", "download", str(run_id), "--repo", REPO, "--name", "drive-inventory-encrypted", "--dir", temp_dir], timeout=60)
            encrypted_path = Path(temp_dir) / "drive-inventory.json.gpg"
            inventory_path = Path(temp_dir) / "drive-inventory.json"
            if not encrypted_path.is_file():
                DRIVE_REQUESTED_AT = None
                return "Workflow berhasil, tetapi artifact terenkripsi tidak ditemukan."
            try:
                decrypt_transfer_artifact(encrypted_path, inventory_path)
                data = json.loads(inventory_path.read_text(encoding="utf-8"))
            except (SecureTransferError, OSError, json.JSONDecodeError):
                DRIVE_REQUESTED_AT = None
                return "Artifact inventaris tidak dapat dibuka dengan kunci perangkat ini."
            DRIVE_INVENTORY = data
            DRIVE_REQUESTED_AT = None
            return format_drive_inventory(data)
    except FileNotFoundError:
        return "GitHub CLI (gh) tidak ditemukan di Termux."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Tidak ada detail.").strip()
        return f"Gagal mengambil inventaris Drive: {detail[:700]}"
    except subprocess.TimeoutExpired:
        return "Pemeriksaan GitHub Actions timeout. Coba lagi nanti."
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return f"Respons GitHub tidak valid ({type(exc).__name__}). Coba refresh lagi."


def refresh_drive_inventory() -> str:
    """Dispatch once, then poll until the inventory artifact is ready."""
    message = start_drive_inventory()
    if not message.startswith("Permintaan inventaris Drive dikirim."):
        return message
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        time.sleep(5)
        result = check_drive_inventory()
        if "masih berjalan" not in result and "sedang didaftarkan" not in result:
            return result
    return "Inventaris Drive masih berjalan setelah 10 menit. Periksa GitHub Actions untuk status terakhir."


def format_system_status(github_authenticated: bool, runs: object, drive_inventory: object = None) -> str:
    """Summarize GitHub Actions and cached Drive evidence without changing remote state."""
    lines = ["STATUS SISTEM — READ ONLY", ""]
    lines.append("GitHub CLI: TERHUBUNG" if github_authenticated else "GitHub CLI: TIDAK TERHUBUNG")
    if not github_authenticated:
        lines.append("Periksa sesi GitHub melalui STATUS; login ulang hanya jika autentikasi kedaluwarsa.")
    if isinstance(runs, list) and runs:
        lines.append("")
        lines.append("GITHUB ACTIONS — 5 run terbaru")
        for run in runs[:5]:
            if not isinstance(run, dict):
                continue
            name = run.get("workflowName") or "Workflow"
            state = run.get("status") or "status tidak diketahui"
            conclusion = run.get("conclusion")
            branch_name = run.get("headBranch") or "branch tidak diketahui"
            created = run.get("createdAt") or "waktu tidak tersedia"
            result = f" / {conclusion}" if conclusion else ""
            lines.append(f"• {name}: {state}{result}")
            lines.append(f"  {branch_name} — {created}")
    elif isinstance(runs, list):
        lines.extend(["", "GitHub Actions: belum ada run yang ditemukan."])
    else:
        lines.extend(["", f"GitHub Actions: {runs}"])

    lines.extend(["", "GOOGLE DRIVE"])
    if not isinstance(drive_inventory, dict) or drive_inventory.get("schema_version") != 1:
        lines.append("Belum ada inventaris Drive yang dimuat di sesi panel ini.")
        lines.append("Tekan DRIVE ↻ untuk menjalankan pemeriksaan read-only.")
    else:
        checked_at = drive_inventory.get("checked_at", "waktu tidak tersedia")
        lines.append("Inventaris berhasil dimuat.")
        lines.append(f"Pemeriksaan terakhir: {checked_at}")
        folders = drive_inventory.get("folders", {})
        for folder in ("INPUT",):
            record = folders.get(folder) if isinstance(folders, dict) else None
            files = record.get("files") if isinstance(record, dict) else None
            if isinstance(files, list):
                lines.append(f"{folder}: {len(files)} file")
            else:
                lines.append(f"{folder}: data tidak tersedia")
        try:
            checked = datetime.fromisoformat(str(checked_at).replace("Z", "+00:00"))
            if checked.tzinfo is None:
                checked = checked.replace(tzinfo=timezone.utc)
            age_hours = (datetime.now(timezone.utc) - checked.astimezone(timezone.utc)).total_seconds() / 3600
            if age_hours > 24:
                lines.append("PERHATIAN: inventaris lebih lama dari 24 jam; refresh sebelum digunakan.")
        except (TypeError, ValueError):
            lines.append("Usia inventaris tidak dapat diverifikasi.")
    lines.extend(["", "Tidak ada render, perubahan Drive, queue claim, atau deploy yang dijalankan."])
    return "\n".join(lines)


def system_status() -> str:
    """Read GitHub auth and latest workflow summaries; never expose credentials."""
    try:
        _gh(["auth", "status"], timeout=15)
        authenticated = True
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        authenticated = False

    if not authenticated:
        return format_system_status(False, None, DRIVE_INVENTORY)
    try:
        result = _gh([
            "run", "list", "--repo", REPO, "--limit", "5",
            "--json", "workflowName,status,conclusion,headBranch,createdAt",
        ], timeout=20)
        runs = json.loads(result.stdout or "[]")
        if not isinstance(runs, list):
            runs = None
    except FileNotFoundError:
        return format_system_status(False, "GitHub CLI tidak ditemukan.", DRIVE_INVENTORY)
    except subprocess.CalledProcessError:
        runs = "Gagal membaca daftar workflow. Periksa akses GitHub Actions."
    except subprocess.TimeoutExpired:
        runs = "Permintaan GitHub Actions timeout."
    except json.JSONDecodeError:
        runs = "Respons GitHub Actions tidak valid."
    return format_system_status(True, runs, DRIVE_INVENTORY)



def available_input_files(inventory: object = None, now: datetime | None = None) -> tuple[list[str], str | None]:
    """Return exact root-level INPUT filenames only from a fresh read-only inventory."""
    data = DRIVE_INVENTORY if inventory is None else inventory
    if (
        not isinstance(data, dict) or data.get("schema_version") != 1
        or data.get("drive_root") != "AUTOCLIP_INFINITY"
        or data.get("connection_status") != "connected"
    ):
        return [], "Inventaris Drive belum tersedia atau bukan root AUTOCLIP_INFINITY. Tekan DRIVE ↻ terlebih dahulu."
    try:
        checked = datetime.fromisoformat(str(data.get("checked_at")).replace("Z", "+00:00"))
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=timezone.utc)
        age = ((now or datetime.now(timezone.utc)) - checked.astimezone(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        return [], "Waktu inventaris Drive tidak valid; refresh sebelum render."
    if age < -300 or age > 24 * 60 * 60:
        return [], "Inventaris Drive kedaluwarsa atau waktunya tidak valid. Tekan DRIVE ↻ sebelum render."
    folders = data.get("folders")
    record = folders.get("INPUT") if isinstance(folders, dict) else None
    entries = record.get("files") if isinstance(record, dict) else None
    if not isinstance(entries, list):
        return [], "Daftar file INPUT tidak lengkap. Tekan DRIVE ↻ untuk memeriksa ulang."
    names = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        path_value, name = item.get("path"), item.get("name")
        if (isinstance(path_value, str) and path_value and "/" not in path_value
                and "\\" not in path_value and isinstance(name, str)
                and name == path_value and name not in {".", ".."}
                and not any(ord(char) < 32 or ord(char) == 127 for char in name)
                and Path(name).suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS):
            names.append(name)
    return sorted(set(names), key=str.casefold), None


def available_campaign_brief_files(inventory: object = None, now: datetime | None = None) -> tuple[list[str], str | None]:
    """Return supported root-level text/PDF/image campaign briefs from the same fresh INPUT inventory."""
    data = DRIVE_INVENTORY if inventory is None else inventory
    _, error = available_input_files(data, now)
    if error:
        return [], error
    if not isinstance(data, dict):
        return [], "Inventaris Drive tidak valid untuk daftar campaign brief."
    folders = data.get("folders")
    record = folders.get("INPUT") if isinstance(folders, dict) else None
    entries = record.get("files") if isinstance(record, dict) else None
    if not isinstance(entries, list):
        return [], "Daftar file INPUT tidak lengkap untuk campaign brief."
    names = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        path_value, name = item.get("path"), item.get("name")
        if (
            isinstance(path_value, str) and path_value and "/" not in path_value
            and "\\" not in path_value and isinstance(name, str)
            and name == path_value and name not in {".", ".."}
            and not any(ord(char) < 32 or ord(char) == 127 for char in name)
            and Path(name).suffix.lower() in SUPPORTED_BRIEF_EXTENSIONS
        ):
            names.append(name)
    return sorted(set(names), key=str.casefold), None


def save_render_request_state(
    job_id: str, requested_at: datetime, downloaded: bool = False, output_path: str | None = None
) -> bool:
    """Persist the last render request so encrypted results can be retrieved after app restart."""
    try:
        RENDER_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "job_id": job_id,
            "requested_at": requested_at.astimezone(timezone.utc).isoformat(),
            "downloaded": downloaded,
        }
        if output_path:
            payload["output_path"] = output_path
        temporary = RENDER_STATE_PATH.with_suffix(".json.tmp")
        if temporary.is_symlink() or RENDER_STATE_PATH.is_symlink():
            return False
        temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(RENDER_STATE_PATH)
        return True
    except OSError:
        return False


def load_render_request_state() -> dict | None:
    try:
        if RENDER_STATE_PATH.is_symlink() or not RENDER_STATE_PATH.is_file() or RENDER_STATE_PATH.stat().st_size > 4096:
            return None
        payload = json.loads(RENDER_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (
        not isinstance(payload, dict) or payload.get("schema_version") != 1
        or not isinstance(payload.get("job_id"), str)
        or not payload["job_id"]
        or not isinstance(payload.get("requested_at"), str)
    ):
        return None
    return payload


def download_latest_pipeline_result() -> str:
    """Download and decrypt only the latest render requested by this device."""
    state = load_render_request_state()
    if state is None:
        return "Belum ada permintaan render tersimpan di perangkat ini."
    if state.get("downloaded") is True:
        return f"Hasil render sudah tersimpan di {state.get('output_path', OUTPUTS_DIR)}."
    job_id = state["job_id"]
    if len(job_id) > 100 or not all(char.isalnum() or char in "._-" for char in job_id):
        return "Identitas render lokal tidak valid; hasil tidak akan diunduh."
    try:
        requested_at = datetime.fromisoformat(state["requested_at"].replace("Z", "+00:00"))
        if requested_at.tzinfo is None:
            requested_at = requested_at.replace(tzinfo=timezone.utc)
        runs_result = _gh([
            "run", "list", "--repo", REPO, "--workflow", "cloud-full-pipeline.yml",
            "--branch", DRIVE_REF, "--limit", "20",
            "--json", "databaseId,status,conclusion,createdAt,headBranch,url",
        ], timeout=25)
        runs = json.loads(runs_result.stdout or "[]")
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError, ValueError):
        return "Belum bisa membaca status render dari GitHub Actions. Coba lagi."
    run = None
    for candidate in runs if isinstance(runs, list) else []:
        if (
            not isinstance(candidate, dict)
            or candidate.get("headBranch") != DRIVE_REF
            or candidate.get("displayTitle") != f"AUTOCLIP RENDER {job_id}"
        ):
            continue
        created = candidate.get("createdAt")
        if not isinstance(created, str):
            continue
        try:
            created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
        except ValueError:
            continue
        if created_at >= requested_at:
            run = candidate
            break
    if run is None:
        return "Workflow render sedang didaftarkan GitHub. Tekan HASIL lagi sebentar."
    if run.get("status") != "completed":
        return f"Render masih berjalan (run {run.get('databaseId')}). Tekan HASIL lagi setelah selesai."
    if run.get("conclusion") != "success":
        return f"Render belum menghasilkan status sukses. Periksa diagnostik di {run.get('url') or ACTIONS_URL}."
    try:
        with tempfile.TemporaryDirectory(prefix="autoclip-result-") as temp_dir:
            _gh([
                "run", "download", str(run["databaseId"]), "--repo", REPO,
                "--name", "autoclip-full-pipeline-result-encrypted", "--dir", temp_dir,
            ], timeout=180)
            encrypted_path = Path(temp_dir) / "autoclip-result.tar.gz.gpg"
            archive_path = Path(temp_dir) / "autoclip-result.tar.gz"
            decrypt_transfer_artifact(
                encrypted_path, archive_path, max_bytes=2 * 1024 * 1024 * 1024
            )
            shared_root = Path.home() / "storage" / "shared"
            if shared_root.is_dir() and str(shared_root.resolve()).startswith("/storage/emulated/0"):
                shared_outputs = shared_root / "Movies" / "AUTOCLIP_INFINITY"
                try:
                    shared_outputs.mkdir(parents=True, exist_ok=True)
                    destination_root = shared_outputs if os.access(shared_outputs, os.W_OK) else OUTPUTS_DIR
                except OSError:
                    destination_root = OUTPUTS_DIR
            else:
                destination_root = OUTPUTS_DIR
            destination = destination_root / job_id
            partial_destination = destination_root / f".{job_id}.partial"
            if destination.exists() or partial_destination.exists():
                return f"Folder hasil sudah ada dan tidak akan ditimpa: {destination}"
            try:
                partial_files = extract_pipeline_archive(
                    archive_path, partial_destination,
                    max_uncompressed_bytes=4 * 1024 * 1024 * 1024,
                )
                partial_destination.replace(destination)
                extracted = [
                    destination / path.relative_to(partial_destination) for path in partial_files
                ]
            except Exception:
                shutil.rmtree(partial_destination, ignore_errors=True)
                raise
    except (KeyError, OSError, SecureTransferError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return "Artifact render tidak dapat diunduh atau dibuka dengan kunci perangkat ini."
    mp4_files = [path for path in extracted if path.suffix.lower() == ".mp4"]
    if not mp4_files:
        return f"Artifact berhasil dibuka, tetapi tidak ada MP4 yang ditemukan. Diagnostik lokal: {destination}"
    state["downloaded"] = True
    state["output_path"] = str(destination)
    save_render_request_state(job_id, requested_at, downloaded=True, output_path=str(destination))
    return (
        f"Berhasil mengambil {len(mp4_files)} video MP4. Hasil tersimpan di:\n{destination}\n"
        "File hanya didekripsi pada perangkat ini; tidak dipublikasikan sebagai artifact terbuka."
    )


def dispatch_full_pipeline(
    video_file: str,
    confirm_drive_upload: bool = False,
    use_latest_blueprint: bool = False,
    campaign_brief_file: str = "",
) -> str:
    """Dispatch one exact source with explicit processing consent; upload stays separately opt-in."""
    if (
        not isinstance(confirm_drive_upload, bool) or not isinstance(use_latest_blueprint, bool)
        or not isinstance(campaign_brief_file, str)
    ):
        return "Persetujuan upload, pilihan blueprint, dan nama brief harus berupa nilai yang valid."
    if not isinstance(video_file, str) or not video_file.strip():
        return "Nama video wajib dipilih secara eksplisit."
    selected = video_file.strip()
    if (
        selected in {".", ".."} or "/" in selected or "\\" in selected
        or Path(selected).name != selected
        or any(ord(char) < 32 or ord(char) == 127 for char in selected)
    ):
        return "Hanya nama file persis di folder INPUT yang diizinkan."
    available, error = available_input_files()
    if error:
        return error
    if selected not in available:
        return "Nama file tidak cocok dengan inventaris INPUT terbaru. Refresh Drive dan pilih satu file yang terdaftar."
    selected_brief = campaign_brief_file.strip()
    if selected_brief:
        if (
            selected_brief in {".", ".."} or "/" in selected_brief or "\\" in selected_brief
            or Path(selected_brief).name != selected_brief
            or any(ord(char) < 32 or ord(char) == 127 for char in selected_brief)
            or Path(selected_brief).suffix.lower() not in SUPPORTED_BRIEF_EXTENSIONS
        ):
            return "Campaign brief harus berupa nama file persis dengan format TXT/MD/PDF/image yang didukung."
        briefs, brief_error = available_campaign_brief_files()
        if brief_error:
            return brief_error
        if selected_brief not in briefs:
            return "Campaign brief tidak cocok dengan inventaris INPUT terbaru. Refresh Drive dan pilih file yang terdaftar."
        if selected_brief == selected:
            return "Video sumber dan campaign brief harus merupakan dua file yang berbeda."
    audit = render_readiness_audit()
    if "HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS." not in audit:
        return "Dispatch diblokir oleh audit keamanan RENDER. " + format_render_audit_summary(audit)
    try:
        client_public_key = ensure_transfer_keypair()
        publish_transfer_public_key(client_public_key)
    except SecureTransferError as exc:
        return str(exc)
    job_id = "AUTOCLIP-" + uuid.uuid4().hex[:16].upper()
    requested_at = datetime.now(timezone.utc).replace(microsecond=0)
    try:
        args = [
            "workflow", "run", "cloud-full-pipeline.yml", "--repo", REPO,
            "--ref", DRIVE_REF, "-f", f"job_id={job_id}",
            "-f", f"video_file={selected}", "-f", "language=id",
            "-f", "confirm_processing=true",
            "-f", f"confirm_drive_upload={'true' if confirm_drive_upload else 'false'}",
            "-f", f"client_public_key_b64={base64.b64encode(client_public_key.encode('utf-8')).decode('ascii')}",
        ]
        if selected_brief:
            args.extend(["-f", f"campaign_brief_file={selected_brief}"])
        if use_latest_blueprint:
            blueprint = load_producer_blueprint()
            if blueprint is None:
                return "Blueprint AI Producer tidak tersedia atau tidak valid. Buat blueprint baru lewat chat."
            blueprint_json = json.dumps(blueprint, ensure_ascii=False, separators=(",", ":"))
            if len(blueprint_json) > 16000:
                return "Blueprint AI Producer melebihi batas aman 16000 karakter."
            args.extend(["-f", f"producer_blueprint_json={blueprint_json}"])
        result = _gh(args, timeout=30)
        if not save_render_request_state(job_id, requested_at):
            return "Workflow terkirim, tetapi status lokal gagal disimpan. Ambil hasil melalui GitHub Actions setelah selesai."
    except FileNotFoundError:
        return "GitHub CLI (gh) tidak ditemukan di Termux."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Tidak ada detail.").strip()
        return f"Workflow gagal dikirim; tidak ada klaim proses berhasil. {detail[:500]}"
    except subprocess.TimeoutExpired:
        return "Permintaan workflow timeout. Periksa GitHub Actions sebelum mencoba lagi agar tidak membuat proses duplikat."
    confirmation = "dan upload Drive OUTPUT" if confirm_drive_upload else "tanpa upload Drive"
    blueprint_note = " dengan blueprint AI Producer" if use_latest_blueprint else " dalam mode Auto Detect"
    brief_note = f" memakai brief {selected_brief}" if selected_brief else " tanpa campaign brief"
    detail = (result.stdout or "").strip()
    return (f"Workflow produksi dikirim untuk {selected} ({job_id}), dengan persetujuan processing "
            f"dan {confirmation}{blueprint_note}{brief_note}. Pantau hasil di GitHub Actions. " + detail[:240])


def show_render_dialog(connection) -> tuple[str, bool, bool, str] | None:
    """Collect one exact source and the separate optional Drive-upload approval."""
    import termuxgui as tg

    names, error = available_input_files()
    if error or not names:
        return None
    activity = tg.Activity(connection, dialog=True)
    root = tg.LinearLayout(activity)
    title = tg.TextView(activity, "RENDER VIDEO — PERSETUJUAN", root)
    title.settextsize(20)
    tg.TextView(
        activity,
        "Pilih nama file persis dari INPUT. Menekan PROSES berarti menyetujui download dan pemrosesan file tersebut.",
        root,
    )
    selected_file = names[0] if len(names) == 1 else None
    selected_label = tg.TextView(
        activity, f"Terpilih: {selected_file or 'Belum dipilih'}", root
    )
    selected_label.setmargin(4)
    file_scroll = tg.NestedScrollView(activity, root)
    file_list = tg.LinearLayout(activity, file_scroll)
    file_buttons = {}
    for name in names[:50]:
        button = tg.Button(activity, name, file_list)
        file_buttons[button.id] = name
    if len(names) > 50:
        tg.TextView(activity, f"... {len(names) - 50} file lain tidak ditampilkan di dialog.", root)
    brief_names, brief_error = available_campaign_brief_files()
    selected_brief = None
    brief_buttons = {}
    if brief_error:
        tg.TextView(activity, "Campaign brief tidak tersedia: " + brief_error, root)
    elif brief_names:
        tg.TextView(activity, "CAMPAIGN BRIEF (OPSIONAL) — pilih satu atau biarkan kosong", root)
        selected_brief_label = tg.TextView(activity, "Brief: tidak dipilih", root)
        brief_scroll = tg.NestedScrollView(activity, root)
        brief_list = tg.LinearLayout(activity, brief_scroll)
        no_brief = tg.Button(activity, "TANPA BRIEF", brief_list)
        brief_buttons[no_brief.id] = None
        for name in brief_names[:30]:
            button = tg.Button(activity, name, brief_list)
            brief_buttons[button.id] = name
        if len(brief_names) > 30:
            tg.TextView(activity, f"... {len(brief_names) - 30} brief lain tidak ditampilkan.", root)
    else:
        selected_brief_label = tg.TextView(activity, "Campaign brief: tidak dipilih (opsional)", root)
    upload_checkbox = tg.Checkbox(
        activity,
        "Saya juga menyetujui upload hasil ke Drive OUTPUT (persetujuan terpisah)",
        root,
        False,
    )
    blueprint_available = load_producer_blueprint() is not None
    blueprint_checkbox = None
    if blueprint_available:
        blueprint_checkbox = tg.Checkbox(
            activity,
            "Gunakan blueprint AI Producer terakhir (bukti sumber akan divalidasi ulang)",
            root,
            False,
        )
    buttons = tg.LinearLayout(activity, root, False)
    submit = tg.Button(activity, "PROSES VIDEO", buttons)
    cancel = tg.Button(activity, "BATAL", buttons)
    upload_approved = False
    blueprint_approved = False
    for event in connection.events():
        if event.type == tg.Event.destroy and event.value.get("finishing"):
            return None
        if event.type == tg.Event.click and event.value.get("id") in file_buttons:
            selected_file = file_buttons[event.value.get("id")]
            selected_label.settext(f"Terpilih: {selected_file}")
        if event.type == tg.Event.click and event.value.get("id") in brief_buttons:
            selected_brief = brief_buttons[event.value.get("id")]
            selected_brief_label.settext(
                f"Brief: {selected_brief or 'tidak dipilih'}"
            )
        if event.type == tg.Event.click and event.value.get("id") == upload_checkbox.id:
            upload_approved = bool(event.value.get("set"))
        if (
            blueprint_checkbox is not None
            and event.type == tg.Event.click
            and event.value.get("id") == blueprint_checkbox.id
        ):
            blueprint_approved = bool(event.value.get("set"))
        if event.type == tg.Event.click and event.value.get("id") == cancel.id:
            activity.finish()
            return None
        if event.type == tg.Event.click and event.value.get("id") == submit.id:
            if not selected_file:
                activity.toast("Pilih satu video dari INPUT terlebih dahulu.")
                continue
            activity.finish()
            return selected_file, upload_approved, blueprint_approved, selected_brief or ""
    return None


def render_readiness_audit() -> str:
    """Read-only checklist for the guarded pipeline; never dispatches processing."""
    lines = ["AUDIT RENDER — PEMERIKSAAN READ-ONLY", ""]
    blockers: list[str] = []
    try:
        _gh(["auth", "status"], timeout=15)
        lines.append("✓ Login GitHub aktif.")
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        lines.append("✗ Login GitHub belum dapat diverifikasi.")
        blockers.append("Login GitHub belum terverifikasi.")

    try:
        # Audit the actual staging branch, not the repository default branch.
        encoded = _gh([
            "api",
            f"repos/{REPO}/contents/.github/workflows/cloud-full-pipeline.yml?ref={DRIVE_REF}",
            "--jq", ".content",
        ], timeout=20).stdout.strip()
        workflow = base64.b64decode(encoded).decode("utf-8")
        required = {
            "manual workflow trigger": "workflow_dispatch:",
            "staging/test-branch guard": "github.ref == 'refs/heads/cloud-agent-integration-staging' || github.ref == 'refs/heads/work/production-readiness-roadmap'",
            "processing approval gate": "inputs.confirm_processing == true",
            "separate upload approval": "confirm_drive_upload:",
            "upload approval condition": "if: inputs.confirm_drive_upload == true",
            "processing approval defaults off": "default: false",
            "exact source filename input": "video_file:",
            "filename-only path guard": '$(basename "$VIDEO_FILE") != "$VIDEO_FILE"',
            "exact INPUT source lookup": 'rclone lsf "gdrive:INPUT" --files-only | grep -Fx -- "$VIDEO_FILE"',
            "output overwrite protection": 'grep -Fx -- "$JOB_ID/" <<< "$OUTPUT_DIRS"',
            "AI Producer blueprint input compatibility": "producer_blueprint_json:",
            "campaign brief input compatibility": "campaign_brief_file:",
            "campaign brief filename guard": '$(basename "$CAMPAIGN_BRIEF_FILE") != "$CAMPAIGN_BRIEF_FILE"',
            "campaign brief exact INPUT lookup": 'rclone lsf "gdrive:INPUT" --files-only | grep -Fx -- "$CAMPAIGN_BRIEF_FILE"',
            "campaign brief size cap": "15728640",
            "campaign brief extraction compatibility": "campaign_brief_ingest.py",
            "device public-key input": "client_public_key_b64:",
            "encrypted result artifact": "autoclip-full-pipeline-result-encrypted",
            "public-compatible processing guard": "inputs.client_public_key_b64 != ''",
            "raw artifact publication disabled": "name: autoclip-full-pipeline-result-encrypted",
        }
        missing = [label for label, token in required.items() if token not in workflow]
        for label in required:
            if label not in missing:
                lines.append(f"✓ Workflow: {label}.")
        for label in missing:
            lines.append(f"✗ Workflow: {label} belum terverifikasi.")
            blockers.append(f"Kontrak workflow tidak lengkap: {label}.")
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError, UnicodeError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        lines.append(f"✗ Konfigurasi workflow staging tidak dapat dibaca: {detail[:180]}")
        blockers.append("Konfigurasi workflow tidak dapat diaudit.")

    lines.append("")
    if isinstance(DRIVE_INVENTORY, dict) and DRIVE_INVENTORY.get("schema_version") == 1:
        folders = DRIVE_INVENTORY.get("folders", {})
        input_record = folders.get("INPUT") if isinstance(folders, dict) else None
        files = input_record.get("files") if isinstance(input_record, dict) else None
        if isinstance(files, list):
            lines.append(f"✓ Inventaris INPUT tersedia: {len(files)} file.")
            if files:
                lines.append("Sumber yang terdaftar:")
                for item in files[:20]:
                    if isinstance(item, dict):
                        lines.append(f"• {item.get('path') or item.get('name') or '(nama tidak tersedia)'}")
                lines.append("Pilih satu nama file secara eksplisit sebelum proses apa pun.")
            else:
                lines.append("✗ Folder INPUT kosong.")
                blockers.append("Belum ada video sumber di INPUT.")
        else:
            lines.append("✗ Data folder INPUT tidak lengkap.")
            blockers.append("Inventaris INPUT tidak lengkap.")
    else:
        lines.append("✗ Inventaris Drive belum dimuat di sesi panel ini.")
        lines.append("Tekan DRIVE ↻ untuk pemeriksaan read-only.")
        blockers.append("Inventaris Drive belum tersedia.")

    lines.extend(["", "Tidak ada video yang diunduh atau diproses. Workflow tidak dijalankan."])
    if blockers:
        lines.extend(["", "HASIL: BELUM SIAP UNTUK AKTIVASI"])
        lines.extend(f"• {item}" for item in blockers)
    else:
        lines.extend(["", "HASIL: KONTRAK KEAMANAN LOLOS PEMERIKSAAN STATIS."])
        lines.append("Ini bukan persetujuan untuk menjalankan render; pemilihan file dan dua persetujuan tetap wajib.")
    return "\n".join(lines)



def format_render_audit_summary(report: str) -> str:
    """Show the four promised audit sections in a compact phone-friendly view."""
    lines = report.splitlines()
    passed = [line[2:].strip() for line in lines if line.startswith("✓ ")]
    failed = [line[2:].strip() for line in lines if line.startswith("✗ ")]
    blockers: list[str] = []
    result_index = next(
        (index for index, line in enumerate(lines)
         if line.startswith("HASIL:")),
        None,
    )
    if result_index is not None:
        for line in lines[result_index + 1:]:
            if line.startswith("• "):
                blockers.append(line[2:].strip())

    if "HASIL: BELUM SIAP UNTUK AKTIVASI" in report:
        security_status = "BELUM SIAP — RENDER tetap terkunci."
    elif "HASIL: KONTRAK KEAMANAN LOLOS" in report:
        security_status = "LOLOS PEMERIKSAAN STATIS — bukan izin menjalankan RENDER."
    else:
        security_status = "BELUM DAPAT DIPASTIKAN — audit tidak lengkap."

    if blockers:
        next_step = blockers[0]
        if len(blockers) > 1:
            next_step += f" (+{len(blockers) - 1} penghambat lainnya)"
    elif failed:
        next_step = failed[0]
    elif "HASIL: KONTRAK KEAMANAN LOLOS" in report:
        next_step = "Pilih file sumber dan minta persetujuan processing serta upload secara terpisah."
    else:
        next_step = "Muat inventaris Drive lalu jalankan audit kembali."

    summary = [
        "AUDIT RENDER",
        "",
        f"✅ Pemeriksaan yang lolos: {len(passed)}",
    ]
    if passed:
        summary.extend(f"   • {item}" for item in passed[:4])
        if len(passed) > 4:
            summary.append(f"   • dan {len(passed) - 4} pemeriksaan lainnya")
    summary.extend([
        "",
        f"❌ Pemeriksaan yang gagal: {len(failed)}",
    ])
    if failed:
        summary.extend(f"   • {item}" for item in failed[:4])
        if len(failed) > 4:
            summary.append(f"   • dan {len(failed) - 4} pemeriksaan lainnya")
    summary.extend([
        "",
        f"🔒 Status keamanan RENDER: {security_status}",
        "",
        f"📌 Langkah berikutnya: {next_step}",
        "",
        "Mode read-only. Tidak ada render atau upload dijalankan.",
    ])
    return "\n".join(summary)


def login_status() -> str:
    try:
        result = _gh(["auth", "status"], timeout=15)
        return (result.stdout or result.stderr).strip()[:1200]
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        return f"Gagal memeriksa sesi GitHub: {detail[:500]}"

def load_ai_chat_history(path: Path = CHAT_HISTORY_PATH) -> list[dict[str, str]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    history = []
    for item in raw[-24:]:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            continue
        content = item.get("content")
        if isinstance(content, str) and content.strip():
            history.append({"role": item["role"], "content": content[:16000]})
    return history[-24:]


def save_ai_chat_history(history: list[dict[str, str]], path: Path = CHAT_HISTORY_PATH) -> None:
    safe = [
        {"role": item["role"], "content": item["content"][:16000]}
        for item in history[-24:]
        if isinstance(item, dict)
        and item.get("role") in {"user", "assistant"}
        and isinstance(item.get("content"), str)
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(safe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    temporary.replace(path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def format_ai_chat(history: list[dict[str, str]]) -> str:
    if not history:
        return (
            "AI PRODUCER\n"
            "Halo! Gue siap bantu merancang produksi AUTOCLIP.\n\n"
            "Ceritakan tujuan video, campaign, atau gaya editing yang lu inginkan.\n\n"
            "Catatan: AI Producer merancang blueprint; RENDER menjalankan mesin produksi dan QC."
        )
    lines = ["AUTOCLIP AI PRODUCER", ""]
    for item in history[-18:]:
        speaker = "LU" if item["role"] == "user" else "AI PRODUCER"
        lines.extend([f"{speaker}:", item["content"], ""])
    return "\n".join(lines).strip()


def request_ai_producer_reply(history: list[dict[str, str]], wait_seconds: int = 240) -> str:
    try:
        client_public_key = ensure_transfer_keypair()
    except SecureTransferError as exc:
        return str(exc)
    bounded = history[-12:]
    while bounded and len(json.dumps(bounded, ensure_ascii=False)) > 24000:
        bounded = bounded[1:]
    if not bounded:
        return "Pesan terlalu panjang atau kosong. Coba kirim instruksi yang lebih singkat."
    conversation_json = json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))
    list_args = [
        "run", "list", "--repo", REPO, "--workflow", "ai-producer-chat.yml",
        "--branch", DRIVE_REF, "--limit", "20",
        "--json", "databaseId,status,conclusion,createdAt,headBranch,url",
    ]
    try:
        before = json.loads(_gh(list_args, timeout=20).stdout or "[]")
        previous_ids = {
            item.get("databaseId") for item in before
            if isinstance(item, dict) and isinstance(item.get("databaseId"), int)
        }
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return "Belum bisa memeriksa riwayat AI Producer di GitHub Actions. Coba lagi."
    try:
        _gh([
            "workflow", "run", "ai-producer-chat.yml", "--repo", REPO,
            "--ref", DRIVE_REF, "-f", f"conversation_json={conversation_json}",
            "-f", f"client_public_key_b64={base64.b64encode(client_public_key.encode('utf-8')).decode('ascii')}",
        ], timeout=30)
    except FileNotFoundError:
        return "GitHub CLI tidak ditemukan. AI Producer belum bisa menghubungi AI Router."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Tidak ada detail.").strip()
        return f"AI Producer belum bisa mengirim pesan ke workflow: {detail[:350]}"
    except subprocess.TimeoutExpired:
        return "Permintaan AI Producer timeout saat dikirim. Coba lagi."
    deadline = time.monotonic() + max(30, min(wait_seconds, 300))
    run = None
    while time.monotonic() < deadline:
        try:
            runs = json.loads(_gh(list_args, timeout=20).stdout or "[]")
            for candidate in runs:
                if not isinstance(candidate, dict) or candidate.get("headBranch") != DRIVE_REF:
                    continue
                run_id = candidate.get("databaseId")
                if not isinstance(run_id, int) or run_id in previous_ids:
                    continue
                run = candidate
                break
            if run and run.get("status") == "completed":
                break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
        time.sleep(5)
    if not run:
        return "AI Producer masih menunggu GitHub Actions. Coba kirim pesan lagi sebentar."
    if run.get("status") != "completed":
        return f"AI Producer masih memproses permintaan (run {run.get('databaseId')}). Coba lagi nanti."
    if run.get("conclusion") != "success":
        return f"Workflow AI Producer gagal. Detail: {run.get('url') or ACTIONS_URL}"
    with tempfile.TemporaryDirectory(prefix="autoclip-ai-chat-") as temp_dir:
        try:
            _gh([
                "run", "download", str(run["databaseId"]), "--repo", REPO,
                "--name", "ai-producer-chat-result-encrypted", "--dir", temp_dir,
            ], timeout=60)
            encrypted_path = Path(temp_dir) / "ai-producer-chat-result.json.gpg"
            result_path = Path(temp_dir) / "ai-producer-chat-result.json"
            decrypt_transfer_artifact(encrypted_path, result_path)
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except (KeyError, OSError, json.JSONDecodeError, SecureTransferError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return "Workflow AI Producer selesai, tetapi jawaban tidak dapat diambil. Coba lagi."
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return str(payload.get("message") if isinstance(payload, dict) else "Respons AI tidak valid.")
    reply = payload.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        return "AI Router tidak mengembalikan jawaban yang bisa dibaca."
    if "blueprint" in payload:
        if not save_producer_blueprint(payload.get("blueprint")):
            return "AI Producer mengirim blueprint, tetapi validasi penyimpanan lokal gagal. Blueprint tidak akan dipakai saat render."
        reply = reply.strip() + "\n\nBlueprint tersimpan di perangkat. Saat RENDER, centang opsi blueprint jika ingin menerapkannya."
    return reply.strip()[:8000]


def send_ai_producer_message(history: list[dict[str, str]], prompt: str) -> str:
    clean = prompt.strip()
    if not clean:
        return "Tulis pesan dulu sebelum mengirim."
    history.append({"role": "user", "content": clean[:16000]})
    save_ai_chat_history(history)
    reply = request_ai_producer_reply(history)
    history.append({"role": "assistant", "content": reply})
    save_ai_chat_history(history)
    return reply


def run_cli_menu() -> None:
    print("\n=== AUTOCLIP INFINITY ===")
    print(installation_info())
    print("1. PROJECT — buka repository AUTOCLIP")
    print("2. DRIVE ↻ — refresh inventaris INPUT (read-only)")
    print("3. STATUS — ringkasan login, Actions, dan Drive")
    print("4. HASIL — ambil dan dekripsi hasil render terakhir")
    print("5. AUDIT RENDER — pemeriksaan keamanan read-only")
    print("6. RENDER — pilih sumber dan setujui processing")
    choice = input("\nPilih: ").strip()
    if choice == "1":
        print(open_repo())
    elif choice == "2":
        print(refresh_drive_inventory())
    elif choice == "3":
        print(system_status())
    elif choice == "4":
        print(download_latest_pipeline_result())
    elif choice == "5":
        print(render_readiness_audit())
    elif choice == "6":
        names, error = available_input_files()
        if error:
            print(error)
            return
        print("File INPUT:")
        for name in names:
            print(f"• {name}")
        selected = input("Nama file persis: ").strip()
        if input("Ketik PROSES untuk menyetujui download dan pemrosesan: ").strip() != "PROSES":
            print("Dibatalkan. Tidak ada workflow yang dijalankan.")
            return
        upload = input("Ketik UPLOAD hanya jika juga menyetujui penulisan ke Drive OUTPUT: ").strip() == "UPLOAD"
        use_blueprint = input("Ketik BLUEPRINT jika ingin memakai blueprint AI Producer terakhir: ").strip() == "BLUEPRINT"
        briefs, brief_error = available_campaign_brief_files()
        selected_brief = ""
        if not brief_error and briefs:
            print("Campaign brief opsional:")
            for name in briefs:
                print(f"• {name}")
            selected_brief = input("Nama brief persis (kosongkan untuk tanpa brief): ").strip()
        print(dispatch_full_pipeline(
            selected, confirm_drive_upload=upload, use_latest_blueprint=use_blueprint,
            campaign_brief_file=selected_brief,
        ))



def run_cli() -> None:
    history = load_ai_chat_history()
    print("\n" + format_ai_chat(history))
    print("\nKetik /menu untuk fitur project, /clear untuk menghapus riwayat lokal, atau /exit.")
    while True:
        try:
            prompt = input("\nLu: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if prompt == "/exit":
            return
        if prompt == "/menu":
            run_cli_menu()
            continue
        if prompt == "/clear":
            history.clear()
            save_ai_chat_history(history)
            print(format_ai_chat(history))
            continue
        if not prompt:
            continue
        print("\nAI Producer sedang berpikir...")
        reply = send_ai_producer_message(history, prompt)
        print("\nAI Producer:\n" + reply)


def run_gui() -> None:
    import termuxgui as tg

    with tg.Connection() as connection:
        activity = tg.Activity(connection)
        root = tg.LinearLayout(activity)
        title = tg.TextView(activity, "AUTOCLIP INFINITY — AI PRODUCER", root)
        title.settextsize(22)
        title.setlinearlayoutparams(0)
        title.setheight(tg.View.WRAP_CONTENT)
        subtitle = tg.TextView(activity, f"AI Studio  |  {installation_info()}", root)
        subtitle.setlinearlayoutparams(0)
        subtitle.setheight(tg.View.WRAP_CONTENT)

        history = load_ai_chat_history()
        chat_scroll = tg.NestedScrollView(activity, root)
        chat_scroll.setlinearlayoutparams(1)
        chat_view = tg.TextView(activity, format_ai_chat(history), chat_scroll, selectabletext=True)

        input_row = tg.LinearLayout(activity, root, False)
        input_row.setlinearlayoutparams(0)
        input_row.setheight(tg.View.WRAP_CONTENT)
        prompt_input = tg.EditText(activity, "", input_row)
        prompt_input.setlinearlayoutparams(4)
        send_button = tg.Button(activity, "KIRIM", input_row)

        status = tg.TextView(
            activity,
            "AI Producer memakai AI Router gratis. RENDER berjalan terpisah dan selalu meminta persetujuan processing; upload Drive tetap opsional dengan persetujuan kedua.",
            root,
            selectabletext=True,
        )
        status.setlinearlayoutparams(0)
        status.setheight(tg.View.WRAP_CONTENT)
        loading = tg.TextView(activity, "", root)
        loading.setlinearlayoutparams(0)
        loading.setheight(tg.View.WRAP_CONTENT)

        nav_rows = []
        nav_layouts = []
        for labels in (
            ("PROJECT", "DRIVE ↻", "STATUS"),
            ("HASIL", "AUDIT RENDER", "RENDER"),
        ):
            row = tg.LinearLayout(activity, root, False)
            row.setlinearlayoutparams(0)
            row.setheight(tg.View.WRAP_CONTENT)
            nav_layouts.append(row)
            for label in labels:
                button = tg.Button(activity, label, row)
                nav_rows.append((button, label))

        action_lock = threading.Lock()

        def run_with_loading(label: str, action) -> None:
            if not action_lock.acquire(blocking=False):
                status.settext("Masih ada permintaan yang berjalan. Tunggu sampai selesai.")
                return
            def worker() -> None:
                stop = threading.Event()
                frames = ("◐", "◓", "◑", "◒")
                def animate() -> None:
                    index = 0
                    while not stop.is_set():
                        loading.settext(f"{frames[index % len(frames)]}  {label}")
                        index += 1
                        stop.wait(0.3)
                animation = threading.Thread(target=animate, daemon=True)
                animation.start()
                try:
                    status.settext("Permintaan sedang berjalan. Mohon tunggu...")
                    result = action()
                    status.settext(str(result)[:1200])
                except Exception as exc:
                    status.settext(f"Proses gagal: {type(exc).__name__}: {exc}")
                finally:
                    stop.set()
                    animation.join(timeout=1)
                    loading.settext("")
                    action_lock.release()
            threading.Thread(target=worker, daemon=True).start()

        def send_current_prompt() -> None:
            if action_lock.locked():
                status.settext("Masih ada permintaan yang berjalan. Tunggu sampai selesai.")
                return
            prompt = prompt_input.gettext().strip()
            if not prompt:
                status.settext("Tulis pesan sebelum menekan KIRIM.")
                return
            history.append({"role": "user", "content": prompt[:16000]})
            save_ai_chat_history(history)
            chat_view.settext(format_ai_chat(history))
            prompt_input.settext("")
            def request_reply():
                reply = request_ai_producer_reply(history)
                history.append({"role": "assistant", "content": reply})
                save_ai_chat_history(history)
                chat_view.settext(format_ai_chat(history))
                return "AI Producer selesai menjawab."
            run_with_loading("AI Producer sedang berpikir...", request_reply)

        for event in connection.events():
            if event.type == tg.Event.click:
                event_id = event.value.get("id")
                if event_id == send_button.id:
                    send_current_prompt()
                    continue
                selected = next((label for button, label in nav_rows if event_id == button.id), None)
                if selected is None:
                    continue
                if selected == "PROJECT":
                    run_with_loading("Membuka repository...", open_repo)
                elif selected == "RENDER":
                    names, error = available_input_files()
                    if error:
                        status.settext(error)
                        continue
                    if not names:
                        status.settext("Folder INPUT kosong. Tidak ada video yang dapat diproses.")
                        continue
                    selection = show_render_dialog(connection)
                    if selection is None:
                        status.settext("Render dibatalkan. Tidak ada workflow yang dijalankan.")
                        continue
                    video_file, upload_approved, blueprint_approved, campaign_brief_file = selection
                    run_with_loading(
                        "Mengirim workflow produksi dengan persetujuan yang dipilih...",
                        lambda: dispatch_full_pipeline(
                            video_file,
                            confirm_drive_upload=upload_approved,
                            use_latest_blueprint=blueprint_approved,
                            campaign_brief_file=campaign_brief_file,
                        ),
                    )
                elif selected == "AUDIT RENDER":
                    run_with_loading("Memeriksa kontrak keamanan render...", lambda: format_render_audit_summary(render_readiness_audit()))
                elif selected == "STATUS":
                    run_with_loading("Memeriksa GitHub, Actions, dan Drive...", lambda: system_status()[:5000])
                elif selected == "HASIL":
                    run_with_loading("Mengambil hasil render terenkripsi...", download_latest_pipeline_result)
                elif selected == "DRIVE ↻":
                    run_with_loading("Memeriksa Drive (read-only)...", lambda: refresh_drive_inventory()[:12000])
            elif event.type == tg.Event.destroy and event.value.get("finishing"):
                break



def main() -> None:
    try:
        run_gui()
    except (ImportError, RuntimeError, OSError) as exc:
        print(f"GUI Termux tidak tersedia ({exc}); memakai chat terminal.")
        run_cli()


if __name__ == "__main__":
    main()
