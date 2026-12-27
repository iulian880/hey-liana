"""Tests for the command line choices of the bridge (offline).

Run:  ../.venv/bin/python test_main.py            (from bridge/)
"""

from __future__ import annotations

import unittest
from unittest import mock

import adapters
from echo_clock import EchoClock
from echo_speaker import EchoSpeaker
from get_model import model_path
from main import build_brain, build_tts, parse_args


class BrainChoiceTests(unittest.TestCase):
    def test_the_free_brain_repeats_what_it_heard_and_ignores_the_rest(self):
        mind = build_brain("fake")
        self.assertEqual(mind.reply("cât e ceasul"), "Am auzit: cât e ceasul.")
        mind.cancel()
        mind.on_turn(True)

    def test_the_paid_brain_is_built_by_the_assistant(self):
        assistant, parts = mock.Mock(), (EchoSpeaker(), EchoClock(), "192.168.1.7")
        assistant.build.return_value = mock.Mock(reply=len, cancel=print, on_turn=repr)
        with mock.patch.dict("sys.modules", assistant=assistant):
            mind = build_brain("claude", *parts)
        self.assertEqual(assistant.build.call_args.args[1:], parts)
        self.assertEqual((mind.reply, mind.cancel, mind.on_turn), (len, print, repr))


class VoiceChoiceTests(unittest.TestCase):
    def test_piper_uses_the_downloaded_voice(self):
        with mock.patch.object(adapters, "piper_voice") as piper:
            args = parse_args(["--tts", "piper", "--tts-voice", __file__])
            self.assertIs(build_tts(args), piper.return_value)
        piper.assert_called_once_with(args.tts_voice)
        self.assertEqual(parse_args(["--tts", "piper"]).tts_voice, model_path("liana"))

    def test_missing_voice_says_how_to_get_it(self):
        with self.assertRaises(SystemExit) as stop:
            build_tts(parse_args(["--tts", "piper", "--tts-voice", "/no/such/voice.onnx"]))
        self.assertIn("get_model.py liana", str(stop.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
