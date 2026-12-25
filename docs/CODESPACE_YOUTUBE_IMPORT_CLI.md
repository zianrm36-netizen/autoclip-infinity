# Codespaces YouTube URL import CLI

Use the existing AUTOCLIP CLI from the Codespace as a remote controller. The Codespace does **not** download or transcode the video; it dispatches the guarded GitHub Actions launcher on `main`. The GitHub-hosted runner performs metadata inspection, download, FFprobe validation, and Drive INPUT upload.

## Usage

From the repository root in the Codespace:

```bash
python scripts/autoclip_cli.py import-url "https://www.youtube.com/watch?v=VIDEO_ID"
```

An optional unique ID can be supplied:

```bash
python scripts/autoclip_cli.py import-url "https://youtu.be/VIDEO_ID" --import-id YT-20261225-001
```

The command asks three separate questions. All three must be answered `y`:

1. Approve metadata inspection and downloading.
2. Confirm that you own the video or have permission to download and process it.
3. Approve uploading the file to Google Drive `AUTOCLIP_INFINITY/INPUT`.

Any other answer, EOF, or interruption cancels before dispatch. The CLI accepts only HTTPS URLs from YouTube hostnames; the workflow performs the authoritative metadata, duration, size, stream, and collision checks.

## Authentication and execution

- Sign in to GitHub CLI inside the Codespace first: `gh auth login`.
- The CLI obtains the saved token using `gh auth token`; it does not ask for a personal access token in chat or write credentials to the repository.
- The token must have permission to dispatch repository workflows (GitHub's `workflow` scope for classic OAuth tokens, or equivalent fine-grained Actions permission).
- The CLI is locked to `zianrm36-netizen/autoclip-infinity` and dispatches `youtube-url-import-launcher.yml` on `main`.
- Download and Drive write use the existing `RCLONE_CONFIG_CONTENT` secret inside the reusable workflow. The Codespace itself does not read or modify Drive.
- This import command does not start HARP, Whisper, FFmpeg clipping, or the full pipeline. Those remain separate actions with separate approval.

## Safety boundaries

Use only videos you own or are explicitly authorized to download and process. No private/member-only access, cookies, DRM bypass, or playlist import is supported. The workflow currently accepts one video between 30 and 120 minutes, up to 8 GiB, and refuses an exact filename collision in Drive INPUT.
