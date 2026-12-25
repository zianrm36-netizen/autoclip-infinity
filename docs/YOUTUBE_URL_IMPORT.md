# YouTube URL → Google Drive INPUT (staging)

This workflow imports **one authorized YouTube video** into the dedicated Google Drive `INPUT` folder. It does not start the clipping pipeline.

## Safety and eligibility

- Use only videos you own or have explicit permission to download and process. The operator must affirm this at dispatch.
- This workflow does not bypass DRM, private/member-only access, paywalls, login restrictions, or other access controls. If yt-dlp cannot access the video normally, the import fails.
- Only HTTPS URLs on `youtube.com`, `www.youtube.com`, `m.youtube.com`, or `youtu.be` are accepted.
- Playlists, live/upcoming streams, and videos outside 30–120 minutes are rejected.
- Maximum downloaded file size is 8 GiB.
- A matching filename already in Drive INPUT causes a fail-closed refusal; existing files are never overwritten.
- Google Drive credentials are read from the existing `RCLONE_CONFIG_CONTENT` GitHub Actions secret. No secret is added or changed by this feature.

## Run it

1. Open the repository's **Actions** tab.
2. Select **AUTOCLIP YOUTUBE URL TO DRIVE INPUT**.
3. Choose branch `cloud-agent-integration-staging`.
4. Enter one exact YouTube video URL and a unique import ID.
5. Set all three confirmations to true only after reviewing the source and destination:
   - `confirm_import`: approve metadata inspection and downloading.
   - `confirm_rights`: affirm ownership or permission to download/process.
   - `confirm_drive_upload`: approve writing the downloaded file into Drive INPUT.
6. Run the workflow and inspect its summary. A successful run verifies the uploaded file in `gdrive:INPUT`.

If any confirmation is false, or the workflow is dispatched from a branch other than staging, the job is skipped.

## After import

The video will be available in `gdrive:INPUT`. The full pipeline is **not** triggered automatically. Starting HARP/Whisper/rendering remains a separate action requiring its own explicit processing confirmation.

## Known limitations

- Publicly accessible video only; no cookies or account session are configured.
- Requires a GitHub-hosted runner with sufficient available disk and time.
- yt-dlp and YouTube availability/format changes can cause a download to fail. The workflow fails rather than choosing a different video.
- This staging workflow has not been dispatched against a real video yet.

## GitHub dispatch constraint

GitHub only accepts `workflow_dispatch` events for a workflow file that exists on the repository's **default branch**. This PR targets staging only, so the workflow is intentionally not dispatchable yet while it exists only on this feature branch. Do not merge it into `main` merely to expose the Run workflow button. A separate, explicitly approved staging-safe activation design is required before a real import can be run.
