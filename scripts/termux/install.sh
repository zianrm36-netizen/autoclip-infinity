#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

readonly REPO="zianrm36-netizen/autoclip-infinity"
readonly HUB_DIR="$HOME/.local/share/workspace-hub"
readonly HUB_SCRIPT="$HUB_DIR/workspace_hub.py"
readonly AUTOCLIP_DIR="$HUB_DIR/projects/autoclip"
readonly AUTOCLIP_PANEL="$AUTOCLIP_DIR/main.py"
readonly AUTOCLIP_TRANSFER="$AUTOCLIP_DIR/secure_transfer.py"
readonly INSTALL_PATH="${PREFIX:-/data/data/com.termux/files/usr}/bin/workspace"
readonly HUB_SOURCE_COMMIT="ce31772c9d98ec3ab0310b374776266f67e65a65"

fail() {
  printf 'Workspace Hub installer: %s\n' "$*" >&2
  exit 1
}

command -v pkg >/dev/null 2>&1 || fail "Jalankan installer dari aplikasi Termux."
[ -n "${PREFIX:-}" ] && [ -d "$PREFIX/bin" ] || fail "Lingkungan Termux tidak valid."

printf '\n== WORKSPACE HUB — First-time setup ==\n'
printf 'Satu launcher untuk AUTOCLIP INFINITY dan project berikutnya.\n\n'

printf '[1/5] Memperbarui paket Termux...\n'
pkg update -y

printf '\n[2/5] Memasang kebutuhan dasar...\n'
pkg install -y gh git openssh python python-pip curl termux-api gnupg

command -v gh >/dev/null 2>&1 || fail "GitHub CLI gagal dipasang."
command -v python >/dev/null 2>&1 || fail "Python gagal dipasang."
printf "Python aktif setelah update Termux: %s\n" "$(python --version 2>&1)"

printf '\n[3/5] Memastikan login GitHub (hanya saat setup)...\n'
if ! gh auth status --hostname github.com >/dev/null 2>&1; then
  printf 'Login GitHub pertama kali akan dibuka melalui browser.\n'
  gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
fi

gh auth status --hostname github.com >/dev/null 2>&1 || fail "Login GitHub belum berhasil diverifikasi."
printf 'Login GitHub terverifikasi dan disimpan oleh GitHub CLI.\n'

printf '\n[4/5] Menyiapkan GUI Python...\n'
if ! python -c 'import termuxgui' >/dev/null 2>&1; then
  python -m pip install termuxgui || printf "Pemasangan binding GUI gagal; fallback menu terminal tetap tersedia.\n"
fi
if ! python -c 'import termuxgui' >/dev/null 2>&1; then
  printf 'Paket Python Termux:GUI tidak tersedia; Workspace Hub tetap bisa memakai menu terminal.\n'
fi

if command -v pm >/dev/null 2>&1 && ! pm path com.termux.gui >/dev/null 2>&1; then
  printf 'Plugin Android Termux:GUI belum terdeteksi. Instal plugin Android secara manual agar GUI dapat dibuka.\n'
fi

printf '\n[5/5] Memasang Workspace Hub...\n'
mkdir -p "$HUB_DIR" "$AUTOCLIP_DIR" "$PREFIX/bin"
if [ -e "$INSTALL_PATH" ] && ! grep -q 'WORKSPACE_HUB_LAUNCHER' "$INSTALL_PATH"; then
  fail "$INSTALL_PATH sudah ada dan bukan launcher Workspace Hub. Tidak ditimpa."
fi

curl -fsSL "https://raw.githubusercontent.com/$REPO/$HUB_SOURCE_COMMIT/scripts/termux/workspace_hub.py" -o "$HUB_SCRIPT"
curl -fsSL "https://raw.githubusercontent.com/$REPO/$HUB_SOURCE_COMMIT/scripts/termux/projects/autoclip/main.py" -o "$AUTOCLIP_PANEL"
curl -fsSL "https://raw.githubusercontent.com/$REPO/$HUB_SOURCE_COMMIT/scripts/termux/secure_transfer.py" -o "$AUTOCLIP_TRANSFER"
printf '{"source_commit":"%s","installed_at":"%s"}\n' "$HUB_SOURCE_COMMIT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$AUTOCLIP_DIR/version.json"
python -m py_compile "$HUB_SCRIPT" "$AUTOCLIP_PANEL" "$AUTOCLIP_TRANSFER"
printf "Versi AUTOCLIP terpasang: %s\n" "${HUB_SOURCE_COMMIT:0:12}"

cat > "$INSTALL_PATH" <<'WORKSPACE_EOF'
#!/data/data/com.termux/files/usr/bin/bash
# WORKSPACE_HUB_LAUNCHER
set -euo pipefail
exec python "$HOME/.local/share/workspace-hub/workspace_hub.py" "$@"
WORKSPACE_EOF
chmod 700 "$INSTALL_PATH"
chmod 600 "$HUB_SCRIPT" "$AUTOCLIP_PANEL" "$AUTOCLIP_TRANSFER"

printf '\nSetup selesai! Jalankan satu perintah ini kapan pun:\n'
printf '  workspace\n\n'
printf 'Login GitHub tidak diminta lagi selama sesi gh tetap valid.\n'
printf 'Jika Termux:GUI Android belum terpasang, menu terminal tetap tersedia; instal APK plugin secara manual untuk GUI.\n'
printf 'AUTOCLIP INFINITY sudah menjadi project pertama dengan panel GUI terpisah.\n'
