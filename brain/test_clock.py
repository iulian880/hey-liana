"""Tests for alarms and timers: what the Echo is asked for and what Claude is told (offline).

Run:  ../.venv/bin/python test_clock.py            (from brain/)
"""
from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from clock import Clock, clock_tools
from tools import Toolbox

SUNDAY_EVENING = datetime(2026, 12, 27, 22, 0).timestamp()


class FakeEcho:
    """Keeps alarms like the Echo does, and hears about the timers."""

    def __init__(self):
        self.alarms, self.heard, self.gone = [], [], False
        self.on_back = self.on_gone = lambda: None

    def _there(self):
        if self.gone:
            raise ConnectionError("the Echo is not connected")

    def alarm(self, service, **args):
        self._there()
        if service == "alarm_list":
            return {"alarms": [dict(alarm) for alarm in self.alarms]}
        if service == "alarm_set":
            days = [day for day in args.pop("days").split(",") if day]
            alarm = {**args, "days": days, "id": args["id"] or f"a{len(self.alarms) + 1}"}
            self.alarms = [old for old in self.alarms if old["id"] != alarm["id"]] + [alarm]
            return {"alarm": alarm}
        found = next(alarm for alarm in self.alarms if alarm["id"] == args["id"])
        if service == "alarm_enable":
            found["enabled"] = args["enabled"]
        else:
            self.alarms.remove(found)
        return {}

    def timer(self, event, id, name, total, left):
        self._there()
        self.heard.append((event, name, total, left))


class ClockTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "timers.json"
        self.now = SUNDAY_EVENING
        self.volume = 0.5
        self.echo = FakeEcho()
        self.start()

    def start(self):
        self.clock = Clock(self.echo, self.file, now=lambda: self.now, volume=lambda: self.volume)
        self.addCleanup(self.clock.close)
        self.toolbox = Toolbox(clock_tools(self.clock))

    def call(self, tool, /, **args):
        result = self.toolbox.call(tool, args)
        return ("ERROR " if result.is_error else "") + result.content

    # --- alarms ------------------------------------------------------------
    def test_an_alarm_for_once_says_which_day_it_rings(self):
        self.assertRegex(self.call("alarm_set", time="07:00"), "rings once, on Monday 28 December at 07:00")
        self.assertRegex(self.call("alarm_set", time="22:30"), "rings once, on Sunday 27 December at 22:30")
        alarm = self.echo.alarms[0]
        self.assertEqual((alarm["time"], alarm["days"], alarm["enabled"]), ("07:00", [], True))
        self.assertEqual((alarm["volume"], alarm["ramp_seconds"], alarm["snooze_minutes"]), ("gentle", 60, 9))

    def test_an_alarm_for_some_days_repeats(self):
        self.assertRegex(self.call("alarm_set", time="06:45", days="mon,tue,wed,thu,fri", name="Serviciu"),
                         "Serviciu.*every mon, tue, wed, thu, fri at 06:45")
        self.assertEqual(self.echo.alarms[0]["days"], ["mon", "tue", "wed", "thu", "fri"])

    def test_times_and_days_that_do_not_exist_are_refused(self):
        for args in ({"time": "25:00"}, {"time": "7"}, {"time": "07:00", "days": "luni"}):
            self.assertIn("ERROR", self.call("alarm_set", **args))
        self.assertEqual(self.echo.alarms, [])

    def test_alarms_are_listed_changed_and_deleted_by_their_id(self):
        self.assertEqual(self.call("alarm_list"), "There are no alarms.")
        self.call("alarm_set", time="07:00", name="Trezire")
        self.call("alarm_set", time="09:00", days="sat,sun")
        listed = self.call("alarm_list")
        self.assertRegex(listed, "a1: Trezire, rings once, on Monday 28 December at 07:00")
        self.assertRegex(listed, "a2: .*every sat, sun at 09:00")

        self.call("alarm_change", id="a1", action="off")
        self.assertRegex(self.call("alarm_list"), "a1: Trezire, 07:00, off")
        self.call("alarm_change", id="a1", action="on")
        self.assertRegex(self.call("alarm_list"), "a1: Trezire, rings once")
        self.call("alarm_change", id="a1", action="delete")
        self.assertNotIn("a1", self.call("alarm_list"))

    def test_an_unknown_alarm_is_an_error(self):
        self.assertRegex(self.call("alarm_change", id="a9", action="delete"), "ERROR.*alarm_list")

    def test_an_alarm_that_rang_is_used_again_for_the_same_time(self):
        self.call("alarm_set", time="07:00")
        self.echo.alarms[0]["enabled"] = False              # it rang; the Echo keeps it, switched off
        self.call("alarm_set", time="08:00")
        self.call("alarm_set", time="07:00")
        self.assertEqual([(alarm["id"], alarm["time"], alarm["enabled"]) for alarm in self.echo.alarms],
                         [("a2", "08:00", True), ("a1", "07:00", True)])

    def test_the_same_alarm_asked_twice_is_one_alarm(self):
        # The Echo would ring two of the same time as one, and ring the second again the next day.
        self.call("alarm_set", time="07:00", name="Trezire")
        self.assertRegex(self.call("alarm_set", time="07:00"), "Trezire, rings once")
        self.call("alarm_set", time="07:00", days="sat,sun")
        self.assertRegex(self.call("alarm_set", time="07:00", days="sun,sat"), "every")
        self.assertEqual([(alarm["id"], set(alarm["days"])) for alarm in self.echo.alarms], [("a1", set()), ("a2", {"sat", "sun"})])

    def test_an_alarm_for_once_becomes_the_weekly_one_that_covers_its_day(self):
        self.call("alarm_set", time="07:00")                # on Monday
        self.call("alarm_set", time="07:00", days="mon,tue")
        self.assertEqual([alarm["days"] for alarm in self.echo.alarms], [["mon", "tue"]])

    def test_changing_an_alarm_leaves_what_was_not_mentioned(self):
        self.call("alarm_set", time="07:00", days="mon,tue", name="Serviciu")
        self.assertRegex(self.call("alarm_set", id="a1", time="07:30"), "Serviciu, rings every mon, tue at 07:30")
        self.assertRegex(self.call("alarm_set", id="a1", time="07:30", days="", name=""), "Set: rings once")
        self.assertEqual([(alarm["name"], alarm["days"]) for alarm in self.echo.alarms], [("", [])])

    def test_an_echo_turned_down_is_mentioned_because_it_would_ring_as_quietly(self):
        self.assertNotIn("volume", self.call("alarm_set", time="07:00"))
        self.assertNotIn("volume", self.call("timer_start", seconds=60))
        self.volume = 0.1
        self.assertIn("volume is only 10%", self.call("alarm_set", time="07:00"))
        self.assertIn("volume is only 10%", self.call("timer_start", seconds=60))
        self.volume = None                                  # not told yet
        self.assertNotIn("volume", self.call("alarm_set", time="07:00"))

    def test_without_the_echo_nothing_is_promised(self):
        self.echo.gone = True
        for name, args in (("alarm_set", {"time": "07:00"}), ("alarm_list", {}), ("timer_start", {"seconds": 60})):
            self.assertRegex(self.call(name, **args), "ERROR.*not connected")
        self.assertEqual(self.clock.timers(), [])

    # --- timers ------------------------------------------------------------
    def wait(self, ready):
        end = time.monotonic() + 3
        while not ready() and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(ready())

    def test_a_timer_counts_down_on_the_echo_and_rings_there(self):
        self.assertIn("600", self.call("timer_start", seconds=600, name="paste"))
        self.assertEqual(self.echo.heard, [("started", "paste", 600, 600)])
        self.now += 480
        self.assertRegex(self.call("timer_list"), "paste: 120 seconds left of 600")
        self.now += 121
        self.clock.look()
        self.assertEqual(self.echo.heard[1:], [("finished", "paste", 600, 0)])
        self.assertEqual(self.call("timer_list"), "No timer is running.")

    def test_it_rings_by_itself_when_the_time_comes(self):
        self.clock = Clock(self.echo, self.file)            # the real time
        self.addCleanup(self.clock.close)
        self.clock.start(1, "")
        self.wait(lambda: len(self.echo.heard) == 2)
        self.assertEqual(self.echo.heard[1][0], "finished")

    def test_timers_are_cancelled_by_name_or_all(self):
        for seconds, name in ((600, "paste"), (300, "ouă"), (60, "")):
            self.call("timer_start", seconds=seconds, name=name)
        self.assertRegex(self.call("timer_cancel", which="Oua"), "Cancelled")
        self.assertEqual(self.echo.heard[-1][:2], ("cancelled", "ouă"))
        self.assertRegex(self.call("timer_cancel", which="supă"), "(?s)ERROR.*paste")
        self.call("timer_cancel", which="all")
        self.assertEqual(self.clock.timers(), [])
        self.assertIn("ERROR", self.call("timer_cancel", which="all"))

    def test_a_restart_of_the_program_loses_no_timer(self):
        self.call("timer_start", seconds=600, name="paste")
        self.clock.close()
        self.now += 100
        self.echo.heard.clear()
        self.start()
        self.echo.on_back()                                 # connected: the Echo forgot them with the old connection
        self.assertEqual(self.echo.heard, [("started", "paste", 600, 500)])

    def test_a_timer_that_ended_while_the_echo_was_away_rings_when_it_is_back(self):
        self.call("timer_start", seconds=60, name="ceai")
        self.echo.gone = True
        self.now += 90
        with self.assertLogs("echo.clock", "WARNING"):
            self.clock.look()
        self.echo.heard.clear()
        self.echo.gone = False
        self.echo.on_back()
        self.assertEqual([event for event, *_ in self.echo.heard], ["finished"])
        self.assertEqual(self.clock.timers(), [])

    def test_a_ring_that_a_dead_connection_swallowed_is_repeated(self):
        self.call("timer_start", seconds=60, name="ceai")
        self.now += 61
        self.clock.look()                                   # nobody knows yet that the Echo is unplugged
        self.now += 90
        self.echo.gone = True
        self.echo.on_gone()
        self.clock.close()
        self.start()                                        # not even a restart of the program loses it
        self.now += 120
        self.echo.heard.clear()
        self.echo.gone = False
        self.echo.on_back()
        self.assertEqual([event for event, *_ in self.echo.heard], ["finished"])

    def test_a_ring_that_was_surely_heard_is_not_repeated(self):
        self.call("timer_start", seconds=60, name="ceai")
        self.now += 61
        self.clock.look()
        self.now += 300
        self.echo.on_gone()
        self.echo.heard.clear()
        self.echo.on_back()
        self.assertEqual((self.echo.heard, self.clock.timers()), ([], []))

    def test_the_echo_is_reminded_of_the_running_timers(self):
        # It forgets them all when it notices the end of an older connection.
        self.call("timer_start", seconds=600, name="paste")
        self.echo.heard.clear()
        self.now += 10
        self.clock.remind()
        self.assertEqual(self.echo.heard, [])
        self.now += 25
        self.clock.remind()
        self.clock.remind()
        self.assertEqual(self.echo.heard, [("started", "paste", 600, 565)])
        self.echo.gone = True
        self.now += 60
        self.clock.remind()

    def test_a_number_is_never_given_twice(self):
        self.call("timer_start", seconds=60, name="ceai")
        self.call("timer_cancel", which="1")
        self.call("timer_start", seconds=60, name="ouă")
        self.assertEqual([timer.id for timer in self.clock.timers()], ["2"])

    def test_nothing_rings_in_the_night_for_a_timer_of_the_day_before(self):
        self.call("timer_start", seconds=60, name="ceai")
        self.clock.close()
        self.now += 5 * 3600
        self.echo.heard.clear()
        self.start()
        with self.assertLogs("echo.clock", "WARNING"):
            self.echo.on_back()
        self.assertEqual((self.echo.heard, self.clock.timers()), ([], []))

    def test_a_damaged_file_is_no_reason_to_fail(self):
        self.clock.close()
        for content in ("{not json", '[{"name": 1}]', "7"):
            self.file.write_text(content)
            with self.assertLogs("echo.clock", "WARNING"):
                self.start()
            self.assertEqual(self.clock.timers(), [])


if __name__ == "__main__":
    unittest.main()
