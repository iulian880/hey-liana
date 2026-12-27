"""Tests for finding the Echo on Wi-Fi (offline).

Run:  python test_run.py            (from cable/)
"""

from __future__ import annotations

import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import run


class WhereTests(unittest.TestCase):
    def look(self, known: str, alive: bool, announced: str) -> tuple[str, str]:
        with tempfile.TemporaryDirectory() as folder:
            last = Path(folder) / "last.txt"
            if known:
                last.write_text(known)
            with patch.object(run, "answers", return_value=alive), patch.object(run, "find", return_value=announced):
                return run.where("echo-dot", last), last.read_text() if last.exists() else ""

    def test_the_last_address_is_enough_while_it_answers(self):
        self.assertEqual(self.look("10.0.0.5", True, ""), ("10.0.0.5", "10.0.0.5"))

    def test_a_new_address_is_found_and_remembered(self):
        self.assertEqual(self.look("10.0.0.5", False, "10.0.0.9"), ("10.0.0.9", "10.0.0.9"))
        self.assertEqual(self.look("", False, "10.0.0.9"), ("10.0.0.9", "10.0.0.9"))

    def test_nothing_found_keeps_what_was_known(self):
        self.assertEqual(self.look("10.0.0.5", False, ""), ("", "10.0.0.5"))

    def test_it_keeps_looking_until_the_echo_is_there(self):
        found, waits = iter(["", "", "10.0.0.5"]), []
        with redirect_stdout(StringIO()) as said:
            self.assertEqual(run.wait_for("echo-dot", lambda name: next(found), waits.append), "10.0.0.5")
        self.assertEqual((waits, said.getvalue().count("Nu găsesc")), ([5, 5], 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
