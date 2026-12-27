"""Offline tests for the journal: what was said, and what it cost.

Run:  python3 test_journal.py            (from brain/)
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import journal
from journal import Journal


def at(month, day, hour=12):
    return datetime(2026, month, day, hour).timestamp()


class JournalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "journal.jsonl"
        self.now = at(12, 27)
        self.journal = self.again()

    def again(self):
        return Journal(self.file, now=lambda: self.now)

    def test_what_was_said_is_there_after_a_restart(self):
        self.journal.said("voice", "Cât e ceasul?", "E amiază.")
        self.journal.said("phone", "Închide\u2028calculatorul", "Confirmi?", asks=True)
        for one in (self.journal, self.again()):
            first, second = one.after(0)
            self.assertEqual((first["n"], first["where"], first["said"], first["answer"], first["asks"]),
                             (1, "voice", "Cât e ceasul?", "E amiază.", False))
            self.assertEqual((second["n"], second["asks"], second["at"]), (2, True, self.now))
            self.assertEqual(one.after(1), [second])
            self.assertEqual((one.last, one.after(2)), (2, []))

    def test_the_cost_is_added_up_by_day_and_by_month(self):
        for month, day, dollars in ((11, 30, 5), (12, 1, 0.5), (12, 27, 0.01), (12, 27, 0.02)):
            self.now = at(month, day)
            self.journal.spent(dollars)
        for one in (self.journal, self.again()):
            self.assertAlmostEqual(one.spending()["today"], 0.03)
            self.assertAlmostEqual(one.spending()["month"], 0.53)
        self.now = at(12, 28)
        self.assertEqual(self.journal.spending()["today"], 0)

    def test_only_the_latest_talks_are_kept_at_hand_but_they_keep_their_numbers(self):
        for number in range(journal.AT_HAND + 5):
            self.journal.said("voice", str(number), "da")
        for one in (self.journal, self.again()):
            kept = one.after(0)
            self.assertEqual((len(kept), kept[0]["n"], one.last), (journal.AT_HAND, 6, journal.AT_HAND + 5))

    def test_a_line_cut_by_a_power_failure_loses_nothing_else(self):
        self.journal.said("voice", "unu", "da")
        with self.file.open("a", encoding="utf-8") as out:
            out.write('{"at": 17, "whe')
        again = self.again()
        again.said("voice", "doi", "da")
        self.assertEqual([talk["said"] for talk in self.again().after(0)], ["unu", "doi"])

    def test_a_full_disk_does_not_stop_the_conversation(self):
        broken = Journal(self.file.parent / "no" / "folder" / "journal.jsonl", now=lambda: self.now)
        with self.assertLogs("echo.journal", "WARNING"):
            broken.said("voice", "unu", "da")
        self.assertEqual(broken.last, 1)

    def test_an_answering_function_can_be_written_down_as_it_works(self):
        class Asks(str):
            listen = True

        answers = {"unu": "da", "doi": Asks("Confirmi?"), "trei": ""}
        reply = self.journal.keeping("voice", answers.get)
        self.assertEqual([reply(words) for words in answers], list(answers.values()))
        self.assertTrue(reply("doi").listen)
        self.assertEqual([(talk["said"], talk["asks"]) for talk in self.journal.after(0)],
                         [("unu", False), ("doi", True), ("doi", True)])            # an answer nobody got is not one


if __name__ == "__main__":
    unittest.main()
