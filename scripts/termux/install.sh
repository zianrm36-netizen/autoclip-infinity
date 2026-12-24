#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

readonly REPO="zianrm36-netizen/autoclip-infinity"
readonly INSTALL_PATH="${PREFIX:-/data/data/com.termux/files/usr}/bin/autoclip"

fail() {
  printf 'AUTOCLIP installer: %s\n' "$*" >&2
  exit 1
}

# Refuse to run outside Termux. The installer intentionally does not configure
# Ubuntu, local Python, rclone, Cloudflare, or any background process.
command -v pkg >/dev/null 2>&1 || fail "Jalankan installer ini dari aplikasi Termux resmi."
[ -n "${PREFIX:-}" ] || fail "Variabel PREFIX tidak ditemukan. Ini bukan sesi Termux yang valid."
[ -d "$PREFIX/bin" ] || fail "Direktori Termux PREFIX/bin tidak ditemukan."

printf '\n== AUTOCLIP INFINITY — Termux Bootstrap ==\n'
printf 'Repo: %s\n' "$REPO"
printf 'Tujuan: GitHub CLI + SSH ke Codespaces. Tidak memasang engine lokal.\n\n'

printf '[1/4] Memperbarui daftar paket Termux...\n'
pkg update -y

printf '\n[2/4] Memasang GitHub CLI dan SSH...\n'
pkg install -y gh openssh git

command -v gh >/dev/null 2>&1 || fail "GitHub CLI (gh) belum terpasang."
command -v ssh >/dev/null 2>&1 || fail "OpenSSH belum terpasang."

printf '\n[3/4] Memeriksa login GitHub...\n'
if ! gh auth status --hostname github.com >/dev/null 2>&1; then
  printf 'Browser/device login GitHub akan dibuka. Ikuti instruksi di layar.\n'
  gh auth login --hostname github.com --git-protocol https --web
fi

gh auth status --hostname github.com >/dev/null 2>&1 || fail "Login GitHub belum terverifikasi."

printf '\n[4/4] Memasang perintah autoclip...\n'
mkdir -p "$(dirname "$INSTALL_PATH")"

if [ -e "$INSTALL_PATH" ] && ! grep -q 'AUTOCLIP_TERMUX_BOOTSTRAP' "$INSTALL_PATH"; then
  fail "$INSTALL_PATH sudah ada dan bukan milik installer ini. Tidak ditimpa."
fi

cat > "$INSTALL_PATH" <<'AUTCLIP_EOF'
#!/data/data/com.termux/files/usr/bin/bash
# AUTOCLIP_TERMUX_BOOTSTRAP
set -euo pipefail

readonly REPO="zianrm36-netizen/autoclip-infinity"

if ! command -v gh >/dev/null 2>&1; then
  printf 'GitHub CLI belum ada. Jalankan ulang installer AUTOCLIP.\n' >&2
  exit 1
fi

if ! gh auth status --hostname github.com >/dev/null 2>&1; then
  printf 'Login GitHub diperlukan. Menjalankan gh auth login...\n'
  gh auth login --hostname github.com --git-protocol https --web
fi

names="$(gh codespace list --repo "$REPO" --json name --jq '.[].name')" || {
  printf 'Gagal membaca daftar Codespaces. Periksa koneksi dan akses GitHub.\n' >&2
  exit 1
}

if [ -z "$names" ]; then
  printf 'Belum ada Codespace untuk %s.\n' "$REPO"
  printf 'Buat atau buka Codespace dari halaman GitHub repo terlebih dahulu.\n'
  printf 'Installer tidak membuat Codespace otomatis agar tidak memicu penggunaan kuota.\n'
  exit 1
fi

mapfile -t codespaces <<< "$names"

if [ "${#codespaces[@]}" -eq 1 ]; then
  printf 'Menghubungkan ke AUTOCLIP INFINITY...\n'
  exec gh codespace ssh --codespace "${codespaces[0]}"
fi

printf 'Ada beberapa Codespace untuk repo ini. Pilih salah satu di prompt GitHub CLI.\n'
exec gh codespace ssh --repo "$REPO"
AUTCLIP_EOF

chmod 700 "$INSTALL_PATH"

printf '\nSelesai! Perintah tersedia: autoclip\n'
printf 'Jalankan: autoclip\n'
printf 'Catatan: autoclip saat ini hanya membuka terminal Codespaces; belum ada subcommand status/job.\n'
