# AUTOCLIP INFINITY — Panduan Termux Satu Link

Panduan ini untuk menyiapkan Termux dari awal, menghubungkan GitHub CLI, dan masuk ke Codespaces AUTOCLIP INFINITY. Simpan halaman ini sebagai satu-satunya panduan utama.

> **Arsitektur:** Termux hanya menjadi remote control/SSH. Pemrosesan video tetap berjalan di cloud. Jangan memasang Python, FFmpeg, rclone, Ubuntu, atau service latar di HP untuk alur ini.

## 1. Persiapan

- Gunakan aplikasi Termux resmi: https://github.com/termux/termux-app
- Buka Termux dan tunggu prompt terminal muncul.
- Jika Termux baru dipasang atau datanya baru dihapus, lanjutkan ke langkah 2.

## 2. Unduh installer resmi proyek

Salin-tempel perintah berikut satu per satu:

```bash
pkg update -y
pkg install curl -y
```

Unduh installer dari commit yang sudah diverifikasi:

```bash
curl -fsSLo "$HOME/autoclip-install.sh" "https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/46bba748f0c8d0f17dec0827e768eed6f3a75e74/scripts/termux/install.sh"
```

Periksa isi file sebelum menjalankannya:

```bash
sed -n '1,240p' "$HOME/autoclip-install.sh"
```

Jika isi file sesuai dengan installer proyek, jalankan:

```bash
bash "$HOME/autoclip-install.sh"
```

Installer memasang GitHub CLI, OpenSSH, dan Git; memeriksa login GitHub; lalu membuat perintah `autoclip`. Jika browser meminta autentikasi, ikuti instruksi GitHub. **Jangan pernah mengirim token, password, atau kode autentikasi ke siapa pun.**

## 3. Beri izin Codespaces (wajib untuk perintah autoclip)

Setelah installer selesai, jalankan:

```bash
gh auth refresh -h github.com -s codespace
```

Selesaikan persetujuan izin di browser/halaman GitHub yang dibuka. Ini menambahkan scope Codespaces ke login GitHub CLI yang sudah ada; tidak membuat Codespace dan tidak menjalankan job video.

Verifikasi login:

```bash
gh auth status
```

Pastikan status autentikasi berhasil. Jangan menampilkan atau membagikan token.

## 4. Hubungkan ke Codespaces

Jalankan:

```bash
autoclip
```

Perilakunya:
- Jika ada satu Codespace untuk repo ini, perintah akan mencoba SSH ke sana.
- Jika ada beberapa, GitHub CLI akan meminta lu memilih.
- Jika belum ada, perintah memberi tahu bahwa Codespace perlu dibuat/dibuka manual dari halaman repo GitHub. Installer **tidak** membuat Codespace otomatis agar tidak memicu pemakaian kuota/biaya secara tidak sengaja.

Repo: https://github.com/zianrm36-netizen/autoclip-infinity

Untuk membuat Codespace bila memang diperlukan: buka repo → **Code** → **Codespaces** → buat atau buka Codespace secara manual. Perhatikan pilihan mesin dan kuota yang ditampilkan GitHub. Setelah Codespace siap, kembali ke Termux dan jalankan `autoclip` lagi.

## 5. Saat sudah masuk Codespaces

Termux akan menjadi terminal SSH ke Codespaces. Perintah `autoclip` saat ini hanya konektor SSH; belum menyediakan subperintah seperti `autoclip status`, `autoclip runs`, atau `autoclip job`.

Untuk keluar dari sesi SSH:

```bash
exit
```

Untuk menyambung lagi dari Termux:

```bash
autoclip
```

## 6. Pemecahan masalah

### Pesan: `This API operation needs the "codespace" scope`

Jalankan:

```bash
gh auth refresh -h github.com -s codespace
```

Selesaikan persetujuan GitHub, lalu:

```bash
gh auth status
autoclip
```

### Pesan: `HTTP 404` saat mengambil daftar Codespaces

Periksa dulu apakah pesan juga menyebut scope `codespace`. Jika iya, ikuti solusi scope di atas. Jika tidak, pastikan akun GitHub yang login memiliki akses ke repo `zianrm36-netizen/autoclip-infinity`, koneksi internet aktif, dan repo dapat dibuka di browser.

### Pesan: belum ada Codespace

Itu bukan kegagalan installer. Buat atau buka Codespace secara manual dari halaman repo (langkah 4). Jangan menganggap installer akan membuatnya otomatis.

### Perintah `autoclip` tidak ditemukan

Jalankan ulang installer yang sudah tersimpan:

```bash
bash "$HOME/autoclip-install.sh"
```

Jika file installernya tidak ada, ulangi langkah 2 untuk mengunduhnya.

### Login GitHub bermasalah

Jalankan:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh auth refresh -h github.com -s codespace
gh auth status
```

Ikuti alur browser resmi GitHub. Jangan menempelkan token ke terminal yang dibagikan, chat, atau screenshot publik.

## 7. Reset atau pasang ulang Termux

Menghapus data Termux menghapus file lokal, paket, konfigurasi, SSH key, dan sesi login di HP. Hal itu **tidak** menghapus repo GitHub atau file Google Drive.

Setelah data Termux dihapus, ulangi panduan ini dari langkah 2. Jangan hapus data Termux jika masih ada file lokal atau SSH key yang belum dicadangkan.

## 8. Batasan dan keamanan

- Tidak ada pemrosesan video di HP.
- Tidak ada sinkronisasi latar otomatis.
- Tidak ada pembuatan Codespace otomatis.
- Tidak ada deployment Worker, perubahan Cloudflare, migrasi database, atau perubahan Google Drive dari installer.
- Jangan pernah membagikan password, token GitHub, private SSH key, atau kode autentikasi.
- Codespaces menggunakan kuota/usage GitHub. Periksa estimasi dan batas akun sebelum membuat atau menyalakan Codespace.

**Jika terjadi error yang tidak tercakup di sini:** salin teks error yang sudah disensor dari token, email pribadi, URL bertanda tangan, dan data sensitif. Jangan kirim kredensial.
