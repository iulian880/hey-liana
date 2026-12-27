"""STT / TTS adapters for the voice bridge.

All audio is 16 kHz, mono, signed-16-bit little-endian PCM.

* ``StubSTT`` / ``beep_tts`` need no models: they let us prove the network
  wiring (encryption, callbacks, event order, audio streaming) in isolation.
* ``say_tts`` uses macOS's built-in voices (e.g. Romanian "Ioana"): a real
  voice with no download, for when the bridge server is a Mac.
* ``LocalSTT`` transcribes on this computer with transcribe.cpp (GPU or CPU).
* ``piper_voice`` speaks with a downloaded Piper voice, on any computer's CPU.
"""

from __future__ import annotations

import itertools
import logging
import math
import os
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from pathlib import Path
from typing import Any, Callable, Iterable

from clarity import clear_voice
from pronounce import pronounce

log = logging.getLogger("echo.adapters")

RATE = 16000
VOICE_THREADS = 8            # the fast cores: with all 20 the slow ones hold the others back
VOICE_GAIN = 0.6             # Piper fills the whole range, and clear_voice needs room


def _to_le_bytes(samples: array) -> bytes:
    if sys.byteorder == "big":
        samples = array("h", samples)
        samples.byteswap()
    return samples.tobytes()


class StubSTT:
    """Pretends to transcribe: returns a fixed phrase. Wiring tests only."""

    def __init__(self, text: str = "cât e ceasul") -> None:
        self.text = text
        self.bytes = 0

    def reset(self) -> None:
        self.bytes = 0

    def feed(self, pcm: bytes) -> None:
        self.bytes += len(pcm)

    def finish(self) -> str:
        log.info("stub STT: %d bytes (%.2f s) -> %r", self.bytes, self.bytes / (RATE * 2), self.text)
        return self.text


def load_transcribe_cpp(path: str, backend: str) -> tuple[Any, str]:
    """Open a GGUF speech model; returns (session, description of the device in use)."""
    import transcribe_cpp  # lazy: loads the native library

    model = transcribe_cpp.Model(path, backend=backend)
    device = model.device
    return model.session(), f"{device.kind}: {device.description or device.name}"


class LocalSTT:
    """Local transcription of one utterance at a time, with transcribe.cpp.

    Works with any GGUF model it supports. ``backend="auto"`` picks the best
    device: Vulkan on Windows (AMD included), Metal on a Mac, else the CPU.
    """

    def __init__(
        self,
        model: str | Path,
        language: str = "ro",
        *,
        backend: str = "auto",
        warm_up: bool = True,
        loader: Callable[[str, str], tuple[Any, str]] = load_transcribe_cpp,
    ) -> None:
        self.model = str(model)
        self.language = None if language == "auto" else language
        self.backend = backend
        self.device = "not loaded"
        self._warm_up = warm_up
        self._loader = loader
        self._session: Any = None
        self._buf = bytearray()

    def load(self) -> None:
        """Load the model now, so the first question does not pay for it."""
        if self._session is not None:
            return
        started = time.monotonic()
        self._session, self.device = self._loader(self.model, self.backend)
        if self._warm_up:
            self._transcribe(bytes(RATE * 2))  # 1 s of silence: compiles the GPU shaders
        log.info("STT %s ready on %s in %.1f s", Path(self.model).name, self.device, time.monotonic() - started)

    def reset(self) -> None:
        self._buf = bytearray()

    def feed(self, pcm: bytes) -> None:
        self._buf += pcm

    def finish(self) -> str:
        pcm = bytes(self._buf[: len(self._buf) // 2 * 2])
        if not pcm:
            return ""
        self.load()
        started = time.monotonic()
        text = self._transcribe(pcm)
        log.info("STT: %.2f s of audio in %.2f s", len(pcm) / (RATE * 2), time.monotonic() - started)
        return text

    def _transcribe(self, pcm: bytes) -> str:
        import numpy as np

        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        return self._session.run(audio, language=self.language, timestamps="none").text.strip()


def beep_tts(text: str) -> Iterable[bytes]:
    """Stand-in TTS: one 120 ms beep per word (max 8), with 80 ms gaps."""
    words = max(1, min(8, len(text.split())))
    out = array("h")
    for _ in range(words):
        out.extend(int(6000 * math.sin(2 * math.pi * 660 * i / RATE)) for i in range(RATE * 120 // 1000))
        out.extend([0] * (RATE * 80 // 1000))
    yield _to_le_bytes(out)


def say_tts(voice: str = "Ioana") -> Callable[[str], Iterable[bytes]]:
    """macOS `say` TTS, rendered straight to 16 kHz mono s16le (no resampling)."""

    def tts(text: str) -> Iterable[bytes]:
        with tempfile.TemporaryDirectory(prefix="echo-say-") as tmp:
            out = Path(tmp) / "reply.wav"
            subprocess.run(
                ["say", "-v", voice, "--file-format=WAVE", f"--data-format=LEI16@{RATE}", "-o", str(out), text],
                check=True, timeout=60,
            )
            with wave.open(str(out), "rb") as w:
                if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
                    raise RuntimeError(f"say produced {w.getframerate()} Hz/{w.getnchannels()} ch/{w.getsampwidth() * 8} bit")
                return [w.readframes(w.getnframes())]

    return tts


def load_piper(path: str) -> Any:
    from piper_tts import PiperVoice  # lazy: loads the ONNX runtime

    voice = PiperVoice.load(path)
    if (os.cpu_count() or 1) > VOICE_THREADS:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = VOICE_THREADS
        voice.session = onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])
    return voice


def piper_voice(model: str | Path, *, loader: Callable[[str], Any] = load_piper) -> Callable[[str], Iterable[bytes]]:
    """Local neural voice. It is loaded here, so that the first answer does not wait for it."""
    started = time.monotonic()
    voice = loader(str(model))
    log.info("voice %s ready in %.1f s", Path(model).stem, time.monotonic() - started)

    def tts(text: str) -> Iterable[bytes]:
        import numpy as np

        for piece in pronounce(text):
            for sentence in voice.synthesize(piece):    # each one already ends with a short pause
                clear = clear_voice(sentence.audio_float_array * VOICE_GAIN, sentence.sample_rate)
                samples = resample(clear, sentence.sample_rate)
                yield (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()

    return tts


def resample(samples: Any, rate: int) -> Any:
    """Change a whole sentence to 16 kHz.

    Done on its spectrum: what lies above 8 kHz is dropped instead of folding back as noise.
    """
    import numpy as np

    if rate == RATE or not len(samples):
        return samples
    length = round(len(samples) * RATE / rate)
    return np.fft.irfft(np.fft.rfft(samples)[: length // 2 + 1], length) * (length / len(samples))


def write_wav(path: Path, pcm: bytes, rate: int = RATE) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def saving_tts(tts: Callable[[str], Iterable[bytes]], directory: Path) -> Callable[[str], Iterable[bytes]]:
    """Wrap a TTS so every spoken reply is also saved as a WAV (to listen to)."""
    directory.mkdir(parents=True, exist_ok=True)
    counter = itertools.count(1)

    def wrapped(text: str) -> Iterable[bytes]:
        pcm = b"".join(tts(text))
        path = directory / f"reply_{next(counter):03d}.wav"
        write_wav(path, pcm)
        log.info("saved reply audio -> %s (%.2f s)", path, len(pcm) / (RATE * 2))
        return [pcm]

    return wrapped
