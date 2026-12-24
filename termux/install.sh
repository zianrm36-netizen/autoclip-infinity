#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
# Install from the reviewed feature branch until PR #57 is merged.
REPO="https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/feature/termux-ai-terminal-20261224"
APP_DIR="$HOME/.local/share/autoclip"
BIN_DIR="${PREFIX:-/data/data/com.termux/files/usr}/bin"
command -v python >/dev/null 2>&1 || { echo "Jalankan: pkg install python"; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "Jalankan: pkg install curl"; exit 1; }
mkdir -p "$APP_DIR" "$BIN_DIR"
curl --fail --silent --show-error --location "$REPO/termux/autoclip.py" -o "$APP_DIR/autoclip.py"
chmod 700 "$APP_DIR/autoclip.py"
cat > "$BIN_DIR/autoclip" <<'LAUNCHER'
#!/data/data/com.termux/files/usr/bin/bash
exec python "$HOME/.local/share/autoclip/autoclip.py" "$@"
LAUNCHER
chmod 700 "$BIN_DIR/autoclip"
echo "AUTOCLIP terminal client terpasang. Ketik: autoclip"
