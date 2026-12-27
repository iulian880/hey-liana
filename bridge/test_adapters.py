"""Tests for the local STT and TTS adapters, with fake engines (no download, no inference).

Run:  ../.venv/bin/python test_adapters.py            (from bridge/; needs numpy)
"""

from __future__ import annotations

import unittest
from array import array
from types import SimpleNamespace

import numpy as np

from adapters import RATE, VOICE_GAIN, LocalSTT, piper_voice, resample
from clarity import gain


class FakeSession:
    """Same call shape as transcribe_cpp.Session.run()."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[tuple] = []

    def run(self, pcm, **options):
        self.calls.append((pcm, options))
        return SimpleNamespace(text=self.text)


def build(text=" Cât e ceasul?", warm_up=False, **kwargs):
    session = FakeSession(text)
    loads: list[tuple] = []

    def loader(path: str, backend: str):
        loads.append((path, backend))
        return session, "fake device"

    return LocalSTT("model.gguf", loader=loader, warm_up=warm_up, **kwargs), session, loads


class LocalSTTTests(unittest.TestCase):
    def test_pcm_becomes_normalised_float32(self):
        stt, session, _ = build()
        stt.feed(array("h", [0, 16384]).tobytes())
        stt.feed(array("h", [-32768]).tobytes())
        self.assertEqual(stt.finish(), "Cât e ceasul?")
        audio, _ = session.calls[0]
        self.assertEqual(str(audio.dtype), "float32")
        self.assertEqual(audio.tolist(), [0.0, 0.5, -1.0])

    def test_language_is_pinned_and_auto_means_detect(self):
        for given, passed in (("ro", "ro"), ("auto", None)):
            stt, session, _ = build(language=given)
            stt.feed(bytes(320))
            stt.finish()
            self.assertEqual(session.calls[0][1]["language"], passed)

    def test_reset_drops_previous_turn(self):
        stt, session, _ = build()
        stt.feed(array("h", [1000] * 100).tobytes())
        stt.reset()
        stt.feed(bytes(20))
        stt.finish()
        self.assertEqual(len(session.calls[0][0]), 10)

    def test_half_a_sample_at_the_end_is_dropped(self):
        stt, session, _ = build()
        stt.feed(bytes(21))
        stt.finish()
        self.assertEqual(len(session.calls[0][0]), 10)

    def test_no_audio_never_reaches_the_model(self):
        stt, session, _ = build()
        self.assertEqual(stt.finish(), "")
        self.assertEqual(session.calls, [])

    def test_model_loads_once_with_the_chosen_backend(self):
        stt, _, loads = build(backend="vulkan")
        self.assertEqual(loads, [])               # constructing is free
        stt.load()
        self.assertEqual(stt.device, "fake device")
        stt.feed(bytes(320))
        stt.finish()
        self.assertEqual(loads, [("model.gguf", "vulkan")])

    def test_warm_up_runs_once_and_does_not_leak_into_a_turn(self):
        stt, session, _ = build(warm_up=True)
        stt.load()
        self.assertEqual(len(session.calls), 1)   # GPU shaders compile now, not mid-question
        stt.feed(bytes(320))
        stt.finish()
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(len(session.calls[1][0]), 160)


def tone(freq: float, rate: int, seconds: float = 1.0):
    return 0.5 * np.sin(2 * np.pi * freq * np.arange(int(rate * seconds)) / rate).astype(np.float32)


def loudest(samples, rate: int) -> float:
    """The strongest frequency in a sound."""
    return float(np.argmax(np.abs(np.fft.rfft(samples))) * rate / len(samples))


class ResampleTests(unittest.TestCase):
    def test_pitch_length_and_loudness_stay_the_same(self):
        out = resample(tone(440, 22050), 22050)
        self.assertEqual(len(out), RATE)
        self.assertAlmostEqual(loudest(out, RATE), 440, delta=2)
        self.assertAlmostEqual(float(np.abs(out).max()), 0.5, delta=0.02)

    def test_sounds_the_echo_cannot_play_do_not_come_back_as_whistles(self):
        out = resample(tone(9000, 22050), 22050)        # would fold back to 7000 Hz
        self.assertLess(float(np.abs(out).max()), 0.02)

    def test_no_sound(self):
        self.assertEqual(len(resample(np.zeros(0, np.float32), 22050)), 0)


class PiperTests(unittest.TestCase):
    def build(self, *sentences, rate=22050):
        self.loads: list[str] = []
        self.texts: list[str] = []

        def synthesize(text):
            self.texts.append(text)
            return [SimpleNamespace(audio_float_array=s, sample_rate=rate) for s in sentences]

        def loader(path):
            self.loads.append(path)
            return SimpleNamespace(synthesize=synthesize)

        return piper_voice("mihai.onnx", loader=loader)

    def spoken(self, tts, text="Bună."):
        return np.frombuffer(b"".join(tts(text)), dtype="<i2")

    def test_voice_is_loaded_before_the_first_answer_and_only_once(self):
        tts = self.build(tone(440, 22050))
        self.assertEqual(self.loads, ["mihai.onnx"])
        self.spoken(tts, "Unu.")
        self.spoken(tts, "Doi.")
        self.assertEqual(self.loads, ["mihai.onnx"])
        self.assertEqual(self.texts[-2:], ["Unu.", "Doi."])

    def test_speech_arrives_at_the_rate_of_the_echo(self):
        pcm = self.spoken(self.build(tone(440, 22050)))
        self.assertAlmostEqual(loudest(pcm[:RATE], RATE), 440, delta=2)
        self.assertAlmostEqual(np.abs(pcm[RATE // 4:-RATE // 4].astype(int)).max() / 32767, 0.5 * VOICE_GAIN * gain(440), delta=0.02)

    def test_foreign_names_reach_the_voice_in_sounds(self):
        self.spoken(self.build(tone(440, 22050)), "Pornesc Spotify? Spune da.")
        self.assertEqual(self.texts, ["Pornesc [[spˈotifaɪ?]]", "Spune da."])

    def test_sentences_follow_in_order_without_an_extra_pause(self):
        # The voice itself leaves about half a second between sentences.
        pcm = self.spoken(self.build(tone(440, 22050, 0.5), tone(880, 22050, 0.5)))
        self.assertEqual(len(pcm), RATE)
        self.assertAlmostEqual(loudest(pcm[:RATE // 2], RATE), 440, delta=3)
        self.assertAlmostEqual(loudest(pcm[RATE // 2:], RATE), 880, delta=3)

    def test_too_loud_is_cut_not_wrapped_around(self):
        pcm = self.spoken(self.build(tone(500, 16000) * 6, rate=16000)).astype(int)
        self.assertGreater(pcm.max(), 32000)
        self.assertLess(np.abs(np.diff(pcm)).max(), 40000)               # wrapping around jumps by 65535


if __name__ == "__main__":
    unittest.main(verbosity=2)
