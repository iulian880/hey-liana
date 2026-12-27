"""What was said to the assistant and what it cost. Kept in one file on this PC; the phone app shows it."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

log = logging.getLogger("echo.journal")

JOURNAL_FILE = Path(__file__).resolve().parent.parent / "journal.jsonl"
AT_HAND = 200                                            # talks to look back at; the file has them all


class Journal:
    def __init__(self, file: Optional[Path] = None, *, now: Callable[[], float] = time.time) -> None:
        self._file, self._now = file or JOURNAL_FILE, now
        self._lock = threading.Lock()
        self._talks: deque[dict] = deque(maxlen=AT_HAND)
        self._days: defaultdict[str, float] = defaultdict(float)             # dollars by "2026-12-27"
        self.last = 0                                    # the number of the latest talk
        self._read()

    def said(self, where: str, words: str, answer: str, asks: bool = False) -> None:
        """``where`` is voice or phone; ``asks``: the answer is a question that waits for one."""
        with self._lock:
            entry = {"at": self._now(), "where": where, "said": words, "answer": answer, "asks": asks}
            self._take(entry)
            self._write(entry)

    def spent(self, dollars: float) -> None:
        with self._lock:
            entry = {"at": self._now(), "cost": round(dollars, 6)}
            self._take(entry)
            self._write(entry)

    def keeping(self, where: str, reply: Callable[[str], Any]) -> Callable[[str], Any]:
        """The same ``reply``, written down."""
        def kept(words: str) -> Any:
            if answer := reply(words):
                self.said(where, words, answer, getattr(answer, "listen", False))
            return answer

        return kept

    def after(self, number: int) -> list[dict]:
        with self._lock:
            return [talk for talk in self._talks if talk["n"] > number]

    def spending(self) -> dict[str, float]:
        today = _day(self._now())
        with self._lock:
            return {"today": self._days.get(today, 0.0),
                    "month": sum(dollars for day, dollars in self._days.items() if day[:7] == today[:7])}

    # --- with the lock -----------------------------------------------------
    def _take(self, entry: dict) -> None:
        if "cost" in entry:
            self._days[_day(entry["at"])] += entry["cost"]
        else:
            talk = {key: entry[key] for key in ("at", "where", "said", "answer", "asks")}
            self.last += 1
            self._talks.append({"n": self.last, **talk})

    def _write(self, entry: dict) -> None:
        try:
            with self._file.open("a", encoding="utf-8") as out:
                out.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:
            log.warning("the journal cannot be written (%s)", type(exc).__name__)

    def _read(self) -> None:
        try:
            text = self._file.read_text("utf-8", errors="replace")
        except FileNotFoundError:
            return
        except OSError as exc:
            log.warning("the journal cannot be read (%s)", type(exc).__name__)
            return
        for line in filter(None, text.split("\n")):        # splitlines would also split inside what was said
            try:
                self._take(json.loads(line))
            except (ValueError, TypeError, LookupError):
                log.warning("a damaged line in the journal was left out")
        if text and not text.endswith("\n"):             # cut while it was written: the next one starts on its own line
            try:
                with self._file.open("a", encoding="utf-8") as out:
                    out.write("\n")
            except OSError:
                log.warning("the journal cannot be written")


def _day(at: float) -> str:
    return date.fromtimestamp(at).isoformat()
