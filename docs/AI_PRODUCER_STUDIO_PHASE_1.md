# AUTOCLIP AI Studio — Fase 1

Status: implementasi kode dan tes kontrak Fase 1 lulus CI pada 2026-12-26. Penggabungan ke staging dan publikasi workflow ke default branch masih menjadi gate integrasi.

## Tujuan fase

Menjadikan AI Producer Chat sebagai halaman pertama saat pengguna masuk ke project AUTOCLIP dari launcher `workspace`, sambil mempertahankan seluruh enam kontrol project yang sudah ada.

## Yang termasuk dalam fase 1

- Workspace Hub tetap menjadi launcher multi-project.
- AUTOCLIP memiliki panel project terpisah.
- Halaman utama panel adalah chat AI Producer, bukan menu tombol.
- Riwayat percakapan disimpan lokal di Termux dengan izin file owner-only.
- Pesan dikirim melalui GitHub Actions ke AI Router yang sudah ada.
- Provider yang dapat dipanggil dibatasi pada Groq, Gemini, dan OpenRouter free route yang sudah dikonfigurasi di GitHub Secrets.
- Router membatasi satu permintaan chat pada maksimal tiga percobaan provider global.
- Jika semua provider tidak tersedia/kuota habis, chat berhenti dengan pesan aman; tidak ada provider berbayar sebagai fallback.
- Enam kontrol lama tetap tersedia: PROJECT, DRIVE ↻, STATUS, ACTIONS, AUDIT RENDER, RENDER.
- Chat tidak mempunyai kemampuan untuk memulai rendering, upload Drive, deployment, queue claim, atau perubahan repository.

## Batasan yang disengaja

Fase 1 adalah fondasi antarmuka dan jalur percakapan. AI belum menerima video mentah, belum mendeteksi campaign otomatis dari visual, belum membuat Editing Blueprint, dan belum mengendalikan FFmpeg. Kemampuan tersebut berada di fase berikutnya.

Workflow chat memakai GitHub Actions sebagai relay ke API provider yang kuncinya sudah tersimpan sebagai GitHub Secrets. Tidak ada API key yang disimpan di Termux atau ditampilkan di log. Prompt dan riwayat percakapan yang dikirim menjadi bagian dari input run GitHub Actions; jangan mengirim password, token, atau data rahasia.

Workflow chat hanya berjalan pada ref `cloud-agent-integration-staging`. GitHub mensyaratkan workflow_dispatch tersedia di default branch, sehingga workflow `ai-producer-chat.yml` juga perlu dipublikasikan ke `main` sebelum pemanggilan dari Termux dapat berfungsi. Job tetap melakukan checkout kode staging dan menolak ref lain.

## Instalasi dan pemakaian

Panduan satu-link: `docs/TERMUX_ONE_LINK_GUIDE.md`.

Perintah harian: `workspace` → pilih AUTOCLIP INFINITY → langsung masuk AI Producer Chat.

## Validasi

- `bash -n scripts/termux/install.sh`
- `python -m py_compile scripts/termux/workspace_hub.py scripts/termux/projects/autoclip/main.py scripts/ai_producer_chat.py`
- `python -m unittest scripts.termux.test_workspace_hub scripts.test_termux_drive_inventory scripts.test_ai_producer_chat -v`

CI Workspace Hub/AI Studio pada run 51968053155 dan PR run 51968058429 lulus. Workflow Quality/Security PR masih diperiksa. Pengujian Android nyata tetap diperlukan untuk memastikan plugin Termux:GUI, keyboard, layout, dan handoff activity berfungsi di perangkat pengguna. Chat live baru dapat dipanggil setelah PR staging digabung dan PR workflow default-branch digabung.
