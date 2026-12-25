#!/usr/bin/env python3
"""AUTOCLIP INFINITY's dedicated Termux:GUI project interface.

Drive inventory is read-only and retrieved through a manually dispatched
GitHub Actions workflow. Processing and Drive writes remain separate actions.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = "zianrm36-netizen/autoclip-infinity"
DRIVE_REF = "cloud-agent-integration-staging"
ACTIONS_URL = f"https://github.com/{REPO}/actions"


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
    for folder in ("INPUT", "OUTPUT"):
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
    return "\\n".join(lines)


def show_input_files() -> str:
    return format_drive_folder(DRIVE_INVENTORY, "INPUT")


def show_output_files() -> str:
    return format_drive_folder(DRIVE_INVENTORY, "OUTPUT")


DRIVE_REQUESTED_AT: datetime | None = None


def start_drive_inventory() -> str:
    """Dispatch a fresh read-only inventory without blocking the GUI."""
    global DRIVE_REQUESTED_AT
    try:
        _gh(["workflow", "run", "drive-source-preflight.yml", "--repo", REPO, "--ref", DRIVE_REF], timeout=25)
        DRIVE_REQUESTED_AT = datetime.now(timezone.utc).replace(microsecond=0)
        return "Permintaan inventaris Drive dikirim. Tunggu sebentar, lalu tekan DRIVE ↻ lagi untuk melihat INPUT dan OUTPUT."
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
            "--json", "databaseId,status,conclusion,createdAt,headBranch,url",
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
            _gh(["run", "download", str(run_id), "--repo", REPO, "--name", "drive-inventory", "--dir", temp_dir], timeout=60)
            inventory_path = Path(temp_dir) / "drive-inventory.json"
            if not inventory_path.is_file():
                DRIVE_REQUESTED_AT = None
                return "Workflow berhasil, tetapi file inventaris tidak ditemukan di artifact."
            try:
                data = json.loads(inventory_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                DRIVE_REQUESTED_AT = None
                return "Artifact inventaris Drive rusak atau tidak dapat dibaca."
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

def login_status() -> str:
    try:
        result = _gh(["auth", "status"], timeout=15)
        return (result.stdout or result.stderr).strip()[:1200]
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        return f"Gagal memeriksa sesi GitHub: {detail[:500]}"


def run_cli() -> None:
    print("\n=== AUTOCLIP INFINITY ===")
    print("1. KODE — buka repository")
    print("2. LOGIN — periksa sesi GitHub (tanpa login ulang)")
    print("3. RENDER — belum diaktifkan")
    print("4. STATUS — baca status GitHub Actions")
    print("5. PROJECT — buka repository")
    print("6. HASIL — lihat daftar file OUTPUT dari inventaris terakhir")
    print("7. ACTIONS — buka daftar workflow GitHub")
    print("8. DRIVE — refresh daftar file INPUT dan OUTPUT (read-only)")
    print("9. INPUT — lihat daftar video sumber dari inventaris terakhir")
    choice = input("\nPilih: ").strip()
    if choice in {"1", "5"}:
        print(open_repo())
    elif choice == "2":
        print(login_status())
    elif choice == "3":
        print("Render belum diaktifkan. Perlu pemilihan file yang tepat dan persetujuan processing + upload secara terpisah.")
    elif choice == "4":
        print(read_only_status())
    elif choice == "6":
        print(show_output_files())
    elif choice == "7":
        print(open_actions())
    elif choice == "8":
        print(refresh_drive_inventory())
    elif choice == "9":
        print(show_input_files())


def run_gui() -> None:
    import termuxgui as tg

    with tg.Connection() as connection:
        activity = tg.Activity(connection)
        root = tg.LinearLayout(activity)
        title = tg.TextView(activity, "AUTOCLIP INFINITY", root)
        title.settextsize(24)
        subtitle = tg.TextView(activity, "Cloud video workflow controller", root)

        buttons: list[tuple[object, str]] = []
        for label in ("KODE", "LOGIN", "RENDER", "STATUS", "PROJECT", "INPUT", "HASIL", "ACTIONS", "DRIVE ↻"):
            button = tg.Button(activity, label, root)
            buttons.append((button, label))

        status = tg.TextView(
            activity,
            "Pilih menu. DRIVE ↻ mengambil daftar INPUT dan OUTPUT dari Google Drive (read-only).",
            root,
        )
        loading = tg.TextView(activity, "", root)

        action_lock = threading.Lock()

        def run_with_loading(label: str, action) -> None:
            """Run slow work in the background while the GUI stays responsive."""
            if not action_lock.acquire(blocking=False):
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
                    status.settext(str(result))
                except Exception as exc:
                    status.settext(f"Proses gagal: {type(exc).__name__}: {exc}")
                finally:
                    stop.set()
                    animation.join(timeout=1)
                    loading.settext("")
                    action_lock.release()

            threading.Thread(target=worker, daemon=True).start()

        for event in connection.events():
            if event.type == tg.Event.click:
                selected = next(
                    (label for button, label in buttons
                     if event.value.get("id") == button.id),
                    None,
                )
                if selected is None:
                    continue
                if selected in {"KODE", "PROJECT"}:
                    run_with_loading("Membuka repository...", open_repo)
                elif selected == "LOGIN":
                    run_with_loading("Memeriksa sesi GitHub...", login_status)
                elif selected == "RENDER":
                    status.settext(
                        "Render belum diaktifkan. Panel harus meminta file sumber "
                        "yang tepat serta persetujuan processing dan upload secara terpisah."
                    )
                elif selected == "STATUS":
                    run_with_loading("Mengambil status GitHub Actions...", lambda: read_only_status()[:1800])
                elif selected == "INPUT":
                    status.settext(show_input_files()[:12000])
                elif selected == "HASIL":
                    status.settext(show_output_files()[:12000])
                elif selected == "ACTIONS":
                    run_with_loading("Membuka GitHub Actions...", open_actions)
                elif selected == "DRIVE ↻":
                    run_with_loading(
                        "Menjalankan pemeriksaan Drive dan menunggu hasil...",
                        lambda: refresh_drive_inventory()[:12000],
                    )
            elif event.type == tg.Event.destroy and event.value.get("finishing"):
                break


def main() -> None:
    try:
        run_gui()
    except (ImportError, RuntimeError, OSError) as exc:
        print(f"GUI Termux tidak tersedia ({exc}); memakai menu terminal.")
        run_cli()


if __name__ == "__main__":
    main()
