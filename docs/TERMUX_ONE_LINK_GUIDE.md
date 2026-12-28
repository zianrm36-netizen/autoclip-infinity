# WORKSPACE HUB — Panduan Instalasi Termux Satu Link

Workspace Hub adalah satu pintu masuk untuk semua project di HP. Setelah instalasi, penggunaan sehari-hari cukup menjalankan `workspace`. Setiap project tetap terpisah; AUTOCLIP INFINITY adalah project pertama.

## Instalasi pertama atau update

1. Pasang dan buka Termux resmi: https://github.com/termux/termux-app
2. Termux:GUI bersifat opsional. Jika plugin belum terpasang, launcher tetap menyediakan menu terminal.
3. Jalankan satu blok berikut di Termux:

```bash
pkg update -y && pkg install curl -y && curl -fsSLo "$HOME/workspace-install.sh" "https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/b6477ca25f30c6e90ed7fe2a21cc783cfa908160/scripts/termux/install.sh" && bash "$HOME/workspace-install.sh"
```

Installer memasang GitHub CLI, Git, OpenSSH, Python, GnuPG, kebutuhan GUI, dan perintah `workspace`. Installer membuat keypair GPG di perangkat dan menyimpan hanya public key sebagai repository variable `AUTOCLIP_CLIENT_PUBLIC_KEY_B64`; private key tetap lokal di Termux. Login browser hanya diminta jika sesi GitHub belum valid. Installer tidak menjalankan pemrosesan video, upload Drive, deployment, atau job cloud.

Untuk memperbarui instalasi yang sudah ada, jalankan blok yang sama. Tidak perlu copy-paste kode project secara manual.

## Pemakaian sehari-hari

Jalankan:

```bash
workspace
```

Pilih **AUTOCLIP INFINITY**. Halaman project menyediakan AI Producer Chat, pemeriksaan Drive, audit render, RENDER, dan pengambilan hasil.

### AI Producer Chat

Kirim instruksi seperti ngobrol dengan asisten AI. Blueprint yang sudah divalidasi disimpan lokal dengan izin file terbatas dan dapat dilampirkan saat RENDER.

AI Router memakai provider gratis yang dikonfigurasi di GitHub Secrets (Groq, Gemini, OpenRouter free route, dan Z.AI). Retry dibatasi, lalu provider berikutnya dicoba. Tidak ada fallback berbayar yang diaktifkan otomatis.

Chat mengirim konteks ke GitHub Actions dan provider AI. Jangan masukkan password, token, API key, atau informasi rahasia yang tidak diperlukan.

### Keamanan repo Public

Repo tetap **Public**, tetapi inventory Drive, respons AI Producer, dan hasil render tidak diunggah sebagai file terbuka.

- GnuPG membuat kunci enkripsi lokal di `~/.config/autoclip-infinity/gpg`.
- Private key tetap di Termux; hanya public key yang dikirim ke GitHub Actions.
- Artifact berisi ciphertext dan hanya bisa dibuka dengan private key perangkat.
- Log publik tidak menampilkan nama sumber, transcript, brief, atau detail engine.
- Jangan menghapus data Termux sebelum membuat backup aman keyring; tanpa private key, artifact terenkripsi lama tidak bisa dipulihkan.

Detail teknis: [Secure Public Repo Workflows](SECURE_PUBLIC_REPO_WORKFLOWS.md).

### Kontrol project

- **PROJECT** — membuka repository.
- **DRIVE ↻** — meminta inventaris Drive INPUT saja secara read-only; OUTPUT tidak diinventarisasi. Hasil inventaris dienkripsi untuk perangkat.
- **STATUS** — ringkasan autentikasi, workflow terbaru, dan inventaris Drive.
- **HASIL** — mengunduh artifact render terakhir, mendekripsinya di perangkat, lalu menyimpan MP4 dan laporan.
- **AUDIT RENDER** — memeriksa kontrak workflow dan consent sebelum dispatch.
- **RENDER** — menjalankan pipeline cloud setelah sumber dipilih dan persetujuan processing diberikan.

Jika izin storage Android tersedia, hasil disimpan di `Movies/AUTOCLIP_INFINITY`. Jika tidak, hasil disimpan di `~/.local/share/autoclip-infinity/outputs` dalam sandbox Termux.

Persetujuan pemrosesan video dan upload Drive tetap terpisah. `confirm_drive_upload` tetap false secara default. Hasil dapat diunduh ke HP tanpa menulis ke Google Drive.

### Brief campaign

Brief yang dipilih dari Drive INPUT mendukung `.txt`, `.md`, `.pdf`, `.png`, `.jpg`, `.jpeg`, dan `.webp` melalui ekstraksi teks/OCR. AI Producer Chat menerima brief teks; file brief dapat dipilih terpisah saat RENDER.

Aturan teks seperti frasa wajib, larangan klaim, CTA, hashtag, platform, dan durasi diperiksa secara deterministik. Visual requirements wajib melewati post-render AI QC dengan bukti yang harus cocok dengan deskripsi frame sampel. Jika bukti tidak tersedia atau tidak pasti, hasil tidak dinyatakan QC PASS dan tidak eligible untuk upload.

## Batasan dan status deployment

- Termux hanya menjadi remote control; video diproses di GitHub Actions, bukan di HP.
- Google Drive tetap memakai root `AUTOCLIP_INFINITY`; akses inventaris dibatasi ke `INPUT` read-only. Upload ke `OUTPUT` hanya dapat terjadi bila persetujuan terpisah diberikan pada workflow yang mendukungnya.
- Tidak menggunakan Cloudflare Worker/D1 atau dashboard web.
- Installer dan panel Termux saat ini menargetkan branch `cloud-agent-integration-staging`.
- Relay pemrosesan staging berjalan hanya dari commit pemicu pada branch staging dan hanya bila actor adalah pemilik repo. Relay memvalidasi public key perangkat sebelum memicu FULL PIPELINE dengan `confirm_processing=true` dan `confirm_drive_upload=false`.
- Tidak ada production merge/deployment atau Google Drive OUTPUT write otomatis.

Repo: https://github.com/zianrm36-netizen/autoclip-infinity
