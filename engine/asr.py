"""
Speech-to-Text (ASR) - faster-whisper
========================================

faster-whisper adalah re-implementasi Whisper (OpenAI) di atas CTranslate2,
jauh lebih cepat & hemat memori dibanding Whisper original, terutama untuk
inference CPU-only seperti di laptop tanpa GPU dedicated.

Model di-load SEKALI saja saat engine pertama kali start (lazy-loaded),
supaya tombol "Stop" bisa membebaskan resource-nya kalau perlu di masa depan.
"""

from __future__ import annotations

import numpy as np
from faster_whisper import WhisperModel

# ---------------------------------------------------------------------------
# TUNING PERFORMA - laptop Anda (i5-1135G7, 4 core/8 thread, tanpa GPU):
#
# MODEL_SIZE trade-off kecepatan vs akurasi (dari cepat ke akurat):
#   "tiny"   -> tercepat, akurasi paling rendah (DIPAKAI SEKARANG, berdasar
#               data nyata: model "base" makan waktu 85 detik untuk satu
#               utterance panjang di laptop ini - terlalu lambat untuk
#               terasa "real-time")
#   "base"   -> lebih akurat, tapi jelas lebih lambat - coba lagi nanti
#               SETELAH utterance dibatasi max ~6 detik (lihat vad.py),
#               karena base mungkin cukup wajar untuk chunk sependek itu
#   "small"  -> akurasi lebih baik lagi, tapi kemungkinan besar masih
#               terlalu lambat untuk CPU tanpa GPU seperti ini
#
# CPU_THREADS: jumlah core FISIK (bukan logical/hyperthreading) biasanya
# hasil terbaik untuk CTranslate2. i5-1135G7 punya 4 core fisik.
# ---------------------------------------------------------------------------
MODEL_SIZE = "tiny"
CPU_THREADS = 4


class SpeechRecognizer:
    def __init__(self) -> None:
        self._model: WhisperModel | None = None

    def load(self) -> None:
        if self._model is None:
            print(f"[asr] Memuat model Whisper '{MODEL_SIZE}' (CPU, int8, {CPU_THREADS} threads)...")
            self._model = WhisperModel(
                MODEL_SIZE,
                device="cpu",
                compute_type="int8",
                cpu_threads=CPU_THREADS,
            )
            print("[asr] Model siap.")

    def transcribe(self, audio_float32_16k: np.ndarray) -> tuple[str, str]:
        """
        Mengembalikan (teks_hasil_transkripsi, kode_bahasa_terdeteksi).
        kode_bahasa mengikuti standar ISO 639-1 (mis. "en", "ja", "ko").
        """
        if self._model is None:
            self.load()

        segments, info = self._model.transcribe(
            audio_float32_16k,
            beam_size=1,       # beam_size=1 (greedy) lebih cepat, cukup untuk real-time
            vad_filter=False,  # VAD sudah kita tangani sendiri di vad.py sebelum ini
        )

        text = " ".join(segment.text.strip() for segment in segments).strip()
        return text, info.language

    def unload(self) -> None:
        self._model = None