"""Alarms and timers.

* The Echo itself keeps the alarms and rings, so they work with the PC off. This only asks it.
* The Echo cannot keep a timer: it shows the countdown and rings when told. So the timers live
  here, in a file, and a restart loses none. After each new connection the Echo hears them again.
* A tap on the Echo's button or the word "stop" ends the ringing there, without us.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from tools import Tool, ToolError, fold

log = logging.getLogger("echo.clock")

TIMERS_FILE = Path(__file__).resolve().parent.parent / "timers.json"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
RISING = {"snooze_minutes": 9, "volume": "gentle", "ramp_seconds": 60, "light_minutes": 0, "sound": ""}
LONGEST_S = 24 * 3600
STILL_NEWS_S = 15 * 60                                   # a timer that ended earlier than this does not ring any more
LOOK_EVERY_S = 5                                         # the PC may have slept meanwhile
REMIND_EVERY_S = 30
UNSURE_S = 120                                           # a dead connection is noticed within this time
QUIET = 0.25


class Echo(Protocol):
    """The Echo's own clock (bridge/echo_clock.py). ConnectionError when the Echo is not there."""

    on_back: Callable[[], None]                          # connected again; called where nothing may wait
    on_gone: Callable[[], None]                          # the connection was lost; the same

    @property
    def connected(self) -> bool: ...
    def alarm(self, service: str, **args: Any) -> dict: ...
    def timer(self, event: str, id: str, name: str, total: int, left: int) -> None: ...


@dataclass(frozen=True)
class Timer:
    id: str
    name: str
    total: int                                           # seconds
    ends: float                                          # as time.time()

    def left(self, now: float) -> int:
        return max(0, round(self.ends - now))


class Clock:
    def __init__(self, echo: Echo, file: Optional[Path] = None, *, now: Callable[[], float] = time.time,
                 volume: Callable[[], Optional[float]] = lambda: None) -> None:
        self._echo, self._file, self._now, self._volume = echo, file or TIMERS_FILE, now, volume
        self._news = threading.Condition()               # guards the timers; never held while the Echo is asked
        self._timers = self._load()
        self._last = max(map(int, self._timers), default=0)
        self._rung: list[tuple[Timer, float]] = []       # and when the Echo was told so
        self._reminded = now()
        self._closed = False
        echo.on_back, echo.on_gone = self._tell_again, self._take_back
        threading.Thread(target=self._watch, name="timers", daemon=True).start()

    def close(self) -> None:
        with self._news:
            self._closed = True
            self._news.notify()

    # --- alarms ------------------------------------------------------------
    def alarms(self) -> list[dict]:
        return self._ask("alarm_list").get("alarms") or []

    def set_alarm(self, time: str, days: Optional[str] = None, name: Optional[str] = None, id: str = "") -> dict:
        """With an id, what is None stays as it was."""
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time):
            raise ToolError("time must be HH:MM, from 00:00 to 23:59")
        wanted = [day for day in (days or "").split(",") if day]
        if unknown := [day for day in wanted if day not in DAYS]:
            raise ToolError(f"unknown day: {', '.join(unknown)}; use {','.join(DAYS)}")
        alarms = self.alarms()
        if id:
            before = self._find(alarms, id)
            wanted = before["days"] if days is None else wanted
            name = before["name"] if name is None else name
        else:
            before = self._same(alarms, time, wanted)
            name = name or (before["name"] if before.get("enabled") else "")
        kept = {key: before.get(key, value) for key, value in RISING.items()}
        return self._ask("alarm_set", **kept, id=before.get("id", ""), name=name,
                         time=time, days=",".join(wanted), enabled=True)["alarm"]

    def _same(self, alarms: list[dict], time: str, days: list[str]) -> dict:
        """The one to use again. Of two that ring together the Echo ends only one; the other rings the next day too."""
        then = sorted((alarm for alarm in alarms if alarm["time"] == time), key=lambda alarm: not alarm["enabled"])
        for alarm in then:                               # one that rang stays there, switched off
            if set(alarm["days"]) == set(days):
                return alarm
        for alarm in then:
            if alarm["enabled"] and not alarm["days"] and DAYS[self._next(time).weekday()] in days:
                return alarm
        return {}

    def change_alarm(self, id: str, action: str) -> None:
        self._find(self.alarms(), id)
        if action == "delete":
            self._ask("alarm_delete", id=id)
        else:
            self._ask("alarm_enable", id=id, enabled=action == "on")

    def rings(self, alarm: dict) -> str:
        """When, in words."""
        if not alarm["enabled"]:
            return f"{alarm['time']}, off"
        if alarm["days"]:
            return f"rings every {', '.join(alarm['days'])} at {alarm['time']}"
        next_one = self._next(alarm["time"])
        return f"rings once, on {next_one:%A} {next_one.day} {next_one:%B} at {alarm['time']}"

    def _next(self, time: str) -> datetime:
        now = datetime.fromtimestamp(self._now())
        hour, minute = map(int, time.split(":"))
        today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return today if today > now else today + timedelta(days=1)

    @staticmethod
    def _find(alarms: list[dict], id: str) -> dict:
        for alarm in alarms:
            if alarm["id"] == id:
                return alarm
        raise ToolError(f"no alarm {id}; alarm_list has the ids")

    def _ask(self, service: str, **args: Any) -> dict:
        try:
            return self._echo.alarm(service, **args)
        except ConnectionError as exc:
            raise ToolError(str(exc)) from exc

    # --- timers ------------------------------------------------------------
    def timers(self) -> list[Timer]:
        with self._news:
            return sorted(self._timers.values(), key=lambda timer: timer.ends)

    def left(self, timer: Timer) -> int:
        return timer.left(self._now())

    def start(self, seconds: int, name: str = "") -> Timer:
        with self._news:
            timer = Timer(str(self._last + 1), name, seconds, self._now() + seconds)
            try:
                self._tell("started", timer)
            except ConnectionError as exc:
                raise ToolError(str(exc)) from exc
            self._last += 1
            self._timers[timer.id] = timer
            self._save()
            self._news.notify()
        return timer

    def cancel(self, which: str) -> list[Timer]:
        """``which`` is an id, a name or "all"."""
        with self._news:
            gone = [timer for timer in self._timers.values()
                    if which in ("all", timer.id) or timer.name and fold(which) == fold(timer.name)]
            for timer in gone:
                del self._timers[timer.id]
                try:
                    self._tell("cancelled", timer)
                except ConnectionError:
                    log.debug("the Echo has already forgotten the timer")
            self._save()
        return gone

    def look(self) -> None:
        """Ring for the timers that have ended."""
        with self._news:
            if self._closed:
                return
            for timer in [timer for timer in self._timers.values() if timer.ends <= self._now()]:
                if self._now() - timer.ends > STILL_NEWS_S:
                    log.warning("timer %r ended while the Echo or the PC was away; it does not ring any more", timer.name)
                else:
                    try:
                        self._tell("finished", timer)
                    except ConnectionError as exc:
                        log.warning("timer %r has ended, but %s", timer.name, exc)
                        continue                         # rings when the Echo is back
                    self._rung = [(timer, self._now()), *self._rung[:9]]
                del self._timers[timer.id]
                self._save()

    def remind(self) -> None:
        """The Echo forgets all timers when it notices, minutes later, that an older connection is dead."""
        with self._news:
            if not self._closed and self._now() - self._reminded >= REMIND_EVERY_S:
                self._tell_running()

    def _tell_again(self) -> None:
        self.look()
        with self._news:
            self._tell_running()

    def _tell_running(self) -> None:
        self._reminded = self._now()
        for timer in self._timers.values():
            if timer.ends > self._now():
                try:
                    self._tell("started", timer)
                except ConnectionError:
                    return

    def _take_back(self) -> None:
        """What was told to a connection just before its end was probably not heard: tell it to the next one."""
        with self._news:
            for timer, told in self._rung:
                if self._now() - told <= UNSURE_S:
                    self._timers[timer.id] = timer
            self._rung = []
            self._save()

    def _tell(self, event: str, timer: Timer) -> None:
        self._echo.timer(event, timer.id, timer.name, timer.total, self.left(timer) if event != "finished" else 0)

    def _watch(self) -> None:
        with self._news:
            while not self._closed:                      # one that has ended waits for the Echo, not for us
                running = [left for timer in self._timers.values() if (left := timer.ends - self._now()) > 0]
                self._news.wait(min(*running, LOOK_EVERY_S) if running else None)
                self.look()
                self.remind()

    def _load(self) -> dict[str, Timer]:
        try:
            timers = [Timer(**{**timer, "id": str(int(timer["id"]))}) for timer in json.loads(self._file.read_text("utf-8"))]
            return {timer.id: timer for timer in timers}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError, LookupError) as exc:
            log.warning("the timers of before cannot be read (%s)", type(exc).__name__)
            return {}

    def _save(self) -> None:
        try:
            self._file.write_text(json.dumps([asdict(timer) for timer in self._timers.values()]), "utf-8")
        except OSError as exc:
            log.warning("the timers cannot be saved (%s)", type(exc).__name__)

    # --- for Claude --------------------------------------------------------
    def quiet(self) -> str:
        volume = self._volume()
        if volume is None or volume >= QUIET:
            return ""
        return f" It will be quiet: the Echo's volume is only {round(volume * 100)}%. Tell the user."


def clock_tools(clock: Clock) -> list[Tool]:
    def described(alarm: dict) -> str:
        return ", ".join(filter(None, (alarm["name"], clock.rings(alarm))))

    def alarm_set(time: str, days: Optional[str] = None, name: Optional[str] = None, id: str = "") -> str:
        return f"Set: {described(clock.set_alarm(time, days, name, id))}.{clock.quiet()}"

    def alarm_list() -> str:
        return "\n".join(f"{alarm['id']}: {described(alarm)}" for alarm in clock.alarms()) or "There are no alarms."

    def alarm_change(id: str, action: str) -> str:
        clock.change_alarm(id, action)
        return {"on": "It is on.", "off": "It is off.", "delete": "Deleted."}[action]

    def timer_start(seconds: int, name: str = "") -> str:
        clock.start(seconds, name)
        return f"Started: {seconds} seconds. The Echo rings then.{clock.quiet()}"

    def timer_list() -> str:
        return "\n".join(f"{timer.id}. {timer.name or 'without a name'}: {clock.left(timer)} seconds left of {timer.total}"
                         for timer in clock.timers()) or "No timer is running."

    def timer_cancel(which: str) -> str:
        if not (gone := clock.cancel(which)):
            raise ToolError(f"no such timer. {timer_list()}")
        return f"Cancelled: {', '.join(timer.name or f'{timer.total} seconds' for timer in gone)}."

    text = {"type": "string", "maxLength": 60}
    return [
        Tool("alarm_set", "Set an alarm on the Echo; it rings there even with the PC off. Without days it rings once, the "
                          "next time the clock shows that time, so within a day. For a later day only a weekly alarm is "
                          "possible: say so. To change an alarm give its id; what is left out then stays as it was.",
             {"time": {**text, "description": "24-hour HH:MM."},
              "days": {**text, "description": "To repeat every week: some of mon,tue,wed,thu,fri,sat,sun, with "
                                              "commas. Empty: only once."},
              "name": {**text, "description": "Only if the user gave one."},
              "id": {**text, "description": "From alarm_list, only to change that one."}}, ("time",), alarm_set),
        Tool("alarm_list", "The alarms on the Echo, with their ids.", {}, (), alarm_list),
        Tool("alarm_change", "Switch an alarm on or off, or delete it. A ringing one is stopped by the user: the Echo's "
                             "button or the word stop.",
             {"id": {**text, "description": "From alarm_list."},
              "action": {"type": "string", "enum": ["on", "off", "delete"]}}, ("id", "action"), alarm_change),
        Tool("timer_start", "Start a countdown; the Echo shows it as light and rings at the end. Unlike an alarm, it needs the PC "
                            "on until then.",
             {"seconds": {"type": "integer", "minimum": 1, "maximum": LONGEST_S},
              "name": {**text, "description": "What it is for, if the user said it."}}, ("seconds",), timer_start),
        Tool("timer_list", "The running timers and the time left.", {}, (), timer_list),
        Tool("timer_cancel", "Cancel a running timer. A ringing one is stopped by the user: the Echo's button or the word stop.",
             {"which": {**text, "description": "Its number or name from timer_list, or all."}}, ("which",), timer_cancel),
    ]
