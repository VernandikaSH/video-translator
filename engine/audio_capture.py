"""
Audio Capture - WASAPI Loopback (khusus Windows)
==================================================

Menangkap audio yang sedang KELUAR dari speaker/output device default
(misalnya suara video YouTube yang sedang Anda tonton), BUKAN dari
mikrofon. Ini yang disebut "loopback capture".

Device loopback biasanya punya sample rate & jumlah channel "native"
sendiri (umumnya 48000Hz stereo) yang tidak bisa diubah sesuka hati -
jadi kita tangkap dulu di format aslinya, lalu resample ke 16kHz mono
di sini karena itu format yang dibutuhkan Whisper.
"""

from __future__ import annotations

import numpy as np
import pyaudiowpatch as pyaudio
from scipy.signal import resample_poly

WHISPER_SAMPLE_RATE = 16000
CHUNK_FRAMES = 1024  # ukuran buffer baca dari device, dalam frame audio


class LoopbackRecorder:
    """
    Pemakaian:
        recorder = LoopbackRecorder()
        recorder.open()
        for audio_chunk_int16_16k_mono in recorder.stream():
            ...proses audio_chunk...
        recorder.close()

    `stream()` adalah generator blocking - dipanggil dari worker thread
    terpisah (BUKAN dari event loop asyncio utama), supaya tidak
    memblokir WebSocket server.
    """

    def __init__(self) -> None:
        self._pa = pyaudio.PyAudio()
        self._stream = None
        self._device_info = None
        self._native_rate = None
        self._native_channels = None
        self._stopped = False

    def _find_default_loopback_device(self) -> dict:
        """
        Mencari device loopback yang berpasangan dengan speaker/output
        default Windows saat ini. Ini pendekatan standar yang dipakai
        pyaudiowpatch untuk WASAPI loopback.
        """
        wasapi_info = self._pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_speakers = self._pa.get_device_info_by_index(
            wasapi_info["defaultOutputDevice"]
        )

        if not default_speakers.get("isLoopbackDevice", False):
            # Cari versi "loopback" dari speaker default tersebut.
            for device in self._pa.get_loopback_device_info_generator():
                if default_speakers["name"] in device["name"]:
                    return device
            raise RuntimeError(
                "Tidak menemukan device loopback yang cocok dengan speaker "
                f"default ({default_speakers['name']}). Pastikan Windows "
                "punya output audio device aktif."
            )

        return default_speakers

    def open(self) -> None:
        self._device_info = self._find_default_loopback_device()
        self._native_rate = int(self._device_info["defaultSampleRate"])
        self._native_channels = int(self._device_info["maxInputChannels"])

        print(
            f"[audio] Loopback dari: {self._device_info['name']} "
            f"({self._native_rate}Hz, {self._native_channels}ch)"
        )

        self._stream = self._pa.open(
            format=pyaudio.paInt16,
            channels=self._native_channels,
            rate=self._native_rate,
            frames_per_buffer=CHUNK_FRAMES,
            input=True,
            input_device_index=self._device_info["index"],
        )

    def _to_mono_16k(self, raw_bytes: bytes) -> np.ndarray:
        audio = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32)

        if self._native_channels > 1:
            audio = audio.reshape(-1, self._native_channels).mean(axis=1)

        if self._native_rate != WHISPER_SAMPLE_RATE:
            # resample_poly butuh rasio bilangan bulat (up/down) - dihitung
            # dari GCD supaya presisi dan tidak terlalu berat komputasinya.
            gcd = np.gcd(self._native_rate, WHISPER_SAMPLE_RATE)
            up = WHISPER_SAMPLE_RATE // gcd
            down = self._native_rate // gcd
            audio = resample_poly(audio, up, down)

        # Normalisasi ke range [-1.0, 1.0] float32, format yang diharapkan
        # faster-whisper.
        return (audio / 32768.0).astype(np.float32)

    def stream(self):
        """Generator blocking: yield potongan audio float32 16kHz mono terus-menerus."""
        self._stopped = False
        while not self._stopped:
            raw_bytes = self._stream.read(CHUNK_FRAMES, exception_on_overflow=False)
            yield self._to_mono_16k(raw_bytes)

    def stop(self) -> None:
        self._stopped = True

    def close(self) -> None:
        if self._stream is not None:
            self._stream.stop_stream()
            self._stream.close()
        self._pa.terminate()