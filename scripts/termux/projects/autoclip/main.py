#!/usr/bin/env python3
"""AUTOCLIP INFINITY's dedicated Termux:GUI project interface.

GitHub Actions navigation and status are read-only in this phase.
Processing and Drive writes remain unavailable from this panel.
"""
from __future__ import annotations

import subprocess

REPO = "zianrm36-netizen/autoclip-infinity"
ACTIONS_URL = f"https://github.com/{REPO}/actions"
DRIVE_WORKFLOW_URL = f"https://github.com/{REPO}/actions/workflows/drive-source-preflight.yml"


def read_only_status() -> str:
    try:
        result = subprocess.run(
            ["gh", "run", "list", "--repo", REPO, "--limit", "5",
             "--json", "workflowName,status,conclusion,headBranch,createdAt"],
            check=True, capture_output=True, text=True, timeout=20,
        )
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
        subprocess.Popen(
            ["termux-open-url", url],
            start_new_session=True,
        )
        return fallback
    except (FileNotFoundError, OSError):
        return url


def open_repo() -> str:
    return open_url(f"https://github.com/{REPO}", "Repository AUTOCLIP INFINITY dibuka.")


def open_actions() -> str:
    return open_url(ACTIONS_URL, "GitHub Actions dibuka. Dari sini lu bisa melihat workflow dan riwayat run.")


def read_only_drive_status() -> str:
    try:
        result = subprocess.run(
            ["gh", "run", "list", "--repo", REPO, "--workflow",
             "drive-source-preflight.yml", "--limit", "3",
             "--json", "status,conclusion,headBranch,createdAt,url"],
            check=True, capture_output=True, text=True, timeout=20,
        )
        return result.stdout.strip() or "Belum ada riwayat preflight Google Drive."
    except FileNotFoundError:
        return "GitHub CLI (gh) tidak ditemukan di Termux."
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Tidak ada detail.").strip()
        return f"Gagal membaca riwayat Drive preflight: {detail[:500]}"
    except subprocess.TimeoutExpired:
        return "Permintaan riwayat Drive preflight timeout."


def open_drive_workflow() -> str:
    return open_url(
        DRIVE_WORKFLOW_URL,
        "Halaman workflow Drive preflight dibuka. Workflow ini hanya inventaris read-only.",
    )


def login_status() -> str:
    try:
        result = subprocess.run(
            ["gh", "auth", "status"], capture_output=True, text=True, timeout=15,
        )
        return (result.stdout or result.stderr).strip()[:1200]
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return f"Gagal memeriksa sesi GitHub: {exc}"


def run_cli() -> None:
    print("\n=== AUTOCLIP INFINITY ===")
    print("1. KODE — buka repository")
    print("2. LOGIN — periksa sesi GitHub (tanpa login ulang)")
    print("3. RENDER — belum diaktifkan")
    print("4. STATUS — baca status GitHub Actions")
    print("5. PROJECT — buka repository")
    print("6. HASIL — akses output belum dikonfigurasi")
    print("7. ACTIONS — buka daftar workflow GitHub")
    print("8. DRIVE — baca riwayat preflight Drive (read-only)")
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
        print("Lokasi output Google Drive belum dikonfigurasi di panel.")
    elif choice == "7":
        print(open_actions())
    elif choice == "8":
        print(read_only_drive_status())
        print(open_drive_workflow())


def run_gui() -> None:
    import termuxgui as tg

    with tg.Connection() as connection:
        activity = tg.Activity(connection)
        root = tg.LinearLayout(activity)
        title = tg.TextView(activity, "AUTOCLIP INFINITY", root)
        title.settextsize(24)
        subtitle = tg.TextView(activity, "Cloud video workflow controller", root)

        buttons: list[tuple[object, str]] = []
        for label in ("KODE", "LOGIN", "RENDER", "STATUS", "PROJECT", "HASIL", "ACTIONS", "DRIVE"):
            button = tg.Button(activity, label, root)
            buttons.append((button, label))

        status = tg.TextView(
            activity,
            "Pilih menu. Actions hanya membuka GitHub; render dan upload belum diaktifkan.",
            root,
        )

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
                    status.settext(open_repo())
                elif selected == "LOGIN":
                    status.settext(login_status())
                elif selected == "RENDER":
                    status.settext(
                        "Render belum diaktifkan. Panel harus meminta file sumber "
                        "yang tepat serta persetujuan processing dan upload secara terpisah."
                    )
                elif selected == "STATUS":
                    status.settext(read_only_status()[:1800])
                elif selected == "HASIL":
                    status.settext(
                        "Akses output Google Drive belum dikonfigurasi. "
                        "Belum ada file yang diunggah atau diubah."
                    )
                elif selected == "ACTIONS":
                    status.settext(open_actions())
                elif selected == "DRIVE":
                    status.settext(read_only_drive_status()[:1400] + "\\n" + open_drive_workflow())
            elif event.type == tg.Event.destroy and event.value.get("finishing"):
                break


def main() -> None:
    try:
        run_gui()
    except (ImportError, RuntimeError, OSError) as exc:
        print(f"GUI Termux:GUI tidak tersedia ({exc}); memakai menu terminal.")
        run_cli()


if __name__ == "__main__":
    main()
