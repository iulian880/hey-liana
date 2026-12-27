"""Tests for the clarity curve (offline).

Run:  ../.venv/bin/python test_clarity.py            (from bridge/)
"""

from __future__ import annotations

import unittest

import numpy as np

from clarity import MUSIC_DB, ClearMusic, clear_voice, soften


def tone(hz: float, rate: int, size: float = 0.1) -> np.ndarray:
    return size * np.sin(2 * np.pi * hz * np.arange(rate) / rate)


def change(before: np.ndarray, after: np.ndarray) -> float:
    middle = slice(len(before) // 4, -len(before) // 4)
    return 20 * np.log10(after[middle].std() / before[middle].std())


class ClarityTests(unittest.TestCase):
    def test_the_high_sounds_of_a_voice_come_up_and_the_low_ones_go_down(self):
        for hz, db in ((200, -3.5), (500, 0), (2000, 6.5), (4500, 7.5)):
            self.assertAlmostEqual(change(tone(hz, 22050), clear_voice(tone(hz, 22050), 22050)), db, delta=0.3)
        self.assertEqual(len(clear_voice(np.zeros(0), 22050)), 0)

    def test_nothing_passes_the_limit_and_quiet_sound_is_left_alone(self):
        self.assertLessEqual(np.abs(soften(np.linspace(-9, 9, 999))).max(), 1)
        self.assertTrue((soften(np.array([-0.5, 0.8])) == [-0.5, 0.8]).all())

    def test_music_sounds_the_same_whatever_the_blocks(self):
        left, right = tone(200, 48000), tone(4500, 48000)
        song = (np.stack([left, right], 1) * 32767).astype("<i2").tobytes()
        whole = ClearMusic()(song)
        pieces, start = ClearMusic(), 0
        out = b""
        for size in (4, 400, 16384, len(song)):
            out += pieces(song[start:start + size])
            start += size
        self.assertEqual(out, whole)
        self.assertEqual(len(whole), len(song))
        heard = np.frombuffer(whole, "<i2").reshape(-1, 2) / 32767
        self.assertAlmostEqual(change(left, heard[:, 0]), -3.5 + MUSIC_DB, delta=0.7)
        self.assertAlmostEqual(change(right, heard[:, 1]), 7.5 + MUSIC_DB, delta=0.7)
        self.assertEqual(ClearMusic()(b""), b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
