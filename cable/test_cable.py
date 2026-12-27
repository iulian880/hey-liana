"""Tests for the Echo on a cable (offline; adb and the Echo are pretended).

Run:  python3 test_cable.py            (from cable/)
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cable
from cable import BUILD, DEVICE, FILES, STATE, THERE, Adb, Trouble, files, look, off, problem, put, start, talk

GOOD = {"root": "0", "device": DEVICE, "build": BUILD, "boot": "b1", "why": "", "up_s": "300", "selinux": "Enforcing", "state": "",
        "official": "0", "permanent": "0", "trial": "0", "system": "ext4 ro,seclabel,noatime", "mnt": "tmpfs", "free_kb": "250000",
        "running": "0"}


class FakeEcho:
    """Answers adb's commands from a dictionary of files, like an Echo with nothing installed."""

    def __init__(self, devices="G0\tdevice", start_says="READY after 3 s", spoil=(), **about):
        self.about, self.devices, self.start_says, self.spoil = {**GOOD, **about}, devices, start_says, set(spoil)
        self.files: dict[str, bytes] = {}
        self.commands: list[list[str]] = []
        self.gone = 0                                                   # how many looks fail while it restarts

    def run(self, command, *, input=b"", capture_output=True, timeout=0):
        args = command[1:]
        if args[:1] == ["-s"]:
            args = args[2:]
        self.commands.append(args)
        try:
            return SimpleNamespace(returncode=0, stdout=self.answer(args, input).encode(), stderr=b"")
        except LookupError as gone:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=str(gone).encode())

    def answer(self, args, data):
        what = args[0]
        if what == "devices":
            return f"List of devices attached\n{self.devices}\n\n"
        if what == "push":
            name = args[2].removeprefix(f"{THERE}/")
            self.files[name] = b"spoiled" if name in self.spoil else Path(args[1]).read_bytes()
        elif what == "forward":
            return "" if args[1] == "--remove" else "50123\n"
        elif what == "reboot":
            self.files.clear()
            self.about.update(running="0", selinux="Enforcing", trial="0", boot=self.about["boot"] + "+")
        elif what == "shell":
            return self.shell(args[1], data)
        return ""

    def shell(self, line, data):
        if self.gone:
            self.gone -= 1
            raise LookupError("device 'G0' not found")
        if line == cable.LOOK:
            return "".join(f"{name}={value}\r\n" for name, value in self.about.items())
        if "sha1sum" in line:
            return "".join(f"{hashlib.sha1(content).hexdigest()}  {name}\n" for name, content in self.files.items())
        if "start.sh" in line:
            self.about.update(running="1", selinux="Permissive", trial="1")
            return self.start_says
        if "cat > " in line:
            self.files[line.rpartition("/")[2]] = data
        elif line == f"cat {STATE}/psk":
            return self.files["psk"].decode()
        elif line.endswith(f"cat {THERE}/echod.log"):
            return "what it told" if self.about["trial"] == "1" else ""
        return ""

    def adb(self):
        return Adb(["adb"], "G0", self.run)

    def did(self, what):
        return [args for args in self.commands if args[0] == what]


def quiet(action, *args, **options):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = action(*args, **options)
    return result, out.getvalue()


class CableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.echod = Path(tmp.name) / "echod"
        self.echod.write_bytes(b"the program")
        self.log = Path(tmp.name) / "echod.log"
        for patch in (mock.patch.object(cable, "fetch", lambda model, folder: self.echod), mock.patch.object(cable, "LOG", self.log)):
            patch.start()
            self.addCleanup(patch.stop)

    # --- which device -------------------------------------------------------
    def test_the_only_ready_device_is_used(self):
        fake = FakeEcho("G0\tdevice\nXX\toffline")
        fake.adb().only(wait=lambda _: None)("reboot")
        self.assertEqual(fake.commands[-1], ["reboot"])

    def test_every_other_situation_is_explained(self):
        for devices, told in (("", "nu văd boxa"), ("G0\tunauthorized", "nu primește încă acest PC"),
                              ("G0\toffline", "nu răspunde încă"), ("G0\tdevice\nG1\tdevice", "mai multe aparate")):
            with self.subTest(devices), self.assertRaisesRegex(Trouble, told):
                FakeEcho(devices).adb().only(wait=lambda _: None)

    def test_an_echo_that_adb_finds_a_little_later_is_waited_for(self):
        fake = FakeEcho("")
        waited = []

        def wait(seconds):
            waited.append(seconds)
            if len(waited) == 3:
                fake.devices = "G0\tdevice"

        fake.adb().only(wait=wait)
        self.assertEqual(len(waited), 3)

    def test_a_silent_echo_or_a_missing_adb_is_explained(self):
        def late(command, **_):
            raise subprocess.TimeoutExpired(command, 1)

        def missing(command, **_):
            raise FileNotFoundError("adb")

        with self.assertRaisesRegex(Trouble, "nu a răspuns"):
            Adb(["adb"], run=late)("devices")
        with self.assertRaisesRegex(Trouble, "nu pornește"):
            Adb(["adb"], run=missing)("devices")

    # --- is it safe to start ------------------------------------------------
    def test_our_echo_may_be_used(self):
        self.assertIsNone(problem(look(FakeEcho().adb())))

    def test_anything_unexpected_stops_it(self):
        for wrong in ({"device": "donut"}, {"build": "1"}, {"root": "2000"}, {"up_s": "119"}, {"official": "1"},
                      {"system": "ext4 rw,seclabel"}, {"mnt": "ext4"}):
            with self.subTest(wrong):
                self.assertIsNotNone(problem(look(FakeEcho(**wrong).adb())))

    def test_nothing_is_sent_to_an_echo_that_is_not_ours(self):
        fake = FakeEcho(build="1")
        with self.assertRaises(Trouble):
            quiet(talk, fake.adb(), "fake", [])
        self.assertEqual([args[0] for args in fake.commands], ["shell"])

    # --- what is sent -------------------------------------------------------
    def test_everything_the_start_script_needs_is_sent(self):
        wanted = files(self.echod)
        self.assertLessEqual({"start.sh", "start_animation.sh", "stop_animation.sh", "echod", "models/hey_jarvis.tflite",
                              "models/hey_jarvis.json"}, set(wanted))
        for name, path in wanted.items():
            if name.endswith(".sh"):
                self.assertNotIn(b"\r", path.read_bytes(), f"{name}: the shell of the Echo does not take Windows lines")

    def test_only_what_is_missing_is_sent_again(self):
        fake = FakeEcho()
        quiet(put, fake.adb(), files(self.echod))
        sent = len(fake.did("push"))
        self.echod.write_bytes(b"another program")
        quiet(put, fake.adb(), files(self.echod))
        self.assertEqual([args[2] for args in fake.did("push")[sent:]], [f"{THERE}/echod"])

    def test_a_file_that_arrived_wrong_stops_it(self):
        with self.assertRaisesRegex(Trouble, "echod"):
            quiet(put, FakeEcho(spoil={"echod"}).adb(), files(self.echod))

    def test_scripts_that_changed_on_the_pc_are_not_sent(self):
        with mock.patch.dict(cable.SCRIPTS, {"start_animation.sh": "0" * 64}), self.assertRaisesRegex(Trouble, "start_animation.sh"):
            files(self.echod)

    # --- talking ------------------------------------------------------------
    def talk(self, fake):
        ran = []

        def bridge(command, **options):
            ran.append((command, options))
            return SimpleNamespace(returncode=0)

        quiet(talk, fake.adb(), "fake", ["--once"], bridge)
        return ran[0]

    def test_the_bridge_gets_the_cable_and_the_same_key(self):
        fake = FakeEcho()
        command, options = self.talk(fake)
        self.assertEqual(command[command.index("--port") + 1], "50123")
        self.assertEqual(command[command.index("--brain") + 1], "fake")
        self.assertEqual(command[-1], "--once")
        key = options["env"]["ECHO_PSK"]
        self.assertEqual(fake.files["psk"].decode(), f"{key}\n")
        self.assertNotIn(key, command)
        self.assertEqual(fake.did("forward")[-1], ["forward", "--remove", "tcp:50123"])

    def test_every_start_has_another_key(self):
        self.assertNotEqual(self.talk(FakeEcho())[1]["env"]["ECHO_PSK"], self.talk(FakeEcho())[1]["env"]["ECHO_PSK"])

    def test_a_running_echo_is_joined_not_started_again(self):
        fake = FakeEcho(running="1")
        fake.files["psk"] = b"KEY"
        self.assertEqual(self.talk(fake)[1]["env"]["ECHO_PSK"], "KEY")
        self.assertEqual(fake.did("push"), [])

    def test_an_earlier_start_that_was_joined_keeps_its_key(self):
        fake = FakeEcho()
        shell = fake.shell

        def joined(line, data):
            said = shell(line, data)
            if "start.sh" in line and "sha1sum" not in line:
                fake.files["psk"] = b"KEY1"
            return said

        fake.shell = joined
        self.assertEqual(self.talk(fake)[1]["env"]["ECHO_PSK"], "KEY1")

    def test_an_installed_echo_that_does_not_run_is_not_given_the_trial(self):
        for state, looks in (("resting: no key", 1), ("starting", 61)):     # the first will not change by itself; the second is waited for
            fake = FakeEcho(permanent="1", state=state)
            with self.subTest(state), self.assertRaisesRegex(Trouble, state):
                quiet(talk, fake.adb(), "fake", [], wait=lambda _: None)
            self.assertEqual([args[0] for args in fake.commands], ["shell"] * looks)

    def test_an_installed_echo_that_still_starts_is_waited_for(self):
        fake = FakeEcho(permanent="1", state="starting")
        fake.files["psk"] = b"KEY"
        times = []

        def wait(_):
            times.append(1)
            fake.gone = 1 if len(times) == 2 else 0
            if len(times) == 4:
                fake.about.update(running="1", state="resident")

        code, said = quiet(talk, fake.adb(), "fake", [], lambda *_, **__: SimpleNamespace(returncode=0), wait)
        self.assertEqual((code, len(times)), (0, 4))
        self.assertIn("încă pornește", said)
        self.assertEqual(fake.did("push"), [])

    def test_silent_hardware_is_told(self):
        fake = FakeEcho(start_says="NOTE not working: capture\nNOTE not working: buttons\nREADY after 3 s")
        self.assertIn("microfoanele și butoanele", quiet(start, fake.adb(), self.echod, "KEY")[1])

    def test_the_end_says_why(self):
        for change, gone, ended, told in (({"boot": "b2", "why": "power loss"}, 0, 0, "REPORNIT SINGURĂ .power loss"), ({"boot": "b2"}, 30, 7, "REPORNIT SINGURĂ"),
                                          ({"running": "0"}, 0, 0, "s-a oprit"), ({}, 0, 0, "Din nou: talk"), ({}, 0, 7, "Programul de pe PC"), ({}, 99, 0, "nu a revenit")):
            fake = FakeEcho(running="1")
            fake.files["psk"] = b"KEY"

            def bridge(command, **options):
                fake.about.update(change)
                fake.gone = gone
                return SimpleNamespace(returncode=ended)

            with self.subTest(told, gone=gone):
                code, said = quiet(talk, fake.adb(), "fake", [], bridge, lambda _: None)
                self.assertRegex(said, told)
                self.assertEqual((code, "Aștept cel mult 2 minute" in said), (ended, gone > 0))

    def test_the_log_of_the_trial_is_kept_on_this_pc(self):
        for action in (lambda fake: quiet(talk, fake.adb(), "fake", [], lambda *_, **__: SimpleNamespace(returncode=0)),
                       lambda fake: quiet(off, fake.adb(), wait=lambda _: None)):
            fake = FakeEcho(running="1", trial="1")
            fake.files["psk"] = b"KEY"
            action(fake)
            self.assertEqual(self.log.read_text(encoding="utf-8"), "what it told\n")
            self.log.unlink()

    def test_a_failed_start_says_how_to_go_back(self):
        fake = FakeEcho(start_says="NOTE something\nFAIL echod does not listen on 6053")
        with self.assertRaisesRegex(Trouble, "cable.py off"):
            quiet(start, fake.adb(), self.echod, "KEY")

    # --- the way back -------------------------------------------------------
    def test_off_restarts_and_removes_the_empty_folder(self):
        fake = FakeEcho(running="1")
        gone = iter([3])
        _, said = quiet(off, fake.adb(), wait=lambda _: fake.__setattr__("gone", next(gone, fake.gone)))
        self.assertIn("ca înainte", said)
        self.assertEqual(len(fake.did("reboot")), 1)
        self.assertIn(f"rmdir {STATE}", fake.commands[-1][1])

    def test_off_tells_when_the_echo_does_not_come_back(self):
        fake = FakeEcho()
        with self.assertRaisesRegex(Trouble, "nu a revenit"):
            quiet(off, fake.adb(), wait=lambda _: fake.__setattr__("gone", 1000))

    def test_off_does_not_take_the_old_start_for_the_new_one(self):
        fake = FakeEcho(running="1")
        answer, looks = fake.answer, []

        def slow(args, data):                                           # it still answers for a while after "reboot"
            if args[0] == "reboot":
                looks.append(0)
                return ""
            if looks and args[0] == "shell":
                looks[0] += 1
                if looks[0] == 4:
                    fake.about.update(boot="b2", running="0", selinux="Enforcing")
            return answer(args, data)

        fake.answer = slow
        self.assertIn("ca înainte", quiet(off, fake.adb(), wait=lambda _: None)[1])
        self.assertGreaterEqual(looks[0], 4)

    def test_off_never_restarts_another_device(self):
        fake = FakeEcho(device="beyond1")
        with self.assertRaisesRegex(Trouble, "beyond1"):
            quiet(off, fake.adb(), wait=lambda _: None)
        self.assertEqual(fake.did("reboot"), [])

    def test_off_is_not_the_way_to_uninstall(self):
        fake = FakeEcho(permanent="1", running="1")
        with self.assertRaisesRegex(Trouble, "install.py off"):
            quiet(off, fake.adb(), wait=lambda _: None)
        self.assertEqual(fake.did("reboot"), [])

    # --- the whole program --------------------------------------------------
    def program(self, what):
        fake = FakeEcho()
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")         # what a pipe is on Windows
        with mock.patch.object(sys, "argv", ["cable.py", what, "--adb", "adb"]), contextlib.redirect_stdout(out), \
                mock.patch.object(cable.Adb.__init__, "__defaults__", ("", fake.run)), mock.patch.object(cable, "off"):
            self.assertEqual(cable.main(), 0)
        return out.buffer.getvalue().decode("utf-8"), fake

    def test_a_look_answers_through_a_pipe_and_cuts_no_talk(self):
        said, fake = self.program("check")
        self.assertIn("e boxa noastră și e gata", said)
        self.assertEqual(fake.did("kill-server"), [])

    def test_the_way_back_also_closes_the_door_of_this_pc(self):
        self.assertEqual(self.program("off")[1].commands[-1], ["kill-server"])


class ScriptTests(unittest.TestCase):
    """What start.sh must never lose."""

    def test_it_never_makes_the_system_writable(self):
        script = (FILES / "start.sh").read_text(encoding="ascii")
        code = "\n".join(line.split(" #")[0] for line in script.splitlines() if not line.startswith("#"))
        for forbidden in ("remount", "/dev/block", "dd ", "persist.", "reboot", "wpa_supplicant", "rm "):
            self.assertNotIn(forbidden, code)

    def test_both_sides_agree(self):
        script = (FILES / "start.sh").read_text(encoding="ascii")
        for shared in (f"HERE={THERE}", f"STATE={STATE}", f"PORT={cable.PORT}", f"PORT_HEX={cable.PORT:04X}", BUILD, DEVICE,
                       f"-ge {cable.SETTLED_S} ]", "NOTE not working: $part", f"for part in {' '.join(cable.PARTS)}; do"):
            self.assertIn(shared, script)
        self.assertIn(f":{cable.PORT:04X} ", cable.LOOK)


if __name__ == "__main__":
    unittest.main()
