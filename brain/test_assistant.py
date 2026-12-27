"""Offline tests for the wiring: which tools exist with which settings.

Run:  python3 test_assistant.py            (from brain/)
"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import build, build_music, build_toolbox, sign_in
from brain import Brain


def names(toolbox):
    return {spec["name"] for spec in toolbox.specs}


class ToolboxTests(unittest.TestCase):
    def test_weather_needs_no_setup(self):
        self.assertEqual(names(build_toolbox({})), {"weather"})

    def test_pc_and_claude_code_tools_appear_with_their_backends(self):
        found = names(build_toolbox({}, pc=object(), claude=object()))
        self.assertLessEqual({"pc_media", "pc_power", "claude_sessions", "claude_task"}, found)

    def test_music_tools_appear_with_the_music(self):
        found = names(build_toolbox({}, music=mock.Mock()))
        self.assertLessEqual({"music_play", "music_control", "echo_volume"}, found)

    def test_alarms_and_timers_appear_with_the_clock(self):
        found = names(build_toolbox({}, clock=mock.Mock()))
        self.assertLessEqual({"alarm_set", "alarm_list", "timer_start", "timer_cancel"}, found)

    def test_the_pc_knows_the_running_timers(self):
        clock = mock.Mock()
        clock.timers.return_value = ["paste"]
        asked = build_toolbox({}, pc=object(), clock=clock).call("pc_power", {"action": "sleep"}).question
        self.assertIn("Cronometrele", asked)

    def test_music_needs_a_browser(self):
        with mock.patch("assistant.find_browser", return_value=None), self.assertLogs("echo.assistant", "WARNING"):
            self.assertIsNone(build_music(object()))

    def test_home_tools_need_address_and_token(self):
        both = {"HA_URL": "http://ha.local:8123", "HA_TOKEN": "secret"}
        self.assertLessEqual({"home_devices", "home_control"}, names(build_toolbox(both)))
        for env in ({"HA_URL": both["HA_URL"]}, {"HA_TOKEN": "secret"}, {**both, "HA_URL": "ha.local"}):
            with self.assertRaises(SystemExit) as stop:
                build_toolbox(env)
            self.assertNotIn("secret", str(stop.exception))


class WholeTests(unittest.TestCase):
    """Everything together, with a pretend Claude and no Echo."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name in ("clock.TIMERS_FILE", "journal.JOURNAL_FILE", "app.KEY_FILE"):
            patch = mock.patch(name, Path(folder.name) / name)
            patch.start()
            self.addCleanup(patch.stop)
        self.music = mock.Mock()
        self.music.now.return_value = None
        self.client = mock.Mock()
        self.speaker, self.echo = mock.Mock(volume=0.5), mock.Mock(connected=False)

    def build(self, music, echo_host="127.0.0.1", **env):
        with mock.patch("assistant.build_music", return_value=music), mock.patch("assistant.announce") as announce:
            built = build({"APP_PORT": "0", **env}, self.speaker, self.echo, echo_host, make_client=lambda: self.client)
        self.addCleanup(built.close)
        self.announce = announce
        return built

    def test_stopping_stops_the_answer_and_the_music(self):
        built = self.build(self.music)
        with mock.patch.object(Brain, "cancel") as cancelled:
            built.cancel()
        cancelled.assert_called_once_with()
        self.music.cancel.assert_called_once_with()
        built.on_turn(True)
        self.music.turn.assert_called_once_with(True)

    def test_a_computer_without_a_browser_has_no_music_but_works(self):
        built = self.build(None)
        built.cancel()
        built.on_turn(True)

    def test_voice_and_phone_are_two_conversations_in_one_journal(self):
        usage = SimpleNamespace(input_tokens=250_000, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        self.client.beta.messages.create.side_effect = lambda **request: SimpleNamespace(
            stop_reason="end_turn", usage=usage, content=[SimpleNamespace(type="text", text="Bine.")])
        built = self.build(self.music)
        self.assertEqual(built.reply("Ce faci?"), "Bine.")
        built.app.say("Dar tu?")
        end = time.monotonic() + 5
        while built.journal.last < 2 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual([(talk["where"], talk["said"]) for talk in built.journal.after(0)],
                         [("voice", "Ce faci?"), ("phone", "Dar tu?")])
        self.assertEqual(built.journal.spending()["today"], 2)
        voice, phone = (call.kwargs for call in self.client.beta.messages.create.call_args_list)
        self.assertEqual(len(phone["messages"]), 1)                       # it does not know the other one
        self.assertIn("aplicați", phone["messages"][0]["content"][0]["text"])
        self.assertEqual((voice["system"], voice["tools"]), (phone["system"], phone["tools"]))     # one prompt cache
        self.assertIn("phone_code", [tool["name"] for tool in voice["tools"]])

    def test_the_app_is_announced_in_the_network_of_the_echo(self):
        built = self.build(self.music)
        self.announce.assert_called_once_with("127.0.0.1", built.app.port)

    def test_a_network_that_comes_later_does_not_shut_the_phones_out(self):
        offline = mock.MagicMock()
        offline.socket.return_value.__enter__.return_value.connect.side_effect = OSError("network is unreachable")
        for host, listens in (("192.168.1.50", ""), ("127.0.0.1", "127.0.0.1"), ("localhost", "127.0.0.1")):
            with mock.patch("app.socket", offline), mock.patch("app.App.start", return_value=False) as start:
                self.build(self.music, host)
            start.assert_called_once_with(listens)

    def test_the_app_can_be_left_out(self):
        built = self.build(self.music, APP_PORT="")
        self.assertIsNone(built.app)
        self.assertNotIn("phone_code", names(built.toolbox))


class SecretsTests(unittest.TestCase):
    def test_secrets_are_hidden_from_the_programs_we_start(self):
        # Claude Code would bill the API key instead of the user's own plan.
        env = {"ANTHROPIC_API_KEY": "k", "HA_URL": "http://ha.local:8123", "HA_TOKEN": "t", "ECHO_PSK": "p", "PATH": "x"}
        seen = []
        sign_in(env, make_client=lambda: seen.append(env.get("ANTHROPIC_API_KEY")))
        self.assertEqual(seen, ["k"])                         # the brain itself still gets it
        self.assertEqual(env, {"HA_URL": "http://ha.local:8123", "PATH": "x"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
