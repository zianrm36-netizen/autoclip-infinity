"""Build a locked-down rclone Google Drive config using automatic OAuth refresh.

The long-lived refresh token stays in GitHub Actions Secrets. Each ephemeral
runner exchanges it for a short-lived access token automatically; rclone can
continue refreshing that token during a long-running job. No token is logged.
"""
from __future__ import annotations

import configparser
import json
import os
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

AUTOCLIP_ROOT_FOLDER_ID = "1kpLTiZm7e60aoBs-sFRKKup6WKjcwsz8"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
CONFIG_PATH = Path.home() / ".config" / "rclone" / "rclone.conf"


def exchange_refresh_token(
    refresh_token: str, client_id: str, client_secret: str
) -> dict[str, object]:
    """Exchange the stored refresh token for a real short-lived access token."""
    values = {
        "RCLONE_REFRESH_TOKEN": refresh_token,
        "RCLONE_CONFIG_ID": client_id,
        "RCLONE_CONFIG_SECRET": client_secret,
    }
    missing = [name for name, value in values.items() if not value or not value.strip()]
    if missing:
        raise ValueError("Missing required Google Drive secrets: " + ", ".join(missing))

    body = urlencode(
        {
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "refresh_token": refresh_token.strip(),
            "grant_type": "refresh_token",
        }
    ).encode("ascii")
    request = Request(
        GOOGLE_TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        # Never include the response body: it is external and may contain details
        # that should not be copied into workflow logs.
        raise RuntimeError(
            f"Google OAuth refresh failed (HTTP {exc.code}); check the stored "
            "refresh token and OAuth client configuration."
        ) from None
    except URLError:
        raise RuntimeError("Google OAuth refresh request could not reach Google.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Google OAuth refresh returned an invalid response.") from None

    access_token = payload.get("access_token") if isinstance(payload, dict) else None
    expires_in = payload.get("expires_in") if isinstance(payload, dict) else None
    token_type = payload.get("token_type", "Bearer") if isinstance(payload, dict) else "Bearer"
    if (
        not isinstance(access_token, str)
        or not access_token.strip()
        or isinstance(expires_in, bool)
        or not isinstance(expires_in, int)
        or expires_in <= 0
    ):
        raise RuntimeError("Google OAuth refresh response is missing a valid access token lifetime.")

    expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    return {
        "access_token": access_token,
        "token_type": token_type,
        "refresh_token": refresh_token.strip(),
        "expiry": expiry.isoformat().replace("+00:00", "Z"),
    }


def build_config(
    refresh_token: str,
    client_id: str,
    client_secret: str,
    token: dict[str, object],
) -> str:
    """Build the rclone config from validated OAuth credentials."""
    if not token.get("access_token") or not token.get("refresh_token") or not token.get("expiry"):
        raise ValueError("A complete Google OAuth token response is required.")

    parser = configparser.ConfigParser(interpolation=None)
    parser["gdrive"] = {
        "type": "drive",
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
        "scope": "drive",
        "root_folder_id": AUTOCLIP_ROOT_FOLDER_ID,
        "token": json.dumps(token, separators=(",", ":")),
    }
    output = StringIO()
    parser.write(output)
    return output.getvalue()


def main() -> int:
    refresh_token = os.environ.get("RCLONE_REFRESH_TOKEN", "")
    client_id = os.environ.get("RCLONE_CONFIG_ID", "")
    client_secret = os.environ.get("RCLONE_CONFIG_SECRET", "")
    token = exchange_refresh_token(refresh_token, client_id, client_secret)
    content = build_config(refresh_token, client_id, client_secret, token)

    CONFIG_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG_PATH.parent.chmod(0o700)
    CONFIG_PATH.write_text(content, encoding="utf-8")
    CONFIG_PATH.chmod(0o600)
    print("RCLONE_CONFIG_CREATED: dedicated AUTOCLIP Google Drive remote configured.")
    print("GOOGLE_OAUTH_REFRESH_SUCCESS: short-lived access token acquired automatically.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
