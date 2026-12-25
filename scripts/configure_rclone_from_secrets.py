"""Build a locked-down rclone Google Drive config from split GitHub secrets.

The refresh token is never printed or written to workflow logs. The generated
config is scoped to the dedicated AUTOCLIP_INFINITY Drive folder.
"""
from __future__ import annotations

import configparser
import json
import os
from pathlib import Path

AUTOCLIP_ROOT_FOLDER_ID = "1kpLTiZm7e60aoBs-sFRKKup6WKjcwsz8"
CONFIG_PATH = Path.home() / ".config" / "rclone" / "rclone.conf"


def build_config(refresh_token: str, client_id: str, client_secret: str) -> str:
    values = {
        "RCLONE_REFRESH_TOKEN": refresh_token,
        "RCLONE_CONFIG_ID": client_id,
        "RCLONE_CONFIG_SECRET": client_secret,
    }
    if any(not value or not value.strip() for value in values.values()):
        missing = [name for name, value in values.items() if not value or not value.strip()]
        raise ValueError("Missing required Google Drive secrets: " + ", ".join(missing))

    parser = configparser.ConfigParser(interpolation=None)
    parser["gdrive"] = {
        "type": "drive",
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
        "scope": "drive",
        "root_folder_id": AUTOCLIP_ROOT_FOLDER_ID,
        # rclone's OAuth token handling requires a non-empty access_token
        # before it will attempt refresh. This deliberately expired placeholder
        # is never sent to Google: the past expiry forces refresh first.
        "token": json.dumps(
            {
                "access_token": "EXPIRED_TEST_TOKEN",
                "token_type": "Bearer",
                "refresh_token": refresh_token.strip(),
                "expiry": "2000-01-01T00:00:00Z",
            },
            separators=(",", ":"),
        ),
    }
    from io import StringIO

    output = StringIO()
    parser.write(output)
    return output.getvalue()


def main() -> int:
    content = build_config(
        os.environ.get("RCLONE_REFRESH_TOKEN", ""),
        os.environ.get("RCLONE_CONFIG_ID", ""),
        os.environ.get("RCLONE_CONFIG_SECRET", ""),
    )
    CONFIG_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG_PATH.parent.chmod(0o700)
    CONFIG_PATH.write_text(content, encoding="utf-8")
    CONFIG_PATH.chmod(0o600)
    print("RCLONE_CONFIG_CREATED: dedicated AUTOCLIP Google Drive remote configured.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
