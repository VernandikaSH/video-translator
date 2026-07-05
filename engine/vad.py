"""
Voice Activity Detection (VAD)
================================

Tujuannya tiga:
1. Hemat CPU - Whisper tidak perlu dipanggil untuk potongan audio yang
   isinya cuma hening/musik latar tanpa ucapan.
2. Kualitas lebih baik - dengan mengumpulkan audio SEJAK mulai bicara
   SAMPAI berhenti bicara (bukan potongan waktu tetap seperti "tiap 3
   detik"), hasil transkripsi Whisper tidak terpotong di tengah kata/
   kalimat.
3. Membatasi panjang maksimal ucapan (lihat SOFT/HARD MAX di bawah) -
   supaya video yang bicaranya nyerocos tanpa jeda panjang (vlog, video
   masakan, dsb) tetap terpotong secara wajar di antara kata, bukan
   dipaksa potong pas di tengah kata.

Menggunakan `webrtcvad` (dari proyek WebRTC milik Google) - ringan,
tidak butuh model ML/GPU, sudah terbukti dipakai luas untuk kasus seperti
ini.

Catatan teknis: webrtcvad wajib menerima audio PCM 16-bit mono dengan
frame berdurasi PERSIS 10, 20, atau 30 ms pada sample rate 8k/16k/32k/48kHz.
Karena `audio_capture.py` sudah menghasilkan 16kHz mono, kita tinggal
potong jadi frame 30ms di sini.
"""

from __future__ import annotations

import numpy as np
import webrtcvad

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)  # 480 samples per frame

# Semakin agresif (0-3), semakin ketat menganggap sesuatu sebagai "bukan
# ucapan". 2 adalah titik tengah yang cukup aman untuk audio video/film
# yang biasanya lebih bersih dibanding rekaman mikrofon di ruangan bising.
VAD_AGGRESSIVENESS = 2

# Berapa lama hening (dalam frame) dianggap sebagai akhir kalimat/ucapan.
SILENCE_FRAMES_TO_END_UTTERANCE = 20  # 20 x 30ms = 600ms

# ---------------------------------------------------------------------------
# Strategi "potong di jeda alami" (memperbaiki masalah kata terpotong):
#
# SOFT_MAX  = begitu ucapan sudah sepanjang ini, kita mulai "menunggu" jeda
#             sekecil apapun (bahkan cuma ~60ms, jeda wajar antar kata) untuk
#             memotong di sana - supaya potongannya jatuh di ANTARA kata,
#             bukan di TENGAH kata.
# HARD_MAX  = jalan terakhir kalau ternyata orangnya bicara TERUS tanpa jeda
#             sama sekali sampai selama ini - baru dipaksa potong meskipun
#             berisiko jatuh di tengah kata (jarang terjadi dalam praktik).
# ---------------------------------------------------------------------------
SOFT_MAX_UTTERANCE_MS = 5000
HARD_MAX_UTTERANCE_MS = 8000
SOFT_MAX_UTTERANCE_FRAMES = SOFT_MAX_UTTERANCE_MS // FRAME_MS
HARD_MAX_UTTERANCE_FRAMES = HARD_MAX_UTTERANCE_MS // FRAME_MS


class UtteranceCollector:
    """
    Terima audio float32 sedikit demi sedikit lewat `feed()`, dan akan
    mengembalikan SEGMEN UCAPAN UTUH setiap kali satu ucapan selesai
    terkumpul - baik karena jeda hening penuh (~600ms), jeda singkat
    setelah melewati SOFT_MAX, maupun dipaksa oleh HARD_MAX.

    Pemakaian:
        collector = UtteranceCollector()
        for audio_chunk in recorder.stream():
            utterance = collector.feed(audio_chunk)
            if utterance is not None:
                text = asr.transcribe(utterance)
                ...
    """

    def __init__(self) -> None:
        self._vad = webrtcvad.Vad(VAD_AGGRESSIVENESS)
        self._pending_samples = np.array([], dtype=np.float32)
        self._voiced_frames: list[np.ndarray] = []
        self._silence_run = 0
        self._in_speech = False

    def _frame_is_speech(self, frame_float32: np.ndarray) -> bool:
        pcm16 = (frame_float32 * 32767).astype(np.int16).tobytes()
        return self._vad.is_speech(pcm16, SAMPLE_RATE)

    def feed(self, audio_chunk: np.ndarray) -> np.ndarray | None:
        self._pending_samples = np.concatenate([self._pending_samples, audio_chunk])

        result: np.ndarray | None = None

        while len(self._pending_samples) >= FRAME_SAMPLES:
            frame = self._pending_samples[:FRAME_SAMPLES]
            self._pending_samples = self._pending_samples[FRAME_SAMPLES:]

            is_speech = self._frame_is_speech(frame)

            if is_speech:
                self._in_speech = True
                self._silence_run = 0
                self._voiced_frames.append(frame)

                if len(self._voiced_frames) >= HARD_MAX_UTTERANCE_FRAMES:
                    # Jalan terakhir - bicara terus tanpa jeda sama sekali
                    # sampai batas keras. Berisiko potong di tengah kata,
                    # tapi ini kasus langka (lihat SOFT_MAX di atas yang
                    # biasanya sudah menangani duluan).
                    result = np.concatenate(self._voiced_frames)
                    self._voiced_frames = []
                    self._silence_run = 0

            elif self._in_speech:
                is_first_silence_frame = self._silence_run == 0
                already_past_soft_max = len(self._voiced_frames) >= SOFT_MAX_UTTERANCE_FRAMES

                if is_first_silence_frame and already_past_soft_max:
                    # Sudah lewat SOFT_MAX dan baru saja masuk jeda (sekecil
                    # apapun, ~30-60ms) - ini kesempatan bagus untuk memotong
                    # DI ANTARA kata. Frame hening ini sendiri kita buang
                    # (tidak dianggap milik segmen manapun), lalu langsung
                    # mulai segmen baru dari frame berikutnya.
                    result = np.concatenate(self._voiced_frames)
                    self._voiced_frames = []
                    self._silence_run = 1  # frame hening ini sudah "terpakai"
                    continue

                # Masih dianggap bagian ucapan selama jeda hening belum
                # melewati ambang batas (supaya jeda sejenak di tengah
                # kalimat tidak memotong ucapan jadi dua).
                self._silence_run += 1
                self._voiced_frames.append(frame)

                if self._silence_run >= SILENCE_FRAMES_TO_END_UTTERANCE:
                    result = np.concatenate(self._voiced_frames)
                    self._voiced_frames = []
                    self._in_speech = False
                    self._silence_run = 0

        return result

    def flush(self) -> np.ndarray | None:
        """Dipanggil saat stop, untuk tidak membuang sisa ucapan yang belum sempat 'selesai'."""
        if self._voiced_frames:
            result = np.concatenate(self._voiced_frames)
            self._voiced_frames = []
            self._in_speech = False
            self._silence_run = 0
            return result
        return None