"""
Setup Model - Jalankan SEKALI SAJA sebelum pertama kali memakai aplikasi.
============================================================================

Script ini butuh INTERNET (untuk unduh model dari Hugging Face) dan akan
memakan waktu beberapa menit tergantung kecepatan koneksi Anda. Setelah
selesai, semua model tersimpan lokal di folder `models/`, dan aplikasi
utama (`main.py`) bisa jalan 100% offline selamanya.

Cara pakai:
    pip install -r requirements.txt
    python setup_models.py

Yang dilakukan:
    1. Mengunduh model faster-whisper "small" (± 480MB) - untuk Speech-to-Text.
    2. Mengunduh model NLLB-200-distilled-600M dari Hugging Face, lalu
       mengonversinya ke format CTranslate2 INT8 (± 600MB setelah konversi)
       - untuk Translation.
"""

import os

# Fix untuk konflik OpenMP runtime di Windows ("OMP: Error #15") yang muncul
# ketika PyTorch, CTranslate2, dan NumPy/MKL sama-sama membawa versi runtime
# OpenMP (libiomp5md.dll) sendiri-sendiri dalam satu proses. HARUS di-set
# SEBELUM library manapun (numpy, scipy, torch, ctranslate2) di-import.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import sys
from pathlib import Path

MODELS_DIR = Path(__file__).parent / "models"
NLLB_CT2_DIR = MODELS_DIR / "nllb-200-distilled-600M-ct2"
NLLB_SOURCE_REPO = "facebook/nllb-200-distilled-600M"
WHISPER_MODEL_SIZE = "small"


def step_whisper() -> None:
    print("\n[1/2] Mengunduh model faster-whisper (ukuran: %s)..." % WHISPER_MODEL_SIZE)
    from faster_whisper import WhisperModel

    # Instantiate saja sudah cukup untuk memicu download & cache oleh
    # huggingface_hub ke folder cache default (~/.cache/huggingface).
    WhisperModel(WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
    print("    Selesai. Model Whisper siap dipakai offline.")


def step_nllb() -> None:
    if NLLB_CT2_DIR.exists() and any(NLLB_CT2_DIR.iterdir()):
        print("\n[2/2] Model NLLB CTranslate2 sudah ada di %s, lewati." % NLLB_CT2_DIR)
        return

    print("\n[2/2] Mengunduh & mengonversi NLLB-200-distilled-600M ke CTranslate2 INT8...")
    print("      (Ini bisa makan waktu beberapa menit, dan sekitar 2-3GB RAM sementara)")

    from ctranslate2.converters import TransformersConverter

    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    converter = TransformersConverter(NLLB_SOURCE_REPO)
    converter.convert(str(NLLB_CT2_DIR), quantization="int8", force=True)

    # Simpan juga sentencepiece tokenizer-nya di folder yang sama supaya
    # translate.py tinggal baca dari satu tempat.
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(NLLB_SOURCE_REPO)
    tokenizer.save_pretrained(str(NLLB_CT2_DIR))

    print("    Selesai. Model NLLB siap dipakai offline di %s" % NLLB_CT2_DIR)


def main() -> None:
    print("=" * 70)
    print(" SETUP MODEL - Video Translator")
    print(" Proses ini hanya perlu dijalankan SEKALI. Butuh koneksi internet.")
    print("=" * 70)

    step_whisper()
    step_nllb()

    print("\nSemua model siap. Sekarang Anda bisa menjalankan aplikasi secara")
    print("offline kapan saja dengan: python main.py")


if __name__ == "__main__":
    sys.exit(main())