"""Tests for the permanent installation (offline; adb and the Echo are pretended).

Run:  python3 test_install.py            (from cable/)
"""

from __future__ import annotations

import base64
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cable
import install
from cable import BUILD, DEVICE, FILES, STATE, THERE, Trouble
from install import HERE, PROGRAM, off, on, our_key, parts
from test_cable import FakeEcho, quiet

ANSWER = SimpleNamespace(returncode=0, stdout="Echo Dot, Echo Dot 2, EchoLocal 0.0.19, Hey Jarvis".encode(), stderr=b"")


class Installable(FakeEcho):
    """The same Echo, with a storage and a system that take the installation."""

    def __init__(self, switch_says="DONE", starts=True, **about):
        super().__init__(**about)
        self.switch_says, self.starts = switch_says, starts

    def answer(self, args, data):
        if args[0] == "push":
            self.files[args[2]] = Path(args[1]).read_bytes()
            return ""
        if args[0] == "remount":
            self.about["system"] = "ext4 rw,seclabel"
            return "remount succeeded"
        if args[0] == "reboot":
            if self.about["permanent"] == "1" and self.starts:
                self.about.update(running="1", selinux="Permissive")
            else:
                self.about.update(running="0", selinux="Enforcing")
            self.about.update(boot=self.about["boot"] + "+", system="ext4 ro,seclabel")
            return ""
        return super().answer(args, data)

    def shell(self, line, data):
        if "switch.sh" in line and "sha1sum" not in line and "mkdir" not in line:
            what = line.split("switch.sh ")[1].split()[0]
            self.about["system"] = "ext4 ro,seclabel"
            if self.switch_says != "DONE":
                return self.switch_says
            self.about["permanent"] = "1" if what == "on" else "0"
            self.files = {name.replace(f"{PROGRAM}.new/", f"{PROGRAM}/"): content for name, content in self.files.items()}
            return f"DONE {what}, system: ext4 ro,seclabel"
        if line.startswith("cd ") and "sha1sum" in line:
            folder = line.split()[1]
            kept, self.files = self.files, {name.removeprefix(f"{folder}/"): content for name, content in self.files.items() if name.startswith(f"{folder}/")}
            try:
                return super().shell(line, data)
            finally:
                self.files = kept
        if "cat > " in line:
            self.files[line.split("cat > ")[1]] = data
            return ""
        if line == f"rm -rf {STATE}":
            self.files = {name: content for name, content in self.files.items() if not name.startswith(STATE)}
        return super().shell(line, data)


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kept, self.echod = Path(tmp.name) / "echo.json", Path(tmp.name) / "echod"
        self.echod.write_bytes(b"the program")
        patch = mock.patch.object(install, "fetch", lambda model, folder: self.echod)
        patch.start()
        self.addCleanup(patch.stop)

    def on(self, fake, run=lambda *_, **__: ANSWER):
        return quiet(on, fake.adb(), self.kept, wait=lambda _: None, run=run)[1]

    # --- putting it in ------------------------------------------------------
    def test_everything_arrives_and_starts_by_itself(self):
        fake = Installable()
        said = self.on(fake)
        self.assertIn("GATA", said)
        self.assertIn("Hey Jarvis", said)
        for name in ("echod", "boot.sh", "init.base.rc", "start_animation.sh", "stop_animation.sh"):
            self.assertIn(f"{PROGRAM}/{name}", fake.files)
        self.assertIn(f"{STATE}/models/hey_jarvis.tflite", fake.files)
        self.assertEqual(json.loads(self.kept.read_text())["psk"], fake.files[f"{STATE}/psk"].decode().strip())
        self.assertEqual([args[0] for args in fake.commands if args[0] in ("remount", "reboot")], ["remount", "reboot"])

    def test_the_system_is_opened_only_after_everything_else_arrived(self):
        fake = Installable()
        self.on(fake)
        at = [args[0] for args in fake.commands].index("remount")
        self.assertEqual([args for args in fake.commands[at:] if args[0] == "push"], [])

    def test_the_key_stays_the_same(self):
        first = our_key(self.kept)
        self.assertEqual(our_key(self.kept), first)
        self.assertEqual(len(base64.b64decode(first)), 32)
        for broken in ("", "{}", "[]", '{"psk": "short"}', '{"psk": 5}'):
            with self.subTest(broken):
                self.kept.write_text(broken)
                self.assertEqual(len(base64.b64decode(our_key(self.kept))), 32)

    def test_nothing_is_sent_when_it_should_not_be_installed(self):
        for wrong, told in (({"device": "beyond1"}, "nu e boxa noastră"), ({"build": "1"}, "alt sistem"), ({"root": "2000"}, "drepturi"),
                            ({"up_s": "30"}, "abia a pornit"), ({"official": "1"}, "EchoLocal"), ({"trial": "1"}, "cable.py off")):
            fake = Installable(**wrong)
            with self.subTest(wrong), self.assertRaisesRegex(Trouble, told):
                self.on(fake)
            self.assertEqual({args[0] for args in fake.commands}, {"shell"})
            self.assertEqual(fake.files, {})

    def test_an_interrupted_installation_can_be_repeated(self):
        fake = Installable(system="ext4 rw,seclabel")
        self.assertIn("GATA", self.on(fake))

    def test_a_refusal_of_the_echo_does_not_restart_it(self):
        for says, told in (("FAIL /init.base.rc is not ours, system: ext4 ro,seclabel", "a rămas cum era"),
                           ("DONE on, system: ext4 rw,seclabel", "NU scoate cablul"), ("", "NU scoate cablul")):
            fake = Installable(switch_says=says)
            with self.subTest(says), self.assertRaisesRegex(Trouble, told):
                self.on(fake)
            self.assertEqual(fake.did("reboot"), [])

    def test_a_program_that_does_not_start_is_told(self):
        with self.assertRaisesRegex(Trouble, "nu a pornit singur .no key"):
            self.on(Installable(starts=False, state="no key"))

    def test_a_program_that_does_not_answer_is_told(self):
        silent = SimpleNamespace(returncode=1, stdout=b"", stderr=b"Traceback\nInvalidEncryptionKeyAPIError")
        with self.assertRaisesRegex(Trouble, "InvalidEncryptionKey"):
            self.on(Installable(), run=lambda *_, **__: silent)

    def test_the_key_is_not_on_a_command_line(self):
        ran = []
        self.on(Installable(), run=lambda command, **options: (ran.append((command, options)), ANSWER)[1])
        key = our_key(self.kept)
        self.assertNotIn(key, " ".join(ran[0][0]))
        self.assertEqual(ran[0][1]["env"]["ECHO_PSK"], key)

    # --- taking it out ------------------------------------------------------
    def test_off_leaves_nothing(self):
        fake = Installable()
        self.on(fake)
        _, said = quiet(off, fake.adb(), wait=lambda _: None)
        self.assertIn("ca înainte", said)
        self.assertEqual([name for name in fake.files if not name.startswith(THERE)], [])
        self.assertEqual((fake.about["permanent"], fake.about["running"], fake.about["selinux"]), ("0", "0", "Enforcing"))

    def test_off_never_touches_another_device_or_the_trial(self):
        for wrong, told in (({"device": "beyond1"}, "nu e boxa noastră"), ({"trial": "1", "running": "1"}, "cable.py off")):
            fake = Installable(**wrong)
            with self.subTest(wrong), self.assertRaisesRegex(Trouble, told):
                quiet(off, fake.adb(), wait=lambda _: None)
            self.assertEqual({args[0] for args in fake.commands}, {"shell"})

    def test_off_keeps_the_files_while_the_echo_still_starts_them(self):
        fake = Installable(permanent="1", running="1", switch_says="FAIL not root, system: ext4 ro,seclabel")
        fake.files[f"{STATE}/psk"] = b"KEY"
        with self.assertRaises(Trouble):
            quiet(off, fake.adb(), wait=lambda _: None)
        self.assertIn(f"{STATE}/psk", fake.files)


class ScriptTests(unittest.TestCase):
    """What the files of the Echo must never lose."""

    def text(self, name):
        raw = (HERE / "permanent" / name).read_bytes()
        self.assertNotIn(b"\r", raw, f"{name}: the Echo does not take Windows lines")
        return raw.decode("ascii")

    def test_the_file_in_the_system_has_only_services(self):
        rc = self.text("init.base.rc")
        lines = [line for line in rc.splitlines() if line and not line.startswith("#")]
        self.assertEqual([line for line in lines if not line.startswith(("service ", "    "))], [])
        self.assertEqual({line.strip() for line in lines if line.startswith("    ")}, {"disabled", "class main", "seclabel u:r:adbd:s0"})
        services = dict(re.findall(r"^service (\S+) (.+)$", rc, re.M))
        self.assertEqual(services.pop("ledcontroller"), f"/system/bin/sh {PROGRAM}/boot.sh")
        self.assertEqual(services.pop("dhcpcd-wlan0"), "/system/bin/dhcpcd wlan0 -AdLK")
        self.assertEqual(set(services.values()), {"/off"})
        trial = set(re.search(r'SERVICES="([^"]+)"', (FILES / "start.sh").read_text()).group(1).split())
        self.assertEqual(set(services), trial - {"ledcontroller", "fosflags"} | {"boot2_anim_start", "boot2_anim_stop"})

    def test_adb_is_never_turned_off(self):
        self.assertNotIn("service fosflags", self.text("init.base.rc"))
        self.assertNotIn("service adbd", self.text("init.base.rc"))
        for name in ("boot.sh", "switch.sh"):
            for forbidden in ("persist.", "sys.usb", "ctl.stop adbd", "/dev/block", "dd ", "reboot"):
                self.assertNotIn(forbidden, self.text(name), name)

    def test_only_one_file_of_the_system_is_written(self):
        script = self.text("switch.sh")
        self.assertIn("HOOK=/init.base.rc\n", script)
        for line in script.splitlines():
            if re.search(r"\b(cp|mv|rm|chown|chcon|chmod|mkdir)\b", line.split("#")[0]):
                self.assertRegex(line, r"\$(HOOK|HERE|STATE)")
                self.assertNotRegex(line, r"(cp|mv|rm|chmod)[^|&;]* /(system|init|sbin|etc)")

    def test_no_key_means_no_echod(self):
        script = self.text("boot.sh")
        self.assertLess(script.index('[ -s $STATE/psk ] || rest'), script.index("exec runcon"))

    def test_all_sides_agree(self):
        for name in ("boot.sh", "switch.sh"):
            self.assertIn(f"STATE={STATE}\n", self.text(name))
        for shared in (BUILD, DEVICE):
            self.assertIn(shared, self.text("switch.sh"))
        self.assertTrue(self.text("init.base.rc").startswith(re.search(r'MARK="(.+)"', self.text("switch.sh")).group(1)))

    def test_the_program_has_every_file_the_scripts_name(self):
        with tempfile.TemporaryDirectory() as folder:
            echod = Path(folder) / "echod"
            echod.write_bytes(b"x")
            program, models = parts(echod)
        self.assertEqual(set(program), {"echod", "boot.sh", "init.base.rc", "start_animation.sh", "stop_animation.sh"})
        self.assertIn("hey_jarvis.tflite", models)


if __name__ == "__main__":
    unittest.main()
