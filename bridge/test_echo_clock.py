"""Tests for the way to the Echo's own alarms and timers (offline).

Run:  ../.venv/bin/python test_echo_clock.py            (from bridge/)
"""

from __future__ import annotations

import asyncio
import json
import unittest

from aioesphomeapi import APIConnectionError, ExecuteServiceResponse, UserService, VoiceAssistantTimerEventType

from echo_clock import EchoClock


class FakeClient:
    """The part of aioesphomeapi's client that calls services and tells about timers."""

    def __init__(self):
        self.called, self.timers = [], []
        self.answer = ExecuteServiceResponse(success=True, response_data=json.dumps({"alarms": [{"id": "a1"}]}).encode())

    async def execute_service(self, service, data, *, return_response, timeout):
        self.called.append((service.name, data))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def send_voice_assistant_timer_event(self, *event):
        self.timers.append(event)


class EchoClockTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client, self.clock = FakeClient(), EchoClock()
        self.services = [UserService(name=name, key=n) for n, name in enumerate(("something", "alarm_list", "alarm_set", "alarm_delete"))]

    def attach(self):
        self.clock.attach(self.client, [], self.services)

    async def alarm(self, *args, **more):
        return await asyncio.to_thread(self.clock.alarm, *args, **more)

    async def test_the_answer_of_the_echo_comes_back_to_the_asking_thread(self):
        self.attach()
        self.assertEqual(await self.alarm("alarm_list"), {"alarms": [{"id": "a1"}]})
        self.client.answer = ExecuteServiceResponse(success=True)          # it has nothing to say
        self.assertEqual(await self.alarm("alarm_delete", id="a1"), {})
        self.assertEqual(self.client.called, [("alarm_list", {}), ("alarm_delete", {"id": "a1"})])

    async def test_it_knows_whether_the_echo_is_there(self):
        self.assertFalse(self.clock.connected)
        self.attach()
        self.assertTrue(self.clock.connected)
        self.clock.detach()
        self.assertFalse(self.clock.connected)

    async def test_what_goes_wrong_is_a_connection_error(self):
        with self.assertRaisesRegex(ConnectionError, "not connected"):
            await self.alarm("alarm_list")
        with self.assertRaisesRegex(ConnectionError, "not connected"):
            self.clock.timer("started", "1", "", 60, 60)
        self.attach()
        with self.assertRaisesRegex(ConnectionError, "no alarm_enable"):
            await self.alarm("alarm_enable")
        for answer, reason in ((ExecuteServiceResponse(success=False, error_message="bad time"), "bad time"),
                               (APIConnectionError("gone"), "does not answer"), (asyncio.TimeoutError(), "does not answer")):
            self.client.answer = answer
            with self.assertRaisesRegex(ConnectionError, reason):
                await self.alarm("alarm_list")
        self.clock.detach()
        with self.assertRaisesRegex(ConnectionError, "not connected"):
            await self.alarm("alarm_list")

    async def test_timers_are_told_from_any_thread(self):
        self.attach()
        await asyncio.to_thread(self.clock.timer, "started", "1", "paste", 600, 480)
        self.clock.timer("finished", "1", "paste", 600, 0)
        self.clock.timer("cancelled", "2", "", 60, 30)
        await asyncio.sleep(0)
        kinds = VoiceAssistantTimerEventType
        self.assertEqual(self.client.timers, [
            (kinds.VOICE_ASSISTANT_TIMER_STARTED, "1", "paste", 600, 480, True),
            (kinds.VOICE_ASSISTANT_TIMER_FINISHED, "1", "paste", 600, 0, False),
            (kinds.VOICE_ASSISTANT_TIMER_CANCELLED, "2", "", 60, 30, False)])

    async def test_every_new_connection_is_announced(self):
        back = []
        self.clock.on_back = lambda: back.append(self.clock.timer("started", "1", "", 60, 60))
        self.attach()
        await asyncio.sleep(0)
        self.assertEqual((len(back), len(self.client.timers)), (1, 1))

    async def test_every_lost_connection_is_told_once(self):
        lost = []
        self.clock.on_gone = lambda: lost.append(self.clock.connected)
        self.clock.detach()                                                 # there was none
        self.attach()
        self.clock.detach()
        self.assertEqual(lost, [False])

    async def test_trouble_in_the_timers_does_not_break_the_conversation(self):
        self.clock.on_back = lambda: 1 / 0
        with self.assertLogs("echo.clock.link", "ERROR"):
            self.attach()
        self.clock.on_gone = lambda: 1 / 0
        with self.assertLogs("echo.clock.link", "ERROR"):
            self.clock.detach()


if __name__ == "__main__":
    unittest.main()
