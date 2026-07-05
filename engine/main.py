"""
Real-Time Video Translator - Engine
=====================================
"Otak" aplikasi: menangkap audio sistem, mendeteksi ucapan (VAD),
mentranskripsi (Whisper), menerjemahkan (NLLB), lalu mem-broadcast
hasilnya ke UI (Tauri) lewat WebSocket.

ARSITEKTUR PENTING (producer-consumer, 2 thread terpisah):
    Thread "reader"     -> HANYA membaca audio dari device terus-menerus,
                           secepat mungkin, tanpa pernah berhenti/nunggu.
    Thread "processor"  -> mengambil audio dari antrian (queue), lalu
                           menjalankan VAD + Whisper + NLLB (proses berat
                           & lambat) tanpa mengganggu proses baca audio.

Kenapa harus dipisah begini: kalau baca-audio dan proses-AI ada di thread
yang SAMA (seperti versi sebelumnya), maka selama Whisper/NLLB berjalan
(beberapa detik), device audio Windows tidak pernah dibaca -> buffer-nya
meluap -> audio berikutnya jadi rusak/tidak sinkron -> caption berhenti
muncul sama sekali setelah kalimat pertama. Dengan arsitektur ini, reader
akan TERUS jalan apapun yang terjadi di processor.

Cara jalan (pastikan sudah `python setup_models.py` sekali sebelumnya):
    pip install -r requirements.txt
    python main.py
"""

import os

# Fix konflik OpenMP runtime Windows - lihat penjelasan di setup_models.py.
# Harus di-set sebelum import numpy/scipy/faster_whisper/ctranslate2 manapun.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import asyncio
import json
import queue
import threading
import time
from enum import Enum
from pathlib import Path

import websockets
from websockets.server import WebSocketServerProtocol

from audio_capture import LoopbackRecorder
from vad import UtteranceCollector
from asr import SpeechRecognizer
from translate import Translator

HOST = "127.0.0.1"
PORT = 8765

CONFIG_PATH = Path(__file__).parent / "config.json"
DEFAULT_CONFIG = {
    "target_language": "id",
    "font_size": 22,
    "overlay_opacity": 0.85,
}


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Gabungkan dengan default supaya field yang belum ada di file lama
        # tetap punya nilai (misal user upgrade dari config.json versi lama).
        return {**DEFAULT_CONFIG, **data}
    except (json.JSONDecodeError, OSError):
        return dict(DEFAULT_CONFIG)


def save_config(data: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except OSError as exc:
        print(f"[config] Gagal menyimpan config.json: {exc}")

# Batas antrian audio antara thread reader & processor. Tiap item di
# antrian ini kira-kira ~21ms audio (lihat CHUNK_FRAMES di audio_capture.py),
# jadi maxsize=500 berarti processor boleh "ketinggalan" sampai ±10 detik
# sebelum reader mulai membuang audio TERLAMA (bukan yang terbaru) supaya
# caption tidak makin lama makin tertinggal dari video aslinya.
AUDIO_QUEUE_MAXSIZE = 500


class EngineState(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


class TranslatorEngine:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.state = EngineState.IDLE
        self.clients: set[WebSocketServerProtocol] = set()

        config = load_config()
        self.target_lang = config["target_language"]
        self.font_size = config["font_size"]
        self.overlay_opacity = config["overlay_opacity"]

        self._recognizer = SpeechRecognizer()
        self._translator = Translator()

        self._reader_thread: threading.Thread | None = None
        self._processor_thread: threading.Thread | None = None
        self._recorder: LoopbackRecorder | None = None
        self._audio_queue: queue.Queue | None = None
        self._stop_event = threading.Event()

    # ---------- Perintah dari UI ----------

    async def handle_command(self, message: dict) -> None:
        command = message.get("command")

        if command == "start":
            if self.state == EngineState.IDLE:
                self.target_lang = message.get("target_lang", "id")
                save_config({
                    "target_language": self.target_lang,
                    "font_size": self.font_size,
                    "overlay_opacity": self.overlay_opacity,
                })

                self.state = EngineState.RUNNING
                self._stop_event.clear()
                self._audio_queue = queue.Queue(maxsize=AUDIO_QUEUE_MAXSIZE)

                self._reader_thread = threading.Thread(
                    target=self._reader_loop, daemon=True
                )
                self._processor_thread = threading.Thread(
                    target=self._processor_loop, daemon=True
                )
                self._reader_thread.start()
                self._processor_thread.start()

                await self.broadcast({"type": "state", "state": self.state.value})

        elif command == "pause":
            if self.state == EngineState.RUNNING:
                self.state = EngineState.PAUSED
                await self.broadcast({"type": "state", "state": self.state.value})

        elif command == "resume":
            if self.state == EngineState.PAUSED:
                self.state = EngineState.RUNNING
                await self.broadcast({"type": "state", "state": self.state.value})

        elif command == "stop":
            self.state = EngineState.IDLE
            self._stop_event.set()
            if self._recorder:
                self._recorder.stop()
            await self.broadcast({"type": "state", "state": self.state.value})

        elif command == "update_style":
            if "font_size" in message:
                self.font_size = message["font_size"]
            if "overlay_opacity" in message:
                self.overlay_opacity = message["overlay_opacity"]

            save_config({
                "target_language": self.target_lang,
                "font_size": self.font_size,
                "overlay_opacity": self.overlay_opacity,
            })

            await self.broadcast({
                "type": "style",
                "font_size": self.font_size,
                "overlay_opacity": self.overlay_opacity,
            })

        else:
            await self.broadcast({"type": "error", "message": f"Perintah tidak dikenal: {command}"})

    # ---------- Thread 1: HANYA baca audio, tidak pernah berhenti ----------

    def _reader_loop(self) -> None:
        try:
            self._recorder = LoopbackRecorder()
            self._recorder.open()

            for chunk in self._recorder.stream():
                if self._stop_event.is_set():
                    break

                try:
                    self._audio_queue.put_nowait(chunk)
                except queue.Full:
                    # Processor kalah cepat -> buang audio TERLAMA di
                    # antrian (bukan yang baru), supaya caption tetap
                    # mengejar mendekati real-time alih-alih makin
                    # tertinggal jauh dari video aslinya.
                    try:
                        self._audio_queue.get_nowait()
                    except queue.Empty:
                        pass
                    self._audio_queue.put_nowait(chunk)

        except Exception as exc:
            self.state = EngineState.IDLE
            self._notify_threadsafe({"type": "error", "message": f"Error di audio capture: {exc}"})
            self._notify_threadsafe({"type": "state", "state": "idle"})
        finally:
            if self._recorder:
                self._recorder.close()
                self._recorder = None

    # ---------- Thread 2: VAD + ASR + Translation (boleh lambat) ----------

    def _processor_loop(self) -> None:
        collector = UtteranceCollector()

        while not self._stop_event.is_set():
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            utterance = collector.feed(chunk)

            # Kalau sedang PAUSED, audio tetap mengalir & di-drain dari
            # antrian (supaya tidak menumpuk), tapi hasilnya sengaja
            # dibuang, tidak diproses/ditampilkan.
            if utterance is not None and self.state == EngineState.RUNNING:
                self._safe_process_utterance(utterance)

        leftover = collector.flush()
        if leftover is not None and len(leftover) > 0:
            self._safe_process_utterance(leftover)

        self._translator.reset_context()

    def _safe_process_utterance(self, utterance) -> None:
        """Dibungkus try/except supaya SATU kalimat yang gagal diproses
        (misal ada kata aneh yang bikin translator error) tidak sampai
        menghentikan seluruh sesi terjemahan."""
        try:
            self._process_utterance(utterance)
        except Exception as exc:
            self._notify_threadsafe({"type": "error", "message": f"Gagal memproses satu kalimat: {exc}"})

    def _process_utterance(self, utterance) -> None:
        t0 = time.perf_counter()
        text, detected_lang = self._recognizer.transcribe(utterance)
        t1 = time.perf_counter()

        if not text:
            return

        translated = self._translator.translate(text, detected_lang, self.target_lang)
        t2 = time.perf_counter()

        print(
            f"[timing] ASR: {t1 - t0:.2f}s | Translate: {t2 - t1:.2f}s | "
            f"Total: {t2 - t0:.2f}s | asli: {text!r} -> {translated!r}"
        )

        self._notify_threadsafe({"type": "caption", "text": translated})

    def _notify_threadsafe(self, payload: dict) -> None:
        asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)

    # ---------- Komunikasi WebSocket ----------

    async def broadcast(self, payload: dict) -> None:
        if not self.clients:
            return
        message = json.dumps(payload)
        await asyncio.gather(
            *(client.send(message) for client in self.clients),
            return_exceptions=True,
        )

    async def register(self, websocket: WebSocketServerProtocol) -> None:
        self.clients.add(websocket)
        await websocket.send(json.dumps({"type": "state", "state": self.state.value}))
        await websocket.send(json.dumps({
            "type": "style",
            "font_size": self.font_size,
            "overlay_opacity": self.overlay_opacity,
        }))

    async def unregister(self, websocket: WebSocketServerProtocol) -> None:
        self.clients.discard(websocket)


engine: TranslatorEngine


async def handler(websocket: WebSocketServerProtocol) -> None:
    await engine.register(websocket)
    try:
        async for raw_message in websocket:
            try:
                data = json.loads(raw_message)
            except json.JSONDecodeError:
                continue
            await engine.handle_command(data)
    finally:
        await engine.unregister(websocket)


async def main() -> None:
    global engine
    loop = asyncio.get_running_loop()
    engine = TranslatorEngine(loop)

    async with websockets.serve(handler, HOST, PORT):
        print(f"[engine] WebSocket server siap di ws://{HOST}:{PORT}")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())