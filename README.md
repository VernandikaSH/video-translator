# Video Translator

Aplikasi desktop untuk menerjemahkan audio dari video/apapun yang sedang
diputar di laptop Anda secara real-time, ditampilkan sebagai caption
mengambang di layar (mirip subtitle YouTube) — 100% lokal, gratis, tanpa
API berbayar.

## Struktur Folder

```
video-translator/
├── engine/                        # Backend Python (audio + AI)
│   ├── main.py                    # WebSocket server + orkestrasi pipeline
│   ├── audio_capture.py           # WASAPI loopback (nangkep audio sistem)
│   ├── vad.py                     # Voice Activity Detection
│   ├── asr.py                     # Speech-to-Text (faster-whisper)
│   ├── translate.py               # Translation (NLLB-200 via CTranslate2)
│   ├── setup_models.py            # Script setup SEKALI SAJA (unduh model)
│   ├── requirements.txt
│   ├── config.json                # preferensi user (target bahasa, font, opacity)
│   └── models/                    # model AI hasil setup_models.py (besar, tidak di-commit ke git)
└── app/                           # Frontend Tauri
    ├── package.json
    ├── src-tauri/                 # Kode Rust + konfigurasi window
    │   ├── Cargo.toml
    │   ├── tauri.conf.json        # definisi 3 window: control, caption, hud
    │   ├── capabilities/default.json
    │   ├── icons/
    │   └── src/main.rs            # auto-launch & auto-kill engine Python
    └── src/                       # HTML/CSS/JS tiap window
        ├── control.html           # window utama (Start, pengaturan)
        ├── overlay-caption.html   # caption bawah layar (click-through)
        ├── overlay-hud.html       # tombol Pause/Stop/Atur Posisi
        ├── engine-client.js       # wrapper WebSocket dipakai bersama
        └── style.css
```

## Prasyarat (install sekali di laptop Windows Anda)

1. **Python 3.10+** — https://www.python.org/downloads/ (centang "Add to PATH" saat instalasi)
2. **Node.js LTS** — https://nodejs.org
3. **Rust** — https://www.rust-lang.org/tools/install (`rustup-init.exe`)
4. **Microsoft C++ Build Tools** (dibutuhkan Rust di Windows) — biasanya diminta otomatis oleh installer Rust
5. **WebView2 Runtime** — sudah bawaan di Windows 10/11

## Setup Model (SEKALI SAJA, butuh internet)

```powershell
cd engine
pip install -r requirements.txt
python setup_models.py
```

Tunggu sampai selesai (±10-30 menit tergantung koneksi). Setelah ini,
semua model tersimpan lokal di `engine/models/` dan aplikasi berjalan
100% offline selamanya.

## Menjalankan untuk Development

**PENTING:** sejak fitur auto-launch ditambahkan, `app/src-tauri/src/main.rs`
akan **otomatis menjalankan `python main.py` sendiri** setiap kali aplikasi
dibuka (baik lewat `npm run dev` maupun `.exe` hasil build) — **jangan lagi
menjalankan `python main.py` secara manual**, karena akan bentrok rebutan
port 8765 kalau dijalankan dua kali sekaligus.

Cukup satu terminal:
```powershell
cd app
npm run dev
```

Log dari engine Python akan tetap muncul di jendela command prompt kecil
yang otomatis terbuka (ini normal & disengaja, supaya Anda tetap bisa lihat
log `[timing]`, error, dsb — jangan ditutup manual, akan otomatis tertutup
sendiri saat aplikasi utama ditutup).

Kalau jendela command prompt itu TIDAK muncul sama sekali / caption tidak
pernah terhubung, cek log di terminal `npm run dev` - akan ada pesan
`[engine-launcher] ...` yang menjelaskan penyebabnya (biasanya folder
`engine` tidak ketemu, atau `python` tidak ada di PATH).

## Build Installer (.exe)

```powershell
cd app
npm run tauri build
```

Hasil `.exe` ada di `app/src-tauri/target/release/video-translator.exe`
(dan installer `.msi`/`.exe` NSIS di folder `bundle/` sebelahnya kalau mau
di-install beneran).

**WAJIB:** salin folder `engine/` (lengkap dengan `models/` yang sudah
di-setup) ke folder YANG SAMA dengan `video-translator.exe` tersebut,
supaya auto-launch bisa menemukannya:

```
folder-distribusi/
├── video-translator.exe
└── engine/
    ├── main.py
    ├── ...
    └── models/
        └── nllb-200-distilled-600M-ct2/
```

Setelah itu, double-click `video-translator.exe` langsung jalan tanpa
buka terminal apapun — mirip aplikasi biasa.

**Catatan scope:** ini membuat "double-click langsung jalan" di laptop
yang SUDAH ada Python + library-nya ter-install (laptop Anda sendiri).
ini BUKAN installer yang bisa dikirim ke laptop orang lain yang belum
pernah install Python/dependency-nya — itu perlu pendekatan berbeda
(bundling Python+library ke dalam installer) yang jauh lebih kompleks,
bisa dibahas terpisah kalau nanti dibutuhkan.

## Troubleshooting Khusus Auto-Launch Engine

- **Command prompt Python tidak muncul sama sekali** → cek log
  `npm run dev`/konsol Tauri, cari baris `[engine-launcher]`. Kalau
  bunyinya "Folder 'engine' tidak ditemukan", berarti struktur foldernya
  tidak sesuai (lihat bagian Build di atas).
- **"Gagal menjalankan 'python main.py'"** → biasanya `python` tidak ada
  di PATH yang terlihat oleh aplikasi (beda dengan PATH di terminal Anda).
  Coba buka Command Prompt baru (bukan yang lama) lalu ketik `python
  --version` untuk pastikan masih terdeteksi secara global, bukan cuma di
  virtual environment tertentu.
- **Engine berjalan dobel / port 8765 bentrok** → pastikan Anda TIDAK lagi
  menjalankan `python main.py` manual di terminal terpisah bersamaan
  dengan aplikasi Tauri.

## Troubleshooting Umum (Audio, ASR, Translation)

- **`RuntimeError: Tidak menemukan device loopback...`** → pastikan ada
  aplikasi yang sedang memutar suara saat `Start` ditekan, dan output
  audio default Windows aktif.
- **`FileNotFoundError` / model NLLB tidak ketemu** → `setup_models.py`
  belum selesai/berhasil. Cek `engine/models/nllb-200-distilled-600M-ct2/`.
- **CPU 100% terus / laptop panas & lambat** → wajar untuk laptop tanpa
  GPU. Model default sudah `tiny` (paling ringan). Lihat log
  `[timing] ASR: ... | Translate: ...` di konsol untuk tahu bagian mana
  yang paling lambat.
- **Kalau perubahan HTML/JS terasa "tidak nempel" walau sudah restart** →
  WebView2 kadang cache resource seperti `engine-client.js`/`style.css`.
  Naikkan angka versi query string (`?v=2` → `?v=3`) di referensi file
  tersebut (di tiap `.html`) dan juga di URL window pada `tauri.conf.json`,
  lalu full restart.
- **Bahasa target/sumber tidak ada di daftar** → cek `WHISPER_TO_NLLB_LANG`
  di `engine/translate.py`, tambahkan pemetaannya sendiri kalau perlu.

## Fitur yang Sudah Ada

- Audio capture real-time (WASAPI loopback, Windows)
- Voice Activity Detection dengan potongan otomatis di jeda alami (bukan
  di tengah kata)
- Speech-to-Text lokal (faster-whisper, model `tiny`, INT8, CPU)
- Translation lokal (NLLB-200-distilled-600M via CTranslate2, INT8, CPU)
- Overlay caption + HUD kontrol (Pause/Stop/Atur Posisi) yang bisa
  di-drag & posisinya tersimpan permanen
- Pengaturan ukuran teks & transparansi latar caption, tersimpan otomatis
- Auto-launch & auto-kill engine Python dari aplikasi Tauri

## Ide Pengembangan Lanjutan (opsional)

- Context-aware translation via LLM (mis. Gemini free tier) sebagai
  alternatif/pelengkap NLLB untuk kualitas terjemahan yang lebih natural
- Installer yang benar-benar portable ke laptop lain (bundling Python)
- Riwayat/log hasil terjemahan (saat ini sengaja tidak ada, sesuai
  keputusan awal)