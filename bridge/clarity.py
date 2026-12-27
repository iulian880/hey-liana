"""Makes up for what the Echo Dot's small speaker loses.

Measured on our Echo with its own microphones, Amazon's speaker filter included: what lies above 900 Hz
comes out 7 to 12 dB weaker than the middle, which sounds muffled. This curve gives most of it back.
"""

from __future__ import annotations

from typing import Any

HZ = (60, 110, 200, 320, 500, 800, 1200, 2000, 3000, 4500, 8000, 24000)
DB = (-6, -4, -3.5, -2, 0, 3, 6, 6.5, 4.5, 7.5, 8, 6)
TAPS = 1025                                              # 21 ms at 48 kHz, half of it delay
MUSIC_DB = -5                                            # room for the boost: songs already fill the whole range


def gain(hz: Any) -> Any:
    import numpy as np

    return 10 ** (np.interp(np.log(np.maximum(hz, 1)), np.log(HZ), DB) / 20)


def soften(sound: Any, knee: float = 0.8) -> Any:
    """Bends what goes over the knee instead of cutting it; nothing passes 1."""
    import numpy as np

    size = np.abs(sound)
    return np.where(size <= knee, sound, np.sign(sound) * (knee + (1 - knee) * np.tanh((size - knee) / (1 - knee))))


def clear_voice(sound: Any, rate: int) -> Any:
    """A whole sentence, samples from -1 to 1."""
    import numpy as np

    if not len(sound):
        return sound
    size = len(sound) + rate // 20                       # silence at the end, so that it does not wrap to the start
    return soften(np.fft.irfft(np.fft.rfft(sound, size) * gain(np.fft.rfftfreq(size, 1 / rate)), size)[: len(sound)])


class ClearMusic:
    """The same curve for a stream of 16-bit stereo blocks of any length."""

    def __init__(self, rate: int = 48000, channels: int = 2) -> None:
        import numpy as np

        grid = np.fft.rfftfreq(TAPS - 1, 1 / rate)
        middle = np.fft.fftshift(np.fft.irfft(gain(grid) * 10 ** (MUSIC_DB / 20), TAPS - 1))
        self._taps = np.append(middle, 0) * np.hanning(TAPS)
        self._channels = channels
        self.reset()

    def reset(self) -> None:
        import numpy as np

        self._before = np.zeros((TAPS - 1, self._channels))

    def __call__(self, block: bytes) -> bytes:
        import numpy as np

        sound = np.frombuffer(block, "<i2").reshape(-1, self._channels) / 32768
        if not len(sound):
            return block
        whole = np.concatenate([self._before, sound])
        self._before = whole[-(TAPS - 1):]
        size = 1 << (len(whole) + TAPS - 2).bit_length()
        out = np.fft.irfft(np.fft.rfft(whole, size, axis=0) * np.fft.rfft(self._taps, size)[:, None], size, axis=0)
        return (soften(out[TAPS - 1:len(whole)]) * 32767).astype("<i2").tobytes()
