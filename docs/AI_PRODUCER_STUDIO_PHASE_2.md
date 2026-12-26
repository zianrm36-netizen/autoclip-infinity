# AUTOCLIP AI Producer Studio — Fase 2

Status: implementasi awal kontrak Editing Blueprint. Fase ini membangun keluaran kreatif terstruktur di atas chat Fase 1; integrasi visual dan renderer tetap menjadi fase lanjutan.

## Tujuan

AI Producer menjadi sutradara kreatif: mengklasifikasikan campaign berdasarkan konteks yang benar-benar diberikan, menyusun ide klip, dan memberi arahan teks/visual yang dapat dibaca mesin. AUTOCLIP/FFmpeg tetap menjadi mesin render.

## Editing Blueprint v1

Setiap blueprint tervalidasi berisi:
- tipe campaign, target audiens, tujuan, dan konsep kreatif;
- 1–5 rencana klip dengan kategori HOOK/ATTENTION/REVEAL/PAYOFF/CTA;
- timestamp sumber yang boleh kosong bila belum didukung transkrip/timestamp;
- hook, story beat, teks layar, posisi teks, arahan visual, subtitle, CTA, dan bukti konteks;
- profil rekomendasi 9:16 / 720x1280.

Validasi menolak kategori/posisi teks tidak dikenal, timestamp tidak finite atau terbalik, durasi klip di atas 90 detik, blueprint kosong, serta field wajib yang tidak ada. Blueprint tidak berisi perintah shell/FFmpeg dan selalu menetapkan `execution_authorized=false` serta `drive_write_authorized=false`.

## Batas kemampuan saat ini

- Chat Fase 1 mengirim teks percakapan; belum mengirim video mentah atau frame visual.
- AI tidak boleh mengarang timestamp. Tanpa transkrip bertimestamp atau analisis media yang tervalidasi, timestamp dibiarkan null.
- Arahan posisi teks dan visual adalah rekomendasi kreatif, belum diterapkan ke video oleh renderer.
- Tidak ada render, upload Drive, queue claim, deployment, atau perubahan secret dari fitur blueprint.

## Provider dan biaya

Menggunakan AI Router yang sama: Groq → Gemini → OpenRouter sesuai provider gratis yang tersedia. Batas percobaan router tetap berlaku; tidak ada fallback berbayar dan tidak ada API key di Termux.

## Validasi

Jalankan unit test blueprint dan AI Producer Chat melalui Pipeline Tests. Uji live provider dan uji tampilan Android tetap merupakan validasi runtime terpisah.
