# WORKSPACE HUB — Panduan Instalasi Termux Satu Link

Workspace Hub adalah satu pintu masuk untuk semua project di HP. Perintah hariannya hanya `workspace`. Setiap project memiliki interface/panel sendiri; AUTOCLIP INFINITY adalah project pertama.

## Instalasi pertama

1. Pasang dan buka Termux resmi: https://github.com/termux/termux-app
2. Pasang aplikasi Android Termux:GUI dari sumber resmi proyek/F-Droid dan buka setidaknya sekali. Jika plugin belum terpasang, launcher masih menyediakan fallback terminal.
3. Jalankan satu blok berikut di Termux:

```bash
pkg update -y && pkg install curl -y && curl -fsSLo "$HOME/workspace-install.sh" "https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/fa181e3dfec5e5121b116acf182d52c80606bfcd/scripts/termux/install.sh" && bash "$HOME/workspace-install.sh"
```

Installer akan memasang GitHub CLI, Git, OpenSSH, Python, kebutuhan GUI, memeriksa login GitHub, dan memasang perintah `workspace`. Login browser hanya diminta jika sesi GitHub belum valid. AUTOCLIP panel dan Workspace Hub dipasang terpisah agar project lain nantinya tidak bercampur.

Jangan pernah mengirim token, password, atau kode autentikasi kepada siapa pun.

## Pemakaian sehari-hari

Cukup jalankan:

```bash
workspace
```

Pilih **AUTOCLIP INFINITY**. Halaman pertama project adalah **AI Producer Chat**. Lu bisa mengetik instruksi seperti ngobrol dengan asisten AI. Riwayat chat disimpan lokal di Termux dengan izin file owner-only.

AI Producer Chat menggunakan AI Router melalui GitHub Actions. Provider yang digunakan dibatasi pada provider gratis yang sudah dikonfigurasi sebagai GitHub Secrets (Groq, Gemini, OpenRouter free route). Jika provider tidak tersedia atau kuota gratis habis, sistem berhenti dengan pesan aman; tidak ada fallback berbayar. Workflow chat harus sudah tersedia di default branch agar tombol chat dapat memanggilnya, tetapi job hanya dijalankan dari branch `cloud-agent-integration-staging`.

Untuk memberi AI Producer data performa kreator, kirim pesan terbaru dengan format `/performance {JSON}`. JSON harus berisi array `clips` sesuai skema [Phase 6](AI_PRODUCER_STUDIO_PHASE_6.md); analyzer akan menolak data tidak valid dan hanya mengirim ringkasan agregat ke AI. Contoh lengkap dan batasan tersedia di [Phase 7](AI_PRODUCER_STUDIO_PHASE_7.md).

**Jangan masukkan password, token, API key, atau informasi rahasia ke percakapan.** Prompt dan konteks chat dikirim ke GitHub Actions lalu ke provider AI yang dipilih.

## Kontrol project yang tetap tersedia

- **PROJECT** — membuka repository.
- **DRIVE ↻** — menjalankan pemeriksaan inventaris Drive read-only untuk INPUT dan OUTPUT.
- **STATUS** — ringkasan autentikasi GitHub, workflow terbaru, dan status inventaris Drive yang tersimpan.
- **ACTIONS** — membuka riwayat GitHub Actions.
- **AUDIT RENDER** — audit kontrak keamanan secara read-only.
- **RENDER** — tetap terkunci sampai sumber dan persetujuan processing ditetapkan.

Persetujuan pemrosesan video dan upload Drive tetap terpisah. Chat tidak menjalankan render, upload, queue claim, deployment, atau perubahan repository.

## Batasan arsitektur

- Termux hanya menjadi remote control dan antarmuka chat; video tidak diproses di HP.
- GitHub Actions tetap menjadi mesin eksekusi cloud.
- Google Drive tetap menggunakan root `AUTOCLIP_INFINITY/INPUT` dan `OUTPUT`.
- Tidak menggunakan Codespaces atau Cloudflare.
- Installer tidak menjalankan render, upload, deployment, atau job cloud.
- Jika plugin Termux:GUI tidak tersedia, `workspace` tetap bisa dibuka melalui menu terminal dan chat terminal.
- Login GitHub dikelola oleh GitHub CLI. Jangan membagikan folder konfigurasi autentikasi.
- Menghapus data Termux menghapus paket dan sesi login lokal; setelah reset, ulangi instalasi pertama.

Repo: https://github.com/zianrm36-netizen/autoclip-infinity


## Public trend research

Send `/public-trends` as the newest AI Producer chat message to fetch public Google Trends Indonesia search-interest signals and receive official TikTok Creative Center research links. No TikTok scraping or account login is used. Search interest is not video performance.
