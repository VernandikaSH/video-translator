# Video Translator

Aplikasi desktop Windows yang menerjemahkan audio dari video/apapun yang sedang
diputar di laptop secara **real-time**, lalu menampilkannya sebagai **caption
mengambang** di atas layar (mirip subtitle YouTube, tapi untuk semua aplikasi).

Berjalan **100% lokal & offline** — tanpa API berbayar, tanpa kirim audio ke server
manapun. Sekali unduh model, seterusnya bisa dipakai tanpa internet.

**Cara kerja singkat:**

```
Audio sistem (WASAPI loopback)
      ↓
VAD — deteksi ada suara / jeda alami
      ↓
ASR — Speech-to-Text (faster-whisper)
      ↓
Translate — NLLB-200 (CTranslate2)
      ↓
WebSocket → Overlay caption di layar
```

---

## Fitur

- **Audio capture real-time** dari output speaker (WASAPI loopback), bukan mikrofon
- **Voice Activity Detection** — memotong audio di jeda alami, bukan di tengah kata
- **Speech-to-Text lokal** (faster-whisper `tiny`, INT8, CPU)
- **Terjemahan lokal** (NLLB-200-distilled-600M via CTranslate2, INT8, CPU)
- **Overlay caption** click-through di bawah layar + **HUD kontrol** (Pause / Stop /
  Atur Posisi) yang bisa di-drag, posisinya tersimpan permanen
- **Pengaturan** ukuran teks, transparansi latar, bahasa sumber & target — auto-save
- **Auto-launch & auto-kill engine Python** dari aplikasi Tauri (double-click langsung jalan)

---

## Tech Stack

| Layer | Teknologi |
|---|---|
| Frontend / Shell | Tauri v2 (Rust), HTML + CSS + Vanilla JS |
| Backend / Engine | Python 3.10+ |
| Komunikasi | WebSocket (port `8765`) |
| Audio | WASAPI loopback |
| ASR | faster-whisper (CTranslate2, INT8, CPU) |
| Terjemahan | NLLB-200-distilled-600M (CTranslate2, INT8, CPU) |
| Penyimpanan | `config.json` (preferensi user) |

**Struktur folder:**

```
video-translator/
├── engine/                  # Backend Python
│   ├── main.py              # WebSocket server + orkestrasi pipeline
│   ├── audio_capture.py     # WASAPI loopback
│   ├── vad.py               # Voice Activity Detection
│   ├── asr.py               # Speech-to-Text
│   ├── translate.py         # Translation
│   ├── setup_models.py      # unduh model (sekali saja)
│   ├── config.json
│   └── models/              # model AI (besar, tidak di-commit)
└── app/                     # Frontend Tauri
    ├── src-tauri/
    │   ├── tauri.conf.json  # definisi 3 window: control, caption, hud
    │   └── src/main.rs      # auto-launch & auto-kill engine
    └── src/
        ├── control.html        # window utama
        ├── overlay-caption.html # caption (click-through)
        ├── overlay-hud.html     # tombol kontrol
        └── engine-client.js     # wrapper WebSocket
```

---

## Langkah Pengerjaan (Ringkas)

**Prasyarat:** Python 3.10+, Node.js LTS, Rust + MSVC Build Tools, WebView2 (bawaan Win 10/11).

**1. Setup model — sekali saja, butuh internet (±10–30 menit)**
```powershell
cd engine
pip install -r requirements.txt
python setup_models.py
```

**2. Jalankan development — cukup satu terminal**
```powershell
cd app
npm run dev
```
Engine Python otomatis dijalankan oleh Tauri. **Jangan** jalankan `python main.py`
manual — akan bentrok di port 8765.

**3. Build installer**
```powershell
cd app
npm run tauri build
```
Hasil di `app/src-tauri/target/release/video-translator.exe`.

**4. Distribusi** — salin folder `engine/` (lengkap dengan `models/`) ke folder yang
sama dengan `.exe`:
```
folder-distribusi/
├── video-translator.exe
└── engine/
    ├── main.py
    └── models/
```

---

## Catatan

- **Scope build saat ini:** `.exe` hanya "double-click langsung jalan" di laptop yang
  **sudah** punya Python + dependency-nya. Ini **bukan** installer portable yang bisa
  dikirim ke laptop orang lain — itu butuh bundling Python ke dalam installer.
- **Jendela command prompt kecil** yang muncul saat app dibuka itu **normal & disengaja**
  (untuk melihat log `[timing]`, error, dsb). Jangan ditutup manual — akan tertutup
  sendiri saat aplikasi ditutup.
- **CPU 100% / laptop panas** itu wajar tanpa GPU. Model sudah pakai varian paling ringan
  (`tiny` + INT8). Cek log `[timing] ASR: ... | Translate: ...` untuk tahu bagian mana
  yang jadi bottleneck.
- **Riwayat/log terjemahan sengaja tidak disimpan**, sesuai keputusan awal.
- **Perubahan HTML/JS tidak "nempel"?** WebView2 sering cache `engine-client.js`/`style.css`.
  Naikkan query string versi (`?v=2` → `?v=3`) di tiap `.html` **dan** di `tauri.conf.json`,
  lalu full restart.
- **Bahasa tidak ada di daftar?** Tambahkan pemetaannya di `WHISPER_TO_NLLB_LANG`
  (`engine/translate.py`).
- Error umum: `RuntimeError: Tidak menemukan device loopback` → pastikan ada suara yang
  sedang diputar saat Start ditekan. `FileNotFoundError` model NLLB → `setup_models.py`
  belum selesai.

---

## Saran Pengembangan

- **Kualitas terjemahan:** context-aware translation via LLM (mis. Gemini free tier)
  sebagai alternatif/pelengkap NLLB — NLLB menerjemahkan per-kalimat tanpa konteks,
  jadi hasilnya sering kaku.
- **Installer benar-benar portable** — bundle Python + dependency (PyInstaller /
  embeddable Python) supaya bisa dikirim ke laptop lain.
- **Model lebih besar opsional** — biarkan user memilih `base`/`small` kalau punya GPU
  atau CPU kencang, dengan deteksi otomatis CUDA.
- **Buffer kalimat** — tahan caption sedikit lebih lama & gabungkan potongan pendek
  supaya terjemahan lebih utuh dan tidak "loncat-loncat".
- **Riwayat & export subtitle** (`.srt`) sebagai fitur opsional yang bisa dimatikan.
- **Dukungan multi-platform** (macOS/Linux) — perlu ganti WASAPI dengan
  BlackHole / PulseAudio monitor.