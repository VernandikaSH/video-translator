"""
Translation - NLLB-200 via CTranslate2
=========================================

NLLB-200 (No Language Left Behind, dari Meta) mendukung ~200 bahasa dan
kualitasnya jauh lebih baik dibanding terjemahan kata-per-kata biasa.

Catatan: fitur "konteks kalimat sebelumnya" untuk sekarang DIMATIKAN
(CONTEXT_HISTORY_SIZE = 0) - lihat penjelasan lengkap di bawah kenapa.

Model harus sudah dikonversi ke format CTranslate2 lebih dulu lewat
`setup_models.py` (lihat file itu untuk detail).
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import ctranslate2
from transformers import AutoTokenizer

MODEL_DIR = Path(__file__).parent / "models" / "nllb-200-distilled-600M-ct2"

# Whisper mengembalikan kode bahasa ISO 639-1 (mis. "en", "ja"), sedangkan
# NLLB butuh kode FLORES-200 (mis. "eng_Latn", "jpn_Jpan"). Ini pemetaan
# untuk bahasa-bahasa yang paling umum dipakai; tambahkan sendiri kalau
# butuh bahasa lain (daftar lengkap ada di dokumentasi NLLB-200).
WHISPER_TO_NLLB_LANG = {
    "en": "eng_Latn",
    "id": "ind_Latn",
    "ja": "jpn_Jpan",
    "ko": "kor_Hang",
    "zh": "zho_Hans",
    "es": "spa_Latn",
    "fr": "fra_Latn",
    "de": "deu_Latn",
    "ru": "rus_Cyrl",
    "ar": "arb_Arab",
    "pt": "por_Latn",
    "hi": "hin_Deva",
    "th": "tha_Thai",
    "vi": "vie_Latn",
}

# ---------------------------------------------------------------------------
# CATATAN: fitur "konteks kalimat sebelumnya" SEMENTARA DIMATIKAN (nilai 0).
#
# Percobaan awal menggabungkan kalimat sebelumnya + kalimat baru jadi satu
# teks untuk diterjemahkan sekaligus TERNYATA BERMASALAH: NLLB otomatis
# menerjemahkan SELURUH gabungan itu (bukan cuma bagian barunya), jadi hasil
# lama ikut ter-render ulang tiap kali -> caption jadi berulang & makin
# panjang. Ini keterbatasan NLLB (model per-kalimat, bukan per-dokumen),
# bukan sesuatu yang gampang diperbaiki dengan concatenation sederhana.
#
# Kalau nanti benar-benar butuh context-awareness tanpa efek samping ini,
# pendekatan yang lebih tepat adalah beralih ke translation berbasis LLM
# (mis. Gemini Flash yang sempat kita bahas di awal) yang bisa diberi
# instruksi eksplisit "terjemahkan HANYA kalimat terakhir, kalimat
# sebelumnya cuma buat konteks" - bukan lewat NLLB seperti sekarang.
# ---------------------------------------------------------------------------
CPU_THREADS = 4
CONTEXT_HISTORY_SIZE = 0


class Translator:
    def __init__(self) -> None:
        self._translator: ctranslate2.Translator | None = None
        self._tokenizer: AutoTokenizer | None = None
        self._history: deque[str] = deque(maxlen=CONTEXT_HISTORY_SIZE)

    def load(self) -> None:
        if self._translator is not None:
            return

        if not MODEL_DIR.exists():
            raise RuntimeError(
                f"Model translation belum ada di {MODEL_DIR}. "
                "Jalankan `python setup_models.py` dulu (butuh internet, sekali saja)."
            )

        print(f"[translate] Memuat model NLLB-200 (CPU, int8, {CPU_THREADS} threads)...")
        self._translator = ctranslate2.Translator(
            str(MODEL_DIR), device="cpu", intra_threads=CPU_THREADS
        )
        self._tokenizer = AutoTokenizer.from_pretrained(str(MODEL_DIR))
        print("[translate] Model siap.")

    def reset_context(self) -> None:
        """Panggil ini setiap kali user menekan Stop, supaya konteks kalimat
        video yang lama tidak "bocor" ke sesi terjemahan berikutnya."""
        self._history.clear()

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        if self._translator is None:
            self.load()

        src_code = WHISPER_TO_NLLB_LANG.get(source_lang)
        tgt_code = WHISPER_TO_NLLB_LANG.get(target_lang, "ind_Latn")

        if src_code is None:
            # Bahasa sumber tidak ada di pemetaan kita -> lewati translation,
            # tampilkan teks asli apa adanya daripada aplikasi crash.
            return text

        # Dengan CONTEXT_HISTORY_SIZE = 0, self._history selalu kosong,
        # jadi context_text di sini otomatis sama dengan `text` saja
        # (tidak ada penggabungan kalimat sebelumnya) - lihat catatan di
        # atas kenapa fitur ini sementara dimatikan.
        context_text = " ".join(list(self._history) + [text])

        self._tokenizer.src_lang = src_code
        source_tokens = self._tokenizer.convert_ids_to_tokens(
            self._tokenizer.encode(context_text)
        )

        results = self._translator.translate_batch(
            [source_tokens],
            target_prefix=[[tgt_code]],
            beam_size=1,
        )

        target_tokens = results[0].hypotheses[0][1:]  # buang token prefix bahasa target
        translated = self._tokenizer.decode(
            self._tokenizer.convert_tokens_to_ids(target_tokens)
        )

        self._history.append(text)
        return translated.strip()