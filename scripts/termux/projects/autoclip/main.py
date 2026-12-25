#!/usr/bin/env python3
"""AUTOCLIP INFINITY's dedicated Termux:GUI project interface.

This is a project-owned screen, separate from the Workspace Hub launcher.
Operational actions remain read-only/informational until their guarded
GitHub Actions workflows are explicitly wired and tested.
"""
from __future__ import annotations

import subprocess
import webbrowser

REPO = "zianrm36-netizen/autoclip-infinity"


def read_only_status() -> str:
    try:
        result = subprocess.run(
            ["gh", "run", "list", "--repo", REPO, "--limit", "5",
             "--json", "name,status,conclusion,headBranch,createdAt"],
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


def open_repo() -> str:
    try:
        subprocess.Popen(
            ["termux-open-url", f"https://github.com/{REPO}"],
            start_new_session=True,
        )
        return "Repository AUTOCLIP INFINITY dibuka."
    except (FileNotFoundError, OSError):
        return f"Repository: https://github.com/{REPO}"


def run_cli() -> None:
    print("\n=== AUTOCLIP INFINITY ===")
    print("1. KODE — buka repository")
    print("2. LOGIN — periksa sesi GitHub (tanpa login ulang)")
    print("3. RENDER — belum diaktifkan")
    print("4. STATUS — baca status GitHub Actions")
    print("5. PROJECT — buka repository")
    print("6. HASIL — akses output belum dikonfigurasi")
    choice = input("\nPilih: ").strip()
    if choice in {"1", "5"}:
        print(open_repo())
    elif choice == "2":
        result = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
        print(result.stdout or result.stderr)
    elif choice == "3":
        print("Render belum diaktifkan dari panel. Perlu pemilihan file dan persetujuan processing + upload terpisah.")
    elif choice == "4":
        print(read_only_status())
    elif choice == "6":
        print("Lokasi output Google Drive belum dikonfigurasi di panel.")


def run_gui() -> None:
    import termuxgui as tg

    with tg.Connection() as connection:
        activity = tg.Activity(connection)
        root = tg.LinearLayout(activity)
        title = tg.TextView(activity, "AUTOCLIP INFINITY", root)
        title.settextsize(24)
        subtitle = tg.TextView(activity, "Cloud video workflow controller", root)

        buttons: list[tuple[object, str]] = []
        for label in ("KODE", "LOGIN", "RENDER", "STATUS", "PROJECT", "HASIL"):
            button = tg.Button(activity, label, root)
            buttons.append((button, label))

        status = tg.TextView(
            activity,
            "Pilih menu. Render dan upload belum dijalankan dari panel ini.",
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
                    result = subprocess.run(
                        ["gh", "auth", "status"],
                        capture_output=True, text=True,
                    )
                    status.settext((result.stdout or result.stderr).strip()[:1200])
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
