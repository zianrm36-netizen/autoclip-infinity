#!/usr/bin/env python3
"""Workspace Hub: one Termux launcher for multiple independent projects."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "workspace-hub"
REGISTRY = CONFIG_DIR / "projects.json"
AUTOCLIP_FALLBACK = Path.home() / "command-center" / "main.py"

DEFAULT_PROJECTS = [
    {
        "id": "autoclip-infinity",
        "name": "AUTOCLIP INFINITY",
        "description": "Cloud video workflow controller",
        "launch": ["python", str(AUTOCLIP_FALLBACK)],
        "enabled": True,
    }
]


def load_projects() -> list[dict]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not REGISTRY.exists():
        save_projects(DEFAULT_PROJECTS)
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("project registry must be a JSON list")
        return [
            item for item in data
            if isinstance(item, dict)
            and item.get("enabled", True)
            and item.get("id")
            and item.get("name")
        ]
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Workspace Hub: registry error: {exc}", file=sys.stderr)
        return DEFAULT_PROJECTS.copy()


def save_projects(projects: list[dict]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary = REGISTRY.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(projects, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(REGISTRY)


def require_github_login() -> bool:
    """Require a valid GitHub CLI session before entering any project."""
    if not shutil.which("gh"):
        print("GitHub CLI (gh) belum terpasang. Jalankan installer Workspace Hub.")
        return False

    status = subprocess.run(
        ["gh", "auth", "status", "--hostname", "github.com"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if status.returncode == 0:
        return True

    print("Login GitHub wajib sebelum membuka project.")
    print("Browser/device login GitHub akan dibuka; ikuti instruksi resminya.")
    login = subprocess.run(
        ["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web"],
        check=False,
    )
    if login.returncode != 0:
        print("Login GitHub belum selesai. Project tidak dibuka.")
        return False

    verify = subprocess.run(
        ["gh", "auth", "status", "--hostname", "github.com"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if verify.returncode != 0:
        print("Verifikasi login GitHub gagal. Project tidak dibuka.")
        return False
    return True


def launch_project_after_login(project: dict) -> None:
    command = project.get("launch")
    if not isinstance(command, list) or not command:
        print(f"{project['name']}: belum memiliki launcher.")
        return
    expanded = [os.path.expandvars(os.path.expanduser(str(part))) for part in command]
    if expanded[0] == "python":
        expanded[0] = sys.executable
    try:
        subprocess.Popen(expanded, start_new_session=True)
    except OSError as exc:
        print(f"Gagal membuka {project['name']}: {exc}", file=sys.stderr)


def run_cli(projects: list[dict]) -> None:
    print("\n=== WORKSPACE HUB ===")
    for index, project in enumerate(projects, 1):
        print(f"{index}. {project['name']}")
    print(f"{len(projects) + 1}. Tambah project (panduan)")
    print(f"{len(projects) + 2}. Pengaturan")
    print("0. Keluar")
    choice = input("\nPilih: ").strip()
    if choice == "0":
        return
    if choice.isdigit() and 1 <= int(choice) <= len(projects):
        project = projects[int(choice) - 1]\n        if require_github_login():\n            launch_project_after_login(project)
    elif choice == str(len(projects) + 1):
        print(f"Registry project: {REGISTRY}")
        print("Project baru dapat ditambahkan sebagai entri JSON di registry.")
    elif choice == str(len(projects) + 2):
        print(f"Folder konfigurasi: {CONFIG_DIR}")
        print(f"Project terdaftar: {len(projects)}")


def run_gui(projects: list[dict]) -> None:
    try:
        import termuxgui as tg
    except ImportError:
        run_cli(projects)
        return

    with tg.Connection() as connection:
        activity = tg.Activity(connection)
        root = tg.LinearLayout(activity)
        title = tg.TextView(activity, "WORKSPACE HUB", root)
        title.settextsize(26)
        subtitle = tg.TextView(activity, "Satu pintu untuk semua project", root)
        buttons: list[tuple[object, dict | None, str]] = []

        for project in projects:
            button = tg.Button(activity, project["name"], root)
            buttons.append((button, project, "project"))

        add_button = tg.Button(activity, "Tambah project", root)
        buttons.append((add_button, None, "add"))
        settings_button = tg.Button(activity, "Pengaturan", root)
        buttons.append((settings_button, None, "settings"))
        status = tg.TextView(activity, "Pilih project untuk mulai.", root)

        for event in connection.events():
            if event.type == tg.Event.click:
                selected = next(
                    (entry for entry in buttons if event.value.get("id") == entry[0].id),
                    None,
                )
                if selected is None:
                    continue
                _, project, action = selected
                if action == "project" and project is not None:
                    if require_github_login():
                        activity.finish()
                        launch_project_after_login(project)
                        break
                    status.settext("Login GitHub wajib. Selesaikan login lalu klik project lagi.")
                if action == "add":
                    status.settext(
                        "Tambah project: daftarkan project di "
                        + str(REGISTRY)
                        + ". Pengelola project interaktif akan ditambahkan."
                    )
                elif action == "settings":
                    status.settext(
                        f"{len(projects)} project aktif. Konfigurasi: {CONFIG_DIR}"
                    )
            elif event.type == tg.Event.destroy:
                if event.value.get("finishing"):
                    break


def main() -> None:
    projects = load_projects()
    try:
        run_gui(projects)
    except (RuntimeError, OSError) as exc:
        print(f"GUI tidak tersedia ({exc}); memakai menu terminal.")
        run_cli(projects)


if __name__ == "__main__":
    main()
