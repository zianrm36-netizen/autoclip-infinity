# Termux Bootstrap — AUTOCLIP INFINITY

Status: proposed; use only after this change is reviewed and merged.

## Purpose

Set up a new Android phone as a lightweight remote terminal for the existing AUTOCLIP INFINITY GitHub Codespace. Heavy processing remains in GitHub-hosted cloud infrastructure. The phone does not run Python, FFmpeg, rclone, the clipping engine, or a background sync service.

## Requirements

- Install the official Termux app from the [Termux project](https://github.com/termux/termux-app).
- Sign in to the GitHub account that can access `zianrm36-netizen/autoclip-infinity`.
- Have an existing Codespace for that repository. The installer does not create one automatically, to avoid unexpected Codespaces usage.

## Review before running

After this PR is merged, download the installer, inspect it, then execute it:

```bash
curl -fsSLo "$HOME/autoclip-install.sh" "https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/main/scripts/termux/install.sh"
sed -n '1,240p' "$HOME/autoclip-install.sh"
bash "$HOME/autoclip-install.sh"
```

Do not run a mutable branch URL through `curl | bash`. For a future one-command bootstrap, publish a reviewed immutable release/tag and pin the installer URL to that release.

## What it does

1. Confirms it is running in Termux.
2. Runs `pkg update` and installs `gh`, `openssh`, and `git`.
3. Starts GitHub's browser/device login only if `gh auth status` is not already valid.
4. Installs a small `autoclip` launcher in Termux's `$PREFIX/bin`.
5. Lists Codespaces belonging to this repository and connects to the only one, or opens GitHub CLI's selector if there are several.

The launcher refuses to overwrite an unrelated existing `autoclip` executable. GitHub CLI manages its login token locally in Termux (using an available credential store or its own config fallback); the token is not written into this repository. Never share your Termux home/config files or paste tokens into chat.

## Use

```bash
autoclip
```

If no Codespace is found, create/open one from the repository's GitHub **Code → Codespaces** interface, then retry. The installer does not create, delete, rebuild, or change the machine type of any Codespace.

## Current scope and limitations

- `autoclip` opens the remote Codespaces terminal only.
- Commands such as `autoclip status`, `autoclip runs`, and `autoclip job` are not implemented by this bootstrap.
- No video processing, workflow dispatch, Drive write, queue claim, Worker deployment, D1 migration, or secret change is performed.
- The existing optional desktop CLI and Bridge Agent are untouched.
- No Cloudflare Worker, D1 database, Access configuration, paid API, or payment method is required.

## Uninstall

```bash
rm -f "$PREFIX/bin/autoclip"
```

This removes only the launcher. It does not revoke GitHub authentication or delete/stop the Codespace.
