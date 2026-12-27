"""Tests for the energy-based endpointer (bridge/vad.py). Offline, stdlib only.

Run:  python3 test_vad.py            (from bridge/)
"""

from __future__ import annotations

import math
import unittest
from array import array

from vad import END, SPEECH_START, Endpointer, frame_rms

RATE = 16000


def tone(ms: int, amp: int = 8000) -> bytes:
    n = RATE * ms // 1000
    return array("h", (int(amp * math.sin(2 * math.pi * 440 * i / RATE)) for i in range(n))).tobytes()


def silence(ms: int) -> bytes:
    return bytes(RATE * ms // 1000 * 2)


class FrameRmsTests(unittest.TestCase):
    def test_silence_is_zero(self):
        self.assertEqual(frame_rms(silence(30)), 0.0)

    def test_constant_level(self):
        self.assertAlmostEqual(frame_rms(array("h", [1000] * 480).tobytes()), 1000.0)

    def test_odd_byte_is_ignored(self):
        self.assertAlmostEqual(frame_rms(array("h", [300] * 4).tobytes() + b"\x7f"), 300.0)


class EndpointerTests(unittest.TestCase):
    def test_onset_needs_min_speech(self):
        ep = Endpointer()                         # min_speech_ms=150
        self.assertEqual(ep.feed(tone(120)), [])
        self.assertFalse(ep.heard_speech)
        self.assertEqual(ep.feed(tone(60)), [SPEECH_START])
        self.assertTrue(ep.heard_speech)

    def test_short_bursts_do_not_count_as_speech(self):
        ep = Endpointer()
        for _ in range(5):                        # clicks: 90 ms loud, 90 ms quiet
            self.assertEqual(ep.feed(tone(90) + silence(90)), [])
        self.assertFalse(ep.heard_speech)

    def test_end_after_trailing_silence(self):
        ep = Endpointer()                         # end_silence_ms=700
        ep.feed(tone(300))
        self.assertEqual(ep.feed(silence(600)), [])
        self.assertEqual(ep.feed(silence(120)), [END])
        self.assertTrue(ep.done)

    def test_pause_inside_speech_does_not_end(self):
        ep = Endpointer()
        ep.feed(tone(300))
        self.assertEqual(ep.feed(silence(500) + tone(300) + silence(500)), [])
        self.assertFalse(ep.done)

    def test_no_speech_timeout(self):
        ep = Endpointer(no_speech_timeout_ms=900)
        self.assertEqual(ep.feed(silence(870)), [])
        self.assertEqual(ep.feed(silence(60)), [END])
        self.assertFalse(ep.heard_speech)

    def test_max_length_hard_stop(self):
        ep = Endpointer(max_ms=1200)
        events = ep.feed(tone(1500))
        self.assertEqual(events, [SPEECH_START, END])

    def test_feed_after_done_is_inert(self):
        ep = Endpointer(no_speech_timeout_ms=300)
        ep.feed(silence(400))
        self.assertEqual(ep.feed(tone(500)), [])

    def test_chunk_size_does_not_matter(self):
        audio = tone(400) + silence(800)
        whole = Endpointer().feed(audio)
        ep = Endpointer()
        pieces: list[str] = []
        for i in range(0, len(audio), 100):       # 100-byte (non-frame-aligned) chunks
            pieces += ep.feed(audio[i : i + 100])
        self.assertEqual(whole, [SPEECH_START, END])
        self.assertEqual(pieces, whole)

    def test_reset_starts_over(self):
        ep = Endpointer()
        ep.feed(tone(300) + silence(800))
        ep.reset()
        self.assertFalse(ep.done)
        self.assertFalse(ep.heard_speech)
        self.assertEqual(ep.feed(tone(200)), [SPEECH_START])


if __name__ == "__main__":
    unittest.main(verbosity=2)
