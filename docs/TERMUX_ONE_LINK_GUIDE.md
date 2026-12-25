# WORKSPACE HUB — Panduan Instalasi Termux Satu Link

Workspace Hub adalah satu pintu masuk untuk semua project di HP. Perintah hariannya hanya `workspace`. Setiap project akan memiliki interface/panel sendiri. Untuk tahap ini, yang dipasang dan difokuskan adalah panel AUTOCLIP INFINITY.

## Instalasi pertama

1. Pasang dan buka Termux resmi: https://github.com/termux/termux-app
2. Pastikan aplikasi Termux:GUI Android terpasang untuk tampilan GUI. Jika belum, instal plugin Android Termux:GUI secara manual dan berikan izin yang diminta. Installer tidak dapat memasang APK Android tanpa persetujuan pengguna.
3. Jalankan satu blok perintah berikut di Termux:

```bash
pkg update -y && pkg install curl -y && curl -fsSLo "$HOME/workspace-install.sh" "https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/74083b6bc0d1b1f0d986960197c54804d2400f31/scripts/termux/install.sh" && bash "$HOME/workspace-install.sh"
```

Installer akan:
- Memasang GitHub CLI, Git, OpenSSH, Python, dan kebutuhan GUI Python.
- Meminta login GitHub melalui browser hanya jika belum ada sesi login yang valid.
- Memverifikasi login dan menyimpan sesi melalui GitHub CLI.
- Memasang perintah `workspace`.
- Mendaftarkan AUTOCLIP INFINITY sebagai project pertama.
- Memasang panel AUTOCLIP secara terpisah di folder module miliknya.

Jangan pernah mengirim token, password, atau kode autentikasi kepada siapa pun.

## Pemakaian sehari-hari

Setelah instalasi selesai, cukup jalankan:

```bash
workspace
```

Workspace Hub menampilkan daftar project. Pilih AUTOCLIP INFINITY untuk membuka panel khusus AUTOCLIP. Di panel AUTOCLIP, `DRIVE` hanya membaca riwayat workflow preflight dan membuka halaman workflow; tombol itu tidak menjalankan workflow. `ACTIONS` membuka daftar workflow GitHub. Interface project lain nantinya tidak akan dicampur ke panel ini. Login GitHub tidak diminta setiap kali membuka Workspace Hub atau memilih project; autentikasi hanya diulang jika sesi GitHub dicabut atau tidak lagi valid.

## Catatan penting

- Termux berfungsi sebagai remote control, bukan mesin pemrosesan video.
- Video tetap diproses di cloud melalui workflow yang sudah mendapat persetujuan.
- Installer tidak menjalankan render, upload Google Drive, deployment, atau job cloud.
- Workflow Drive preflight di branch staging dirancang untuk inventaris read-only folder INPUT; workflow harus tersedia di default branch sebelum tombol Run workflow GitHub dapat digunakan. Workflow dibatasi agar job hanya berjalan dari `cloud-agent-integration-staging`.
- Jika plugin Termux:GUI Android tidak tersedia, launcher tetap menyediakan menu terminal.
- Kredensial login disimpan oleh GitHub CLI di lingkungan Termux. Jangan membagikan token atau folder konfigurasi autentikasi.
- Menghapus data Termux akan menghapus paket dan sesi login lokal. Setelah reset, jalankan kembali instalasi pertama.

Repo: https://github.com/zianrm36-netizen/autoclip-infinity
