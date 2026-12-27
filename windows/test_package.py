"""Tests for the archive that goes to the PC.

Run:  python3 test_package.py            (from windows/)
"""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from make_package import FOLDER, build



class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        with zipfile.ZipFile(build(Path(tmp.name) / "pc.zip")) as archive:
            cls.files = {name: archive.read(name) for name in archive.namelist()}

    def test_everything_needed_is_in_one_folder(self):
        for name in ("INSTALEAZA.cmd", "CONECTEAZA-YOUTUBE.cmd", "requirements.txt", "README.md", "windows/install.py", "windows/checks.py",
                     "brain/pc.py", "brain/test_brain.py", "bridge/main.py", "bridge/pronounce.py",
                     "bridge/fixtures/cat_e_ceasul.wav", "bridge/fixtures/stt/phrases.tsv", "docs/MANUAL.ro.md", "LICENSE",
                     "app/index.html", "app/pair.html", "app/app.js", "app/app.css", "app/app.webmanifest", "app/icon-180.png"):
            self.assertIn(f"{FOLDER}/{name}", list(self.files))
        self.assertTrue(all(name.startswith(FOLDER + "/") for name in self.files))

    def test_no_secret_no_model_and_nothing_built_here(self):
        for name in self.files:
            for word in (".env", ".venv", "models/", "__pycache__", ".pyc", "_cache", "RAPORT", ".DS_Store",
                         "timers.json", "journal.jsonl", "phone-key", "music-profile", "launch.json"):
                self.assertNotIn(word, name)
        self.assertLess(sum(map(len, self.files.values())), 3_000_000)

    def test_no_file_names_this_mac_or_its_user(self):
        user = Path.home().name.encode()
        for name, data in self.files.items():
            self.assertNotIn(user, data, name)

    def test_the_start_files_are_what_the_windows_shell_can_read(self):
        starts = [data for name, data in self.files.items() if name.endswith(".cmd")]
        self.assertGreaterEqual(len(starts), 2)
        for data in starts:
            data.decode("ascii")
            self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
            for word in (b"accept-", b"ExecutionPolicy", b"runas", b"--brain"):   # nothing agreed or raised silently
                self.assertNotIn(word, data)


if __name__ == "__main__":
    unittest.main()
