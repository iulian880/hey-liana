"""Tests for the phone app's server: who may enter, what they see and what they may do. Only this computer is used.

Run:  python3 test_app.py            (from brain/)
"""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app
from app import App, Phones, in_romanian, phone_tool
from brain import Reply
from journal import Journal
from tools import Tool, Toolbox, ToolError


class PhonesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "phone-key.txt"
        self.now = 1000.0
        self.phones = self.again()

    def again(self):
        return Phones(self.file, clock=lambda: self.now)

    def test_the_right_code_gives_the_key_and_the_key_stays(self):
        code = self.phones.code()
        self.assertRegex(code, r"^\d{6}$")
        key = self.phones.pair(code)
        self.assertGreaterEqual(len(key), 32)
        self.assertEqual(self.again().key, key)
        self.assertEqual(self.phones.pair(code), "")                 # each code works once

    def test_a_code_is_the_same_until_it_is_used_or_old(self):
        code = self.phones.code()
        self.now += app.CODE_LASTS_S - 1
        self.assertEqual(self.phones.code(), code)
        self.now += 2
        self.assertEqual(self.phones.pair(code), "")
        with mock.patch("app.secrets.randbelow", return_value=7):
            self.assertEqual(self.phones.code(), "000007")

    def test_guessing_is_hopeless(self):
        code = self.phones.code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(app.TRIES):
            self.assertEqual(self.phones.pair(wrong), "")
        self.assertEqual(self.phones.pair(code), "")
        self.assertEqual(self.phones.code(), "")                     # and no new one for a while
        self.now += app.LOCKED_S + 1
        self.assertTrue(self.phones.pair(self.phones.code()))

    def test_without_a_code_nothing_pairs(self):
        self.assertEqual(self.phones.pair(""), "")

    def test_a_damaged_key_file_is_replaced(self):
        self.file.write_text("x\n", "utf-8")
        self.assertGreaterEqual(len(self.again().key), 32)

    def test_claude_can_say_the_code(self):
        toolbox = Toolbox([phone_tool(self.phones, "http://jarvis.local:8765")])
        said = toolbox.call("phone_code", {}).content
        self.assertIn(self.phones.code(), said)
        self.assertIn("jarvis.local:8765", said)
        self.assertNotIn(self.phones.key, said)


class FakeBrain:
    def __init__(self):
        self.go, self.late, self.asked, self.cancelled = threading.Event(), threading.Event(), [], 0
        self.answer = Reply("Bine.")

    def reply(self, words):
        self.asked.append(words)
        if words == "slow":                                          # a request to Claude that nothing can interrupt
            self.late.wait(5)
            raise OSError("late trouble")
        self.go.wait(5)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def cancel(self):
        self.cancelled += 1


class AppTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.done = []

        def run(name):
            def tool(**args):
                self.done.append((name, args))
                if args.get("name") == "Broken":
                    raise ToolError("the Echo is not connected")
                return "ok"
            return tool

        action = {"action": {"type": "string"}, "name": {"type": "string", "enum": ["Spotify", "Broken"]}}
        toolbox = Toolbox([
            Tool("pc_open", "", action, (), run("pc_open")), Tool("claude_task", "", action, (), run("claude_task")),
            Tool("pc_power", "", action, (), run("pc_power"),
                 confirm=lambda action: None if action == "lock" else "Închid calculatorul. Confirmi?")])
        self.phones = Phones(Path(folder.name) / "key.txt")
        self.journal, self.brain = Journal(Path(folder.name) / "journal.jsonl"), FakeBrain()
        self.addCleanup(self.brain.go.set)
        self.addCleanup(self.brain.late.set)
        timer = SimpleNamespace(id="1", name="paste", total=600)
        self.clock = SimpleNamespace(timers=lambda: [timer], left=lambda timer: 90, alarms=lambda: [{"id": "a", "time": "07:00"}])
        self.music = SimpleNamespace(now=lambda: {"title": "Vis"}, cancel=mock.Mock())
        self.app = App(self.phones, toolbox=toolbox, brain=self.brain, journal=self.journal, clock=self.clock, music=self.music,
                       volume=lambda: 0.4, connected=lambda: True, port=0)
        self.app.start("127.0.0.1")
        self.addCleanup(self.app.close)
        self.home = f"/{self.phones.key}/"

    def ask(self, path, body=None, *, method=None, headers=None, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        self.addCleanup(connection.close)
        data = raw if raw is not None else None if body is None else json.dumps(body)
        connection.request(method or ("GET" if data is None else "POST"), path, data, headers or {})
        answer = connection.getresponse()
        content = answer.read()
        return SimpleNamespace(status=answer.status, headers=answer.headers, content=content,
                               json=json.loads(content) if "json" in answer.headers.get("Content-Type", "") else None)

    # --- who may enter ----------------------------------------------------
    def test_the_front_door_shows_a_place_for_the_code_and_nothing_else(self):
        door = self.ask("/")
        self.assertEqual(door.status, 200)
        self.assertNotIn(self.phones.key.encode(), door.content)
        for path in ("/api/state", "/wrong/api/state", "/wrong/", "/../brain/app.py", "/%2e%2e/README.md", "/app.py"):
            self.assertEqual(self.ask(path).status, 404, path)

    def test_opening_the_door_puts_a_code_on_the_computer_not_on_the_phone(self):
        with self.assertLogs("echo.app", "WARNING") as logs:
            door = self.ask("/")
        code = self.phones.code()
        self.assertIn(code, logs.output[0])
        self.assertNotIn(code.encode(), door.content)

    def test_a_code_that_no_longer_works_is_replaced_on_the_computer(self):
        used = self.phones.code()
        self.phones.pair(used)                                                # another phone was faster
        with self.assertLogs("echo.app", "WARNING") as logs:
            self.assertEqual(self.ask("/pair", {"code": used}).status, 403)
        self.assertIn(self.phones.code(), logs.output[0])
        self.assertEqual(self.ask("/pair", {"code": self.phones.code()}).status, 200)

    def test_after_too_many_wrong_codes_nobody_is_sent_to_look_for_one(self):
        with self.assertLogs("echo.app", "WARNING"):
            for _ in range(app.TRIES + 1):
                answer = self.ask("/pair", {"code": "x"})
        self.assertRegex(answer.json["error"], "10 minute")

    def test_the_code_opens_the_app(self):
        self.assertEqual(self.ask("/pair", {"code": "12"}).status, 403)
        code = self.phones.code()
        answer = self.ask("/pair", {"code": f" {code[:3]} {code[3:]} "})       # as people type it
        self.assertEqual((answer.status, answer.json["open"]), (200, self.home))
        self.assertIn(b"<main", self.ask(self.home).content)
        moved = self.ask(self.home[:-1])
        self.assertEqual((moved.status, moved.headers["Location"]), (308, self.home))

    def test_no_other_site_can_use_a_browser_of_the_house(self):
        for host in ("evil.example", "evil.example:8765", ""):
            self.assertEqual(self.ask("/", headers={"Host": host}).status, 403, host)
        for host in ("jarvis.local:8765", "192.168.1.5:8765", "localhost"):
            self.assertEqual(self.ask("/", headers={"Host": host}).status, 200, host)
        page = self.ask(self.home)
        self.assertIn("default-src 'none'", page.headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])
        self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")         # the key is in the address
        self.assertEqual(self.ask(self.home + "api/state").headers["Cache-Control"], "no-store")

    def test_only_the_house_may_enter(self):
        self.assertTrue(all(map(app.is_near, ("127.0.0.1", "192.168.1.20", "10.0.0.3", "172.16.4.4", "169.254.1.1"))))
        self.assertFalse(any(map(app.is_near, ("8.8.8.8", "81.196.1.1", "100.64.0.1", ""))))
        with mock.patch("app.is_near", return_value=False):
            self.assertEqual(self.ask("/").status, 403)

    def test_requests_that_make_no_sense_are_refused(self):
        do = self.home + "api/do"
        for raw in ("", "{", "[]", '"x"', "x" * 20_000):
            self.assertEqual(self.ask(do, raw=raw, method="POST").status, 400, raw[:5])
        self.assertEqual(self.ask(do, {"tool": 5}).status, 400)
        self.assertEqual(self.ask(do, {"tool": "pc_open", "args": []}).status, 400)
        self.assertEqual(self.ask(do).status, 404)
        self.assertEqual(self.ask("/", method="DELETE").status, 501)
        self.assertEqual(self.done, [])

    # --- what they see ------------------------------------------------------
    def test_the_state_of_the_house(self):
        self.journal.spent(0.25)
        state = self.ask(self.home + "api/state").json
        self.assertEqual((state["echo"], state["volume"], state["music"], state["busy"], state["talk"]),
                         (True, 0.4, {"title": "Vis"}, False, 0))
        self.assertEqual(state["timers"], [{"id": "1", "name": "paste", "total": 600, "left": 90}])
        self.assertEqual(state["spent"], {"today": 0.25, "month": 0.25})
        self.assertEqual(state["apps"], ["Spotify", "Broken"])
        self.assertEqual(state["can"], {"music": True, "pc": True})
        self.assertEqual(self.ask(self.home + "api/alarms").json, {"alarms": [{"id": "a", "time": "07:00"}]})

    def test_alarms_of_an_echo_that_is_away(self):
        self.clock.alarms = mock.Mock(side_effect=ToolError("the Echo is not connected"))
        self.assertEqual(self.ask(self.home + "api/alarms").json, {"error": "Boxa nu e conectată."})

    def test_every_file_of_the_page_is_served(self):
        page = self.ask(self.home).content.decode()
        for name, kind in (("app.css", "text/css"), ("app.js", "text/javascript"), ("icon-180.png", "image/png"),
                           ("app.webmanifest", "application/manifest+json")):
            self.assertIn(name, page)
            answer = self.ask(self.home + name)
            self.assertEqual((answer.status, answer.headers.get_content_type()), (200, kind), name)
        manifest = json.loads(self.ask(self.home + "app.webmanifest").content)
        self.assertEqual((manifest["start_url"], manifest["display"]), (".", "standalone"))
        for icon in manifest["icons"]:
            self.assertEqual(self.ask(self.home + icon["src"]).status, 200)

    # --- what they may do ---------------------------------------------------
    def test_a_button_runs_its_tool(self):
        self.assertEqual(self.ask(self.home + "api/do", {"tool": "pc_open", "args": {"name": "Spotify"}}).json, {"done": "ok"})
        self.assertEqual(self.done, [("pc_open", {"name": "Spotify"})])

    def test_a_risky_button_asks_first(self):
        do = self.home + "api/do"
        off = {"tool": "pc_power", "args": {"action": "shutdown"}}
        self.assertEqual(self.ask(do, off).json, {"question": "Închid calculatorul. Confirmi?"})
        self.assertEqual(self.done, [])
        self.assertEqual(self.ask(do, {**off, "confirmed": True}).json, {"done": "ok"})
        self.ask(do, {"tool": "pc_power", "args": {"action": "lock"}})
        self.assertEqual(len(self.done), 2)
        self.ask(do, {**off, "confirmed": "yes"})                             # only a real yes
        self.assertEqual(len(self.done), 2)

    def test_what_has_no_button_cannot_be_done(self):
        answer = self.ask(self.home + "api/do", {"tool": "claude_task", "args": {}, "confirmed": True})
        self.assertEqual((answer.status, self.done), (404, []))

    def test_trouble_is_told_in_romanian(self):
        answer = self.ask(self.home + "api/do", {"tool": "pc_open", "args": {"name": "Broken"}})
        self.assertEqual(answer.json, {"error": "Boxa nu e conectată."})
        for text, said in (("Error: Google asks for consent in the music window", "Google"),
                           ("Error: nothing found for this song", "Nu am găsit"), ("Error: strange", "Nu a mers")):
            self.assertIn(said, in_romanian(text))

    # --- talking to Claude --------------------------------------------------
    def talks(self, count):
        end = time.monotonic() + 5
        while self.journal.last < count and time.monotonic() < end:
            time.sleep(0.01)
        return self.ask(self.home + "api/talk?after=0").json["talk"]

    def test_a_message_is_answered_while_the_phone_does_other_things(self):
        self.assertEqual(self.ask(self.home + "api/say", {"words": " Ce faci? "}).status, 202)
        self.assertTrue(self.ask(self.home + "api/state").json["busy"])
        self.assertEqual(self.ask(self.home + "api/say", {"words": "Alo?"}).status, 409)      # one at a time
        self.brain.go.set()
        [talk] = self.talks(1)
        self.assertEqual((talk["where"], talk["said"], talk["answer"], talk["asks"]), ("phone", "Ce faci?", "Bine.", False))
        self.assertEqual((self.brain.asked, self.ask(self.home + "api/state").json["busy"]), (["Ce faci?"], False))
        self.assertEqual(self.ask(self.home + "api/talk?after=1").json["talk"], [])

    def test_an_answer_can_be_stopped(self):
        self.ask(self.home + "api/say", {"words": "slow"})
        self.ask(self.home + "api/stop", {})
        self.assertEqual((self.brain.cancelled, self.talks(1)[0]["answer"]), (1, app.STOPPED))
        self.music.cancel.assert_called_once_with()                           # it may be looking for a song

        self.assertFalse(self.ask(self.home + "api/state").json["busy"])      # at once, not when the request ends
        self.assertEqual(self.ask(self.home + "api/say", {"words": "Alo?"}).status, 202)
        with self.assertNoLogs("echo.app", "ERROR"):
            self.brain.late.set()
            self.brain.go.set()
            self.assertEqual([talk["answer"] for talk in self.talks(2)], [app.STOPPED, "Bine."])
            time.sleep(0.1)
        self.assertEqual(self.journal.last, 2)

    def test_stop_with_nothing_to_stop_leaves_the_music_of_others_alone(self):
        self.ask(self.home + "api/stop", {})
        self.assertEqual((self.brain.cancelled, self.music.cancel.called), (0, False))

    def test_claude_out_of_reach(self):
        self.brain.answer = OSError("offline")
        self.brain.go.set()
        with self.assertLogs("echo.app", "ERROR"):
            self.ask(self.home + "api/say", {"words": "Alo?"})
            self.assertEqual(self.talks(1)[0]["answer"], app.UNREACHABLE)
        self.assertFalse(self.ask(self.home + "api/state").json["busy"])

    def test_empty_and_endless_messages_are_refused(self):
        for words in ("", "   ", "x" * (app.LONGEST_WORDS + 1), 5, None):
            self.assertEqual(self.ask(self.home + "api/say", {"words": words}).status, 400)
        self.assertEqual(self.ask(self.home + "api/talk?after=x").status, 400)
        self.assertEqual(self.brain.asked, [])

    # --- the server itself ----------------------------------------------------
    def test_a_phone_that_hangs_up_leaves_no_noise_on_the_screen(self):
        with contextlib.redirect_stderr(io.StringIO()) as noise:
            for _ in range(3):
                rude = socket.create_connection(("127.0.0.1", self.app.port))
                rude.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                rude.sendall(f"GET {self.home}api/state HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                time.sleep(0.1)
                rude.close()                                                  # a reset, with the answer unread
            time.sleep(0.2)
        self.assertEqual(noise.getvalue(), "")
        self.assertEqual(self.ask("/").status, 200)

    def test_a_port_that_is_taken_leaves_the_assistant_without_the_app(self):
        second = App(self.phones, toolbox=Toolbox(), brain=self.brain, journal=self.journal, clock=self.clock, music=None,
                     volume=lambda: None, connected=lambda: False, port=self.app.port)
        with self.assertLogs("echo.app", "WARNING"):
            self.assertFalse(second.start("127.0.0.1"))
        second.close()


class AnnounceTests(unittest.TestCase):
    """The name jarvis.local, while the network comes, goes and changes."""

    def setUp(self):
        self.address, self.radios = "127.0.0.1", []
        for name, stand_in in (("app.own_address", lambda towards: self.address), ("app._register", self.register)):
            patch = mock.patch(name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def register(self, address, port):
        self.radios.append(mock.Mock(address=address, port=port))
        return self.radios[-1]

    def wait(self, ready):
        end = time.monotonic() + 3
        while not ready() and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(ready())

    def test_the_name_follows_this_pc_from_network_to_network(self):
        quiet = app.announce("192.168.1.50", 8765, every=0.01)
        time.sleep(0.05)
        self.assertEqual(self.radios, [])                            # the network is not there yet
        with self.assertLogs("echo.app", "WARNING") as logs:
            self.address = "192.168.1.5"
            self.wait(lambda: len(self.radios) == 1)
            self.wait(lambda: logs.output)
        self.assertRegex(logs.output[0], "jarvis.local:8765.*192.168.1.5:8765")
        time.sleep(0.05)
        self.assertEqual(len(self.radios), 1)
        self.address = "192.168.1.9"                                  # the router gave it another one
        self.wait(lambda: len(self.radios) == 2)
        self.radios[0].close.assert_called_once_with()
        quiet()
        self.radios[1].close.assert_called_once_with()
        self.assertEqual([radio.address for radio in self.radios], ["192.168.1.5", "192.168.1.9"])

    def test_with_a_simulator_the_name_leads_to_this_computer(self):
        quiet = app.announce("127.0.0.1", 1, every=0.01)
        self.wait(lambda: self.radios)
        quiet()
        self.assertEqual(self.radios[0].address, "127.0.0.1")

    def test_without_the_name_the_address_still_works(self):
        with mock.patch("app._register", side_effect=OSError("no")), self.assertLogs("echo.app", "WARNING") as logs:
            self.address = "192.168.1.5"
            quiet = app.announce("192.168.1.50", 1, every=0.01)
            self.wait(lambda: len(logs.output) == 2)
            time.sleep(0.05)
            quiet()
        self.assertEqual(len(logs.output), 2)
        self.assertRegex(" ".join(logs.output), "192.168.1.5.*does not work")


if __name__ == "__main__":
    unittest.main()
