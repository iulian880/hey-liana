"""Energy-based end-of-utterance detection for 16 kHz mono s16le PCM.

The ESPHome voice model leaves end-of-speech detection to the *server* (us):
the satellite streams microphone audio until it receives STT_VAD_END / STT_END.
This endpointer is deliberately simple (RMS per 30 ms frame) and dependency-free;
it only has to decide *when* to stop listening, not what was said.
"""

from __future__ import annotations

import math
import sys
from array import array

SPEECH_START = "speech_start"
END = "end"


def frame_rms(frame: bytes) -> float:
    """Root-mean-square amplitude of a little-endian int16 PCM frame."""
    samples = array("h", frame[: len(frame) - (len(frame) % 2)])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class Endpointer:
    """Decides when a spoken turn has started and ended.

    * onset: ``min_speech_ms`` of *contiguous* loud frames
    * end:   ``end_silence_ms`` of quiet frames after onset
    * give up with no speech after ``no_speech_timeout_ms``
    * hard stop after ``max_ms`` regardless
    """

    def __init__(
        self,
        *,
        rate: int = 16000,
        frame_ms: int = 30,
        threshold: float = 500.0,
        min_speech_ms: int = 150,
        end_silence_ms: int = 700,
        no_speech_timeout_ms: int = 5000,
        max_ms: int = 12000,
    ) -> None:
        self.frame_ms = frame_ms
        self.frame_bytes = rate * frame_ms // 1000 * 2
        self.threshold = threshold
        self.min_speech_ms = min_speech_ms
        self.end_silence_ms = end_silence_ms
        self.no_speech_timeout_ms = no_speech_timeout_ms
        self.max_ms = max_ms
        self.reset()

    def reset(self) -> None:
        self._buf = bytearray()
        self.heard_speech = False
        self.done = False
        self._run_ms = 0        # contiguous loud time before onset
        self._silence_ms = 0    # quiet time since the last loud frame
        self._total_ms = 0

    def feed(self, pcm: bytes) -> list[str]:
        """Consume audio; return the events it produced (in order)."""
        events: list[str] = []
        if self.done:
            return events
        self._buf += pcm
        while len(self._buf) >= self.frame_bytes and not self.done:
            frame = bytes(self._buf[: self.frame_bytes])
            del self._buf[: self.frame_bytes]
            self._total_ms += self.frame_ms

            if frame_rms(frame) >= self.threshold:
                self._silence_ms = 0
                if not self.heard_speech:
                    self._run_ms += self.frame_ms
                    if self._run_ms >= self.min_speech_ms:
                        self.heard_speech = True
                        events.append(SPEECH_START)
            else:
                self._silence_ms += self.frame_ms
                if not self.heard_speech:
                    self._run_ms = 0

            if (
                (self.heard_speech and self._silence_ms >= self.end_silence_ms)
                or (not self.heard_speech and self._total_ms >= self.no_speech_timeout_ms)
                or self._total_ms >= self.max_ms
            ):
                self.done = True
                events.append(END)
        return events
