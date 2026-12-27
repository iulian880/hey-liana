"""Tests for the Windows installer (offline; nothing is installed).

Run:  python3 test_install.py            (from windows/)
"""

from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import install
from install import FAILED, OK, SKIPPED, Installer, Step, child_env, folder_problem, redact, run

ROOT = Path(__file__).resolve().parent.parent


class Fake:
    """Stands in for the real processes and for the person at the keyboard."""

    def __init__(self, *, failing=(), answers=()):
        self.failing, self.answers = set(failing), list(answers)
        self.ran: list[str] = []

    def run(self, command, *, timeout_s, env):
        self.ran.append(command[-1])
        return (1, "boom") if command[-1] in self.failing else (0, f"device: {command[-1]}")

    def ask(self, question, sound=False):
        return self.answers.pop(0)


def step(name, **options):
    return Step(name, f"Pasul {name}", ["python", name], **options)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.report = Path(tmp.name) / "RAPORT.txt"

    def install(self, fake, *steps, skip=()):
        installer = Installer(steps, report=self.report, run=fake.run, ask=fake.ask, say=lambda *_: None)
        self.failures = installer.install(skip)
        return [result.status for result in installer.results]

    def text(self):
        return self.report.read_text(encoding="utf-8-sig")

    def test_a_failure_skips_only_what_depends_on_it(self):
        fake = Fake(failing={"a"})
        self.assertEqual(self.install(fake, step("a"), step("b", needs=("a",)), step("c", needs=("b",)), step("d")),
                         [FAILED, SKIPPED, SKIPPED, OK])
        self.assertEqual(fake.ran, ["a", "d"])
        self.assertEqual(self.failures, 1)

    def test_a_fallback_runs_only_when_the_first_choice_failed(self):
        steps = step("gpu"), step("cpu", instead_of="gpu")
        self.assertEqual(self.install(Fake(), *steps), [OK])
        self.assertEqual(self.install(Fake(failing={"gpu"}), *steps), [FAILED, OK])

    def test_a_skipped_step_does_not_hold_back_the_others(self):
        self.assertEqual(self.install(Fake(), step("a"), step("b", needs=("a",)), skip=("a",)), [SKIPPED, OK])

    def test_a_skipped_download_that_is_not_there_holds_back_what_needs_it(self):
        steps = (step("model", makes=self.report.parent / "model.bin"), step("speech", needs=("model",)),
                 step("cpu", needs=("model",), instead_of="speech"))
        self.assertEqual(self.install(Fake(), *steps, skip=("model",)), [SKIPPED, SKIPPED])
        self.assertEqual(self.failures, 0)
        steps[0].makes.write_bytes(b"x")
        self.assertEqual(self.install(Fake(), *steps, skip=("model",)), [SKIPPED, OK])

    def test_the_voice_can_be_heard_again_or_not_at_all(self):
        fake = Fake(answers=["again", "again", True])
        self.assertEqual(self.install(fake, step("voice", question="Ai auzit?", sound=True)), [OK])
        self.assertEqual(fake.ran, ["voice"] * 3)
        self.assertEqual(self.install(Fake(answers=["no speakers"]), step("voice", question="Ai auzit?", sound=True)), [OK])
        self.assertIn("Ai auzit? PC FĂRĂ BOXE", self.text())

    def test_what_is_left_for_the_person_is_said_at_the_end(self):
        run = lambda command, **_: (0, "conectat: nu\nDE FĂCUT: fă ceva")
        installer = Installer([step("a")], report=self.report, run=run, ask=None, say=lambda *_: None)
        installer.install()
        self.assertEqual(installer.left_to_do(), ["fă ceva"])

    def test_what_only_a_person_can_tell_counts(self):
        question = "Ai auzit vocea?"
        self.assertEqual(self.install(Fake(answers=[True]), step("voice", question=question)), [OK])
        self.assertEqual(self.install(Fake(answers=[False]), step("voice", question=question)), [FAILED])
        self.assertIn("Ai auzit vocea? NU", self.text())
        self.assertEqual(self.install(Fake(answers=[None]), step("voice", question=question)), [OK])
        self.assertIn("Ai auzit vocea? fără răspuns", self.text())

    def test_the_report_has_the_summary_first_and_every_output(self):
        self.install(Fake(failing={"b"}), step("a"), step("b"))
        text = self.text()
        summary, details = text.split("DETALII")
        self.assertIn("Pasul b", summary)
        self.assertIn("boom", summary)                                   # why it failed
        self.assertIn("device: a", summary)                              # what the check measured
        self.assertIn("boom", details)

    def test_the_summary_tells_how_the_music_check_went(self):
        lines = ["browser: chrome.exe", "muzica: Vis, 6.0 s de sunet în 6.0 s", "paravan: lasă boxa", "rețeaua: Private"]
        Installer([step("a")], report=self.report, run=lambda command, **_: (0, "\n".join(["ACUM: altceva", *lines])), ask=None,
                  say=lambda *_: None).install()
        summary = self.text().split("DETALII")[0]
        for line in lines:
            self.assertIn(line, summary)
        self.assertNotIn("ACUM", summary)

    def test_warnings_open_the_report(self):
        fake = Fake()
        Installer([step("a")], report=self.report, run=fake.run, ask=None, say=lambda *_: None,
                  warnings=["lipsește ceva"]).install()
        self.assertIn("ATENȚIE: lipsește ceva", self.text().split("Pasul a")[0])

    def test_the_report_exists_even_if_the_window_is_closed_half_way(self):
        class Closed(Exception):
            pass

        def closing(command, **_):
            if command[-1] == "b":
                raise Closed
            return 0, "first output"

        installer = Installer([step("a"), step("b")], report=self.report, run=closing, ask=None, say=lambda *_: None)
        with self.assertRaises(Closed):
            installer.install()
        self.assertIn("first output", self.text())


class ProcessTests(unittest.TestCase):
    def run_python(self, code, timeout_s=20):
        return run([sys.executable, "-c", code], timeout_s=timeout_s, env=child_env(os.environ), say=lambda *_: None)

    def test_output_and_errors_are_kept_with_diacritics(self):
        code, output = self.run_python("import sys; print('șțăîâ'); print('eroare', file=sys.stderr); sys.exit(3)")
        self.assertEqual(code, 3)
        self.assertIn("șțăîâ", output)
        self.assertIn("eroare", output)

    def test_a_native_crash_is_a_failure_not_the_end(self):
        code, _ = self.run_python("import os; os.abort()")
        self.assertNotEqual(code, 0)

    def test_a_step_that_hangs_is_stopped(self):
        code, output = self.run_python("import time; print('start', flush=True); time.sleep(60)", timeout_s=1)
        self.assertNotEqual(code, 0)
        self.assertIn("start", output)
        self.assertIn("oprit după 1 s", output)

    def test_a_missing_program_is_a_failure(self):
        code, output = run(["no-such-program-here"], timeout_s=5, env=child_env(os.environ), say=lambda *_: None)
        self.assertNotEqual(code, 0)
        self.assertIn("no-such-program-here", output)


class SafetyTests(unittest.TestCase):
    def test_no_step_can_see_a_key_or_be_led_astray(self):
        env = child_env({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "HA_TOKEN": "h", "ECHO_PSK": "p",
                         "PYTHONPATH": "x", "PYTHONHOME": "y", "TRANSCRIBE_BACKEND": "cpu", "Path": "z"})
        self.assertEqual({k: v for k, v in env.items() if not k.startswith(("PYTHON", "PIP_"))}, {"Path": "z"})
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("PYTHONHOME", env)
        self.assertEqual(env["PYTHONUTF8"], "1")

    def test_nothing_paid_and_nothing_on_the_echo_is_started(self):
        for one in install.steps("python"):
            words = " ".join(map(str, one.command))
            self.assertNotIn("--brain", words)
            self.assertNotIn("main.py", words)
            self.assertNotIn("adb", words)

    def test_the_person_signs_in_to_youtube_before_the_music_and_may_leave_it(self):
        names = [one.name for one in install.steps("python")]
        self.assertEqual(names.index("music"), names.index("account") + 1)
        account, music = (next(one for one in install.steps("python") if one.name == name) for name in ("account", "music"))
        self.assertGreater(account.timeout_s, 600)                  # the window gives up first, and closes
        self.assertNotIn("account", music.needs)

    def test_the_music_is_checked_with_time_to_answer_the_questions(self):
        music = next(one for one in install.steps("python") if one.name == "music")
        self.assertEqual(music.command[-2:], ["windows/checks.py", "music"])
        self.assertGreaterEqual(music.timeout_s, 900)

    def test_downloads_wait_for_the_packages_that_check_certificates(self):
        needs = {one.name: one.needs for one in install.steps("python")}
        self.assertIn("packages", needs["speech-model"])
        self.assertIn("packages", needs["voice-model"])

    def test_every_step_points_to_a_file_that_exists(self):
        names = [one.name for one in install.steps("python")]
        self.assertEqual(len(names), len(set(names)))
        for one in install.steps("python"):
            self.assertLessEqual({*one.needs, *filter(None, [one.instead_of])}, set(names[: names.index(one.name)]))
            for word in one.command:
                if str(word).endswith((".py", ".txt")) and "*" not in str(word):
                    self.assertTrue((ROOT / word).exists(), word)

    def test_the_report_does_not_name_the_user(self):
        for text in (r"C:\Users\Ion Pop\AppData\x.py", r"c:\\Users\\Ion Pop\\x", "/Users/Ion Pop/x", r"C:\Users\IONPOP~1\Temp"):
            cleaned = redact(text, home=r"C:\Users\Ion Pop" if "/" not in text else "/Users/Ion Pop")
            self.assertNotIn("Ion", cleaned)
            self.assertNotIn("IONPOP", cleaned)
        self.assertEqual(redact("fără cale", home=""), "fără cale")


class ComputerTests(unittest.TestCase):
    def test_folders_the_voice_cannot_read_are_refused(self):
        self.assertIsNone(folder_problem(r"C:\echo-dot-assist", free_bytes=10 * 10**9))
        self.assertIn("diacritice", folder_problem("C:\\Users\\Ștefan\\echo", free_bytes=10 * 10**9))
        self.assertIn("OneDrive", folder_problem(r"C:\Users\ion\OneDrive\Desktop\echo", free_bytes=10 * 10**9))
        self.assertIn("lung", folder_problem("C:\\" + "a" * 120, free_bytes=10 * 10**9))
        self.assertIn("Mută", folder_problem("C:\\" + "a" * 120, free_bytes=10 * 10**9))
        full = folder_problem(r"C:\echo", free_bytes=10**9)
        self.assertIn("Eliberează", full)
        self.assertNotIn("Mută", full)

    def test_what_is_already_installed_needs_no_room(self):
        with tempfile.TemporaryDirectory() as folder:
            venv, model = Path(folder) / ".venv", Path(folder) / "model"
            self.assertEqual(install.room_needed(venv, model), 4 * 10**9)
            venv.mkdir()
            model.touch()
            self.assertLessEqual(install.room_needed(venv, model), 10**9)

    def test_the_runtime_is_found_in_either_half_of_the_registry(self):
        class Registry(SimpleNamespace):
            HKEY_LOCAL_MACHINE, KEY_READ, KEY_WOW64_64KEY, KEY_WOW64_32KEY = 0, 1, 0x100, 0x200

            def OpenKey(self, root, path, reserved, access):
                values = self.halves.get(access & 0x300)
                if values is None:
                    raise FileNotFoundError(path)
                return contextlib.nullcontext(values)

            def QueryValueEx(self, key, name):
                return key[name], 4

        old, new = {"Major": 14, "Minor": 38}, {"Major": 14, "Minor": 50}
        for halves, expected in (({}, None), ({0x100: new}, (14, 50)), ({0x200: new}, (14, 50)),
                                 ({0x100: old, 0x200: new}, (14, 50))):
            with mock.patch.dict(sys.modules, winreg=Registry(halves=halves)):
                self.assertEqual(install.runtime_version(), expected)

    def test_the_c_runtime_must_be_as_new_as_the_libraries(self):
        self.assertFalse(install.runtime_ok(None))
        self.assertFalse(install.runtime_ok((14, 29)))
        self.assertTrue(install.runtime_ok((14, 44)))
        self.assertTrue(install.runtime_ok((14, 52)))

    def test_a_runtime_that_stays_too_old_is_said_out_loud(self):
        refused = lambda command: None                        # winget ran, but the person said no
        about, warning = install.ensure_runtime(version=lambda: (14, 38), winget=refused)
        self.assertIn("14.38", about)
        self.assertIn("https://aka.ms/", warning)

        def no_winget(command):
            raise FileNotFoundError
        about, warning = install.ensure_runtime(version=lambda: None, winget=no_winget)
        self.assertIn("LIPSEȘTE", about)
        self.assertIn("https://aka.ms/", warning)

    def test_a_runtime_that_is_fine_or_gets_fixed_needs_no_warning(self):
        asked = []
        self.assertIsNone(install.ensure_runtime(version=lambda: (14, 50), winget=asked.append)[1])
        self.assertEqual(asked, [])
        about, warning = install.ensure_runtime(version=lambda: (14, 50) if asked else None, winget=asked.append)
        self.assertIsNone(warning)
        self.assertIn("14.50", about)
        self.assertFalse([word for word in asked[0] if "accept" in word])           # the person answers winget

    def test_a_windows_that_blocks_unsigned_libraries_is_said_out_loud(self):
        self.assertIn("Smart App Control", install.blocking_warning(1))
        for state in (0, 2, None):                             # off, only evaluating, unknown
            self.assertIsNone(install.blocking_warning(state))

    def test_an_environment_that_works_is_kept(self):
        calls = []
        working = lambda command, **_: (calls.append(command), (0, ""))[1]
        broken = lambda command, **_: (calls.append(command), (0 if "venv" in command else 1, ""))[1]
        self.assertTrue(install.make_venv(run=working))
        self.assertFalse(any("venv" in c for c in calls))
        calls.clear()
        self.assertTrue(install.make_venv(run=broken))
        self.assertEqual([c[1:4] for c in calls if "venv" in c], [["-m", "venv", "--clear"]])


if __name__ == "__main__":
    unittest.main()
