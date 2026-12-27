"""Tests for the checks the installer runs (offline).

Run:  ../.venv/bin/python test_checks.py            (from windows/)
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import checks
from music import State


def printed(check, *args, **kwargs) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        check(*args, **kwargs)
    return out.getvalue()


class FakePC:
    def __init__(self):
        self.log = []

    def press(self, key, times=1):
        self.log.append(key)

    def open(self, target):
        self.log.append(target)


class FakeSTT:
    device = "vulkan: AMD Radeon RX 9070 XT"

    def __init__(self, heard):
        self.heard = heard

    def load(self): ...

    def reset(self): ...

    def feed(self, pcm): ...

    def finish(self):
        return self.heard


class FakeWindow:
    """A page that asks for consent, then plays a tone in real time."""

    def __init__(self, consent=0, level=1000, account="premium"):
        self.account = lambda: account
        self.hosts = [""] + ["consent.youtube.com"] * consent
        self.level, self.playing, self.closed, self.on_sound = level, threading.Event(), False, None
        threading.Thread(target=self._play, daemon=True).start()

    def _play(self):
        block = self.level.to_bytes(2, "little") * 960                 # 10 ms
        due = time.monotonic()
        while not self.closed:
            if self.playing.is_set():
                self.on_sound(block)
            due += 0.01
            time.sleep(max(0.0, due - time.monotonic()))

    def is_open(self):
        return not self.closed

    def open(self, url):
        self.url = url

    def state(self):
        host = self.hosts.pop(0) if self.hosts else "music.youtube.com"
        return State(host=host, playing="watch" in self.url, time=1, id="1", title="Vis", artist="Cineva")

    def hold(self, from_start=False):
        self.playing.clear()

    def go(self):
        self.playing.set()

    def close(self):
        self.closed = True


class MusicTests(unittest.TestCase):
    def check(self, window, allowed=True, network="Private"):
        def make(on_sound):
            window.on_sound = on_sound
            return window

        answers = list(allowed) if isinstance(allowed, tuple) else [allowed]
        self.addCleanup(window.close)
        catalogue = SimpleNamespace(find=lambda kind, query: (query, "https://music.youtube.com/watch?list=x"))
        return printed(checks.music, make_window=make, catalogue=catalogue, seconds=0.5, patience_s=1, look_every_s=0.01,
                       here="127.0.0.1", network=lambda address: network,
                       allowed=allowed if callable(allowed) else
                       lambda kind: answers.pop(0) if len(answers) > 1 else answers[0])

    def test_the_music_goes_the_whole_way_to_the_address_the_echo_will_use(self):
        window = FakeWindow()
        out = self.check(window)
        self.assertRegex(out, r"muzica: Vis, Cineva, 0\.\d s de sunet în 0\.\d s")
        self.assertIn("paravan: lasă boxa să ia muzica", out)
        self.assertNotIn("ACUM", out)
        self.assertNotIn("DE FĂCUT", out)
        self.assertTrue(window.closed)

    def test_the_person_answers_google_and_is_told_so_once(self):
        window = FakeWindow(consent=5)
        self.assertEqual(self.check(window).count("ACUM: Google"), 1)
        window = FakeWindow(consent=100_000)
        with self.assertRaisesRegex(SystemExit, "Google"):
            self.check(window)
        self.assertTrue(window.closed)

    def test_it_says_whether_there_will_be_advertisements(self):
        self.assertIn("cont YouTube: Premium", self.check(FakeWindow()))
        for account in ("free", "none"):
            out = self.check(FakeWindow(account=account))
            self.assertRegex(out, "cont YouTube: .*reclame")
            self.assertRegex(out, "DE FĂCUT: .*CONECTEAZA-YOUTUBE.cmd")

    def test_silence_is_not_music(self):
        with self.assertRaisesRegex(SystemExit, "liniște"):
            self.check(FakeWindow(level=0))

    def test_the_person_answers_windows(self):
        out = self.check(FakeWindow(), allowed=(None, None, True))
        self.assertEqual(out.count("ACUM: "), 1)
        self.assertNotIn("DE FĂCUT", out)

    def test_what_still_keeps_the_echo_out_is_left_to_the_person(self):
        self.assertRegex(self.check(FakeWindow(), allowed=False), r"paravan: blochează.*\n(.*\n)*DE FĂCUT: .*Python")
        self.assertRegex(self.check(FakeWindow(), allowed=None), r"paravan: nicio regulă.*\n(.*\n)*DE FĂCUT: .*Python")

    def test_a_home_network_that_windows_calls_public(self):
        only_private = lambda kind: True if kind == "Private" else None
        out = self.check(FakeWindow(), network="Public", allowed=only_private)
        self.assertRegex(out, r"rețeaua: Public\n(.*\n)*DE FĂCUT: .*privat")
        self.assertIn("paravan: lasă boxa", out)
        self.assertNotIn("DE FĂCUT", self.check(FakeWindow(), network="Public"))           # allowed there too

    def test_a_pc_without_a_browser_says_so(self):
        with mock.patch.object(checks, "find_browser", lambda: None), self.assertRaisesRegex(SystemExit, "Chrome"):
            printed(checks.music)


class AccountTests(unittest.TestCase):
    def test_the_person_signs_in_and_closes_the_window(self):
        window = mock.Mock()
        out = printed(checks.account, make_window=lambda on_sound: window)
        window.sign_in.assert_called_once_with()
        self.assertRegex(out, "ACUM: .*închide")

    def test_what_went_wrong_is_said_plainly(self):
        window = mock.Mock()
        window.sign_in.side_effect = checks.ToolError("left open")
        with self.assertRaisesRegex(SystemExit, "left open"):
            printed(checks.account, make_window=lambda on_sound: window)


class ChecksTests(unittest.TestCase):
    def test_the_volume_ends_where_it_was_and_nothing_is_locked_or_shut_down(self):
        pc = FakePC()
        printed(checks.windows, pc=pc)
        self.assertEqual(pc.log, [checks.VOLUME_DOWN, checks.VOLUME_UP, "calc"])

    def test_the_echo_gets_the_time_zone_of_this_pc(self):
        self.assertIn("ora boxei: ", printed(checks.clock, "EET-2EEST,M3.5.0/3,M10.5.0/4", -7200))
        for zone in ("", "GMT0", "Europe"):                                     # none, another one, not one at all
            with self.subTest(zone=zone), self.assertRaisesRegex(SystemExit, "fusul orar"):
                checks.clock(zone, -7200)

    def test_the_time_zone_of_this_computer_can_be_read(self):
        self.assertIn("ora boxei: ", printed(checks.clock))

    def test_the_whole_way_from_question_to_voice(self):
        tts = lambda text: iter([b"\0\0" * 1600] * 3)
        out = printed(checks.chain, stt=FakeSTT("Cât e ceasul?"), tts=tts)
        self.assertIn("auzit: Cât e ceasul?", out)
        self.assertIn("AMD Radeon RX 9070 XT", out)
        with self.assertRaises(SystemExit):
            printed(checks.chain, stt=FakeSTT("Pisica doarme."), tts=tts)

    def test_the_voice_is_saved_and_played(self):
        with tempfile.TemporaryDirectory() as folder:
            played, path = [], Path(folder) / "voce.wav"
            printed(checks.voice, tts=lambda text: iter([b"\1\0" * 16000]), play=played.append, path=path)
            self.assertEqual(played, [path])
            self.assertGreater(path.stat().st_size, 32000)

    def test_a_voice_that_makes_no_sound_fails(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(SystemExit):
            printed(checks.voice, tts=lambda text: iter([]), play=None, path=Path(folder) / "voce.wav")

    def test_claude_code_reports_only_counts_and_the_sign_in(self):
        out = printed(checks.claude, sessions=lambda: ["Titlu secret"] * 3, login=lambda: "claude.ai")
        self.assertIn("sesiuni găsite: 3", out)
        self.assertIn("conectat: da", out)
        self.assertNotIn("DE FĂCUT", out)
        self.assertNotIn("secret", out)
        for login in ("none", "api_key"):                      # a Console account is not the plan
            out = printed(checks.claude, sessions=lambda: [], login=lambda: login)
            self.assertIn(f"conectat: nu ({login})", out)
            self.assertIn("DE FĂCUT", out)
            self.assertIn("auth login", out)

    def test_the_sign_in_command_works_from_any_folder(self):
        self.assertIn(str(checks.ROOT), checks.login_command())
        self.assertTrue(checks.login_command(Path("/a b")).startswith('& "'))         # PowerShell, with spaces
        self.assertFalse(checks.login_command(Path("/ab")).startswith("&"))

    def test_a_pc_without_sound_does_not_fail_the_voice(self):
        def no_device(name, flags):
            raise RuntimeError("Failed to play sound")
        silent = SimpleNamespace(PlaySound=no_device, SND_FILENAME=0)
        with mock.patch.dict(sys.modules, winsound=silent), mock.patch.object(sys, "platform", "win32"):
            self.assertIn("mostra-liana.wav", printed(checks.play_on_this_pc, Path("mostra-liana.wav")))


if __name__ == "__main__":
    unittest.main()
