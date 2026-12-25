#!/usr/bin/env python3
"""AUTOCLIP INFINITY's dedicated Termux:GUI project interface.

Drive inventory is read-only and retrieved through a manually dispatched
GitHub Actions workflow. Processing and Drive writes remain separate actions.
"""
from __future__ import annotations

import json
import platform
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = "zianrm36-netizen/autoclip-infinity"
DRIVE_REF = "cloud-agent-integration-staging"
ACTIONS_URL = f"https://github.com/{REPO}/actions"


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

def copy_result_to_clipboard(value: str) -> str:
    """Copy text using Termux:API and return a concise result for the GUI."""
    if not value.strip():
        return "Belum ada hasil yang bisa disalin."
    try:
        subprocess.run(
            ["termux-clipboard-set"],
            input=value,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=3,
        )
        return "✅ BERHASIL TERSALIN — hasil sudah masuk clipboard HP.\n\n" + value
    except FileNotFoundError:
        return "❌ Clipboard tidak tersedia. Pastikan Termux:API terpasang."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "Clipboard tidak merespons.").strip()
        return f"❌ Gagal menyalin: {detail[:180]}"
    except subprocess.TimeoutExpired:
        return "❌ Clipboard tidak merespons (timeout). Pastikan aplikasi Termux:API aktif."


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
    return "\n".join(lines)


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
        for folder in ("INPUT", "OUTPUT"):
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
        workflow = _gh([
            "workflow", "view", "cloud-full-pipeline.yml",
            "--repo", REPO, "--yaml",
        ], timeout=20).stdout
        required = {
            "manual workflow trigger": "workflow_dispatch:",
            "staging-only guard": "github.ref == 'refs/heads/cloud-agent-integration-staging'",
            "processing approval gate": "inputs.confirm_processing == true",
            "separate upload approval": "confirm_drive_upload:",
            "upload approval condition": "if: inputs.confirm_drive_upload == true",
            "processing approval defaults off": "default: false",
        }
        missing = [label for label, token in required.items() if token not in workflow]
        for label in required:
            if label not in missing:
                lines.append(f"✓ Workflow: {label}.")
        for label in missing:
            lines.append(f"✗ Workflow: {label} belum terverifikasi.")
            blockers.append(f"Kontrak workflow tidak lengkap: {label}.")
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        lines.append(f"✗ Konfigurasi workflow tidak dapat dibaca: {detail[:180]}")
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


def run_cli() -> None:
    print("\n=== AUTOCLIP INFINITY ===")
    print(installation_info())
    print("1. PROJECT — buka repository AUTOCLIP")
    print("2. DRIVE ↻ — refresh dan tampilkan INPUT + OUTPUT")
    print("3. STATUS — ringkasan login, Actions, dan Drive")
    print("4. ACTIONS — buka riwayat workflow")
    print("5. AUDIT RENDER — pemeriksaan keamanan read-only")
    print("6. RENDER — belum diaktifkan")
    choice = input("\nPilih: ").strip()
    if choice == "1":
        print(open_repo())
    elif choice == "2":
        print(refresh_drive_inventory())
    elif choice == "3":
        print(system_status())
    elif choice == "4":
        print(open_actions())
    elif choice == "5":
        print(render_readiness_audit())
    elif choice == "6":
        print("Render belum diaktifkan. Pemilihan file dan persetujuan processing + upload tetap wajib.")


def run_gui() -> None:
    import termuxgui as tg

    with tg.Connection() as connection:
        activity = tg.Activity(connection)
        root = tg.LinearLayout(activity)
        title = tg.TextView(activity, "AUTOCLIP INFINITY", root)
        title.settextsize(24)
        subtitle = tg.TextView(activity, f"Cloud video workflow controller\\n{installation_info()}", root)

        buttons: list[tuple[object, str]] = []
        for label in ("PROJECT", "DRIVE ↻", "STATUS", "ACTIONS", "AUDIT RENDER", "RENDER"):
            button = tg.Button(activity, label, root)
            buttons.append((button, label))

        status = tg.TextView(
            activity,
            "Pilih menu. DRIVE ↻ mengambil daftar INPUT dan OUTPUT dari Google Drive (read-only).",
            root,
        )
        loading = tg.TextView(activity, "", root)
        status.sendlongclickevent(True)

        action_lock = threading.Lock()
        last_result = {"text": ""}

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
                    if not label.startswith("Menyalin hasil"):
                        last_result["text"] = str(result)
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
                if selected == "PROJECT":
                    run_with_loading("Membuka repository...", open_repo)
                elif selected == "RENDER":
                    status.settext(
                        "Render belum diaktifkan. Panel harus meminta file sumber "
                        "yang tepat serta persetujuan processing dan upload secara terpisah."
                    )
                elif selected == "AUDIT RENDER":
                    run_with_loading("Memeriksa kontrak keamanan render...", lambda: format_render_audit_summary(render_readiness_audit()))
                elif selected == "STATUS":
                    run_with_loading("Memeriksa GitHub, Actions, dan Drive...", lambda: system_status()[:5000])
                elif selected == "ACTIONS":
                    run_with_loading("Membuka GitHub Actions...", open_actions)
                elif selected == "DRIVE ↻":
                    run_with_loading(
                        "Menjalankan pemeriksaan Drive dan menunggu hasil...",
                        lambda: refresh_drive_inventory()[:12000],
                    )
            elif event.type == tg.Event.longClick and event.value.get("id") == status.id:
                result_to_copy = last_result["text"]
                if not result_to_copy.strip():
                    status.settext("Belum ada hasil. Jalankan pemeriksaan dulu, lalu tekan dan tahan area hasil.")
                else:
                    run_with_loading(
                        "Menyalin hasil...",
                        lambda: copy_result_to_clipboard(result_to_copy),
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
