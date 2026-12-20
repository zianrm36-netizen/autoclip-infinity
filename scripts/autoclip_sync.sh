#!/data/data/com.termux/files/usr/bin/bash

LOCAL="$HOME/storage/shared/AUTOCLIP"
REMOTE="gdrive:AUTOCLIP_INFINITY"

echo "=== AUTOCLIP INFINITY CLOUD SYNC ==="

echo "[1/2] Upload INPUT..."
rclone copy "$LOCAL/INPUT" "$REMOTE/INPUT" -P || exit 1

echo "[2/2] Download OUTPUT..."
rclone copy "$REMOTE/OUTPUT" "$LOCAL/OUTPUT" -P || exit 1

echo "=== SYNC COMPLETED ==="
