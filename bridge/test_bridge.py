"""Offline tests for the ESPHome voice bridge.

No network, no device, no aioesphomeapi, no paid Claude call: STT, brain, TTS
and the device sinks are all fakes; the endpointer is the real one, fed with
synthetic tone/silence PCM. Mirrors brain/test_brain.py's approach.

Run:  python3 test_bridge.py            (from bridge/)
"""

from __future__ import annotations

import asyncio
import inspect
import math
import threading
import unittest
from array import array
from types import SimpleNamespace
from typing import Any
from unittest import mock

from esphome_bridge import FALLBACK_REPLY, VoiceBridge, VoiceEvent, hold_subscription, run, use_wake_word
from vad import Endpointer

RATE = 16000
E = VoiceEvent


def tone(ms: int, amp: int = 8000, freq: float = 440.0) -> bytes:
    n = RATE * ms // 1000
    return array("h", (int(amp * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n))).tobytes()


def silence(ms: int) -> bytes:
    return bytes(RATE * ms // 1000 * 2)


class FakeSTT:
    def __init__(self, transcript: str) -> None:
        self.transcript = transcript
        self.fed = 0
        self.reset_calls = 0
        self.finish_calls = 0

    def reset(self) -> None:
        self.reset_calls += 1
        self.fed = 0

    def feed(self, pcm: bytes) -> None:
        self.fed += len(pcm)

    def finish(self) -> str:
        self.finish_calls += 1
        return self.transcript


class Recorder:
    """Records emitted events and sent audio on one ordered timeline."""

    def __init__(self) -> None:
        self.timeline: list[tuple[str, Any]] = []

    async def emit(self, event: VoiceEvent, data: dict | None) -> None:
        self.timeline.append(("event", (event, data)))

    async def send_audio(self, pcm: bytes) -> None:
        self.timeline.append(("audio", pcm))

    @property
    def events(self) -> list[VoiceEvent]:
        return [v[0] for kind, v in self.timeline if kind == "event"]

    def data(self, event: VoiceEvent) -> dict | None:
        for kind, v in self.timeline:
            if kind == "event" and v[0] == event:
                return v[1]
        raise AssertionError(f"event {event!r} not emitted")

    @property
    def audio(self) -> list[bytes]:
        return [v for kind, v in self.timeline if kind == "audio"]

    def pos(self, event: VoiceEvent) -> int:
        for i, (kind, v) in enumerate(self.timeline):
            if kind == "event" and v[0] == event:
                return i
        raise AssertionError(f"event {event!r} not emitted")

    def audio_positions(self) -> list[int]:
        return [i for i, (kind, _) in enumerate(self.timeline) if kind == "audio"]


def build(transcript="cât e ceasul", reply="E douăsprezece fix.", tts_bytes=5000,
          brain_error=False, tts_error=False, endpointer=None):
    rec = Recorder()
    stt = FakeSTT(transcript)
    calls: dict = {"brain": 0}

    def brain(text: str) -> str:
        calls["brain"] += 1
        calls["brain_text"] = text
        if brain_error:
            raise RuntimeError("network down")
        return reply

    def tts(text: str):
        calls["tts_text"] = text
        if tts_error:
            raise RuntimeError("voice model missing")
        return [b"\x01" * tts_bytes]

    bridge = VoiceBridge(stt=stt, brain=brain, tts=tts, emit_event=rec.emit,
                         send_audio=rec.send_audio, endpointer=endpointer)
    return bridge, rec, stt, calls


FULL_TURN = [
    E.RUN_START, E.STT_START, E.STT_VAD_START, E.STT_VAD_END, E.STT_END,
    E.INTENT_START, E.INTENT_END, E.TTS_START, E.TTS_STREAM_START,
    E.TTS_STREAM_END, E.RUN_END,
]


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def test_callbacks_are_coroutines(self):
        # aioesphomeapi wraps each callback in a task: a plain def would crash.
        for name in ("on_start", "on_audio", "on_stop"):
            self.assertTrue(inspect.iscoroutinefunction(getattr(VoiceBridge, name)), name)

    async def test_on_start_returns_zero_for_api_audio(self):
        bridge, rec, stt, _ = build()
        port = await bridge.on_start("conv1", 0, None, "hey jarvis")
        self.assertEqual(port, 0)                 # 0 => audio over the API
        self.assertEqual(stt.reset_calls, 1)
        self.assertEqual(rec.events, [E.RUN_START, E.STT_START])

    async def test_full_turn_ended_by_device(self):
        bridge, rec, stt, calls = build()
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)          # device flagged the last chunk

        self.assertEqual(rec.events, FULL_TURN)
        self.assertEqual(stt.finish_calls, 1)
        self.assertEqual(calls["brain_text"], "cât e ceasul")
        self.assertEqual(rec.data(E.STT_END), {"text": "cât e ceasul"})
        self.assertEqual(rec.data(E.TTS_START), {"text": "E douăsprezece fix."})
        # 5000 bytes of TTS re-chunked into 2048-byte API messages
        self.assertEqual([len(c) for c in rec.audio], [2048, 2048, 904])
        lo, hi = rec.pos(E.TTS_STREAM_START), rec.pos(E.TTS_STREAM_END)
        self.assertTrue(all(lo < i < hi for i in rec.audio_positions()))

    async def test_endpointer_ends_turn_and_late_signals_are_ignored(self):
        bridge, rec, stt, calls = build()
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_audio(silence(800))        # our VAD hears the speaker stop
        self.assertEqual(rec.events, FULL_TURN)

        await bridge.on_audio(tone(300))           # stragglers after the turn closed
        await bridge.on_stop(abort=False)          # device end arrives late
        await bridge.on_stop(abort=True)
        self.assertEqual(rec.events, FULL_TURN)    # nothing doubled
        self.assertEqual(calls["brain"], 1)

    async def test_silence_skips_stt_and_brain(self):
        bridge, rec, stt, calls = build()
        await bridge.on_start()
        await bridge.on_audio(silence(1000))
        await bridge.on_stop(abort=False)
        self.assertEqual(rec.events, [E.RUN_START, E.STT_START, E.STT_END, E.RUN_END])
        self.assertEqual(stt.finish_calls, 0)     # no invented words on silence
        self.assertEqual(calls["brain"], 0)       # no paid call on silence
        self.assertEqual(rec.data(E.STT_END), {"text": ""})

    async def test_no_speech_timeout_closes_turn_without_device(self):
        bridge, rec, stt, calls = build(endpointer=Endpointer(no_speech_timeout_ms=600))
        await bridge.on_start()
        await bridge.on_audio(silence(700))
        self.assertEqual(rec.events, [E.RUN_START, E.STT_START, E.STT_END, E.RUN_END])
        self.assertEqual(calls["brain"], 0)

    async def test_blank_transcript_skips_brain(self):
        bridge, rec, stt, calls = build(transcript="   ")
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(rec.events[-2:], [E.STT_END, E.RUN_END])
        self.assertEqual(calls["brain"], 0)

    async def test_abort_closes_turn(self):
        bridge, rec, stt, calls = build()
        await bridge.on_start()
        await bridge.on_audio(tone(300))
        await bridge.on_stop(abort=True)
        await bridge.on_stop(abort=False)          # nothing after an abort
        self.assertEqual(rec.events, [E.RUN_START, E.STT_START, E.STT_VAD_START, E.RUN_END])
        self.assertEqual(calls["brain"], 0)

    async def test_brain_failure_speaks_fallback(self):
        bridge, rec, stt, calls = build(brain_error=True)
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(rec.events, FULL_TURN)
        self.assertEqual(calls["tts_text"], FALLBACK_REPLY)

    async def test_tts_failure_reports_error_and_closes(self):
        bridge, rec, stt, calls = build(tts_error=True)
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(rec.events[-2:], [E.ERROR, E.RUN_END])
        err = rec.data(E.ERROR)
        assert err is not None
        self.assertEqual(err["code"], "pipeline-error")

    async def test_next_turn_starts_clean(self):
        bridge, rec, stt, calls = build()
        await bridge.on_start()
        await bridge.on_audio(silence(1000))
        await bridge.on_stop(abort=False)
        await bridge.on_start()                    # second wake word
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(calls["brain"], 1)
        self.assertEqual(rec.events.count(E.RUN_END), 2)


class InterruptionTests(unittest.IsolatedAsyncioTestCase):
    """Real STT/brain take seconds, so the user can act while a turn is in flight."""

    async def start_slow_turn(self):
        """A turn whose brain blocks until released; returns once it is thinking."""
        bridge, rec, stt, calls = build()
        thinking, release = threading.Event(), threading.Event()
        replies = iter(["răspuns vechi", "răspuns nou"])

        def slow_brain(text: str) -> str:
            reply = next(replies)
            if reply == "răspuns vechi":
                thinking.set()
                release.wait(5)
            return reply

        bridge._brain = slow_brain
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        turn = asyncio.create_task(bridge.on_stop(abort=False))
        await asyncio.to_thread(thinking.wait, 5)
        return bridge, rec, calls, turn, release

    async def test_abort_while_thinking_silences_the_reply(self):
        bridge, rec, calls, turn, release = await self.start_slow_turn()
        await bridge.on_stop(abort=True)           # user pressed the button
        release.set()
        await turn
        self.assertEqual(rec.audio, [])
        self.assertNotIn(E.TTS_START, rec.events)
        self.assertEqual(rec.events.count(E.RUN_END), 1)

    async def test_new_wake_word_supersedes_old_reply(self):
        bridge, rec, calls, turn, release = await self.start_slow_turn()
        await bridge.on_start()                    # wake word again, mid-answer
        release.set()
        await turn
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(rec.data(E.TTS_START), {"text": "răspuns nou"})
        self.assertEqual(rec.events.count(E.TTS_START), 1)
        self.assertEqual(rec.events.count(E.RUN_END), 1)

    async def test_abort_while_speaking_stops_the_stream(self):
        bridge, rec, stt, calls = build(tts_bytes=2048 * 10)
        sent: list[bytes] = []

        async def send_then_abort(pcm: bytes) -> None:
            sent.append(pcm)
            if len(sent) == 3:
                await bridge.on_stop(abort=True)

        bridge._send_audio = send_then_abort
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(len(sent), 3)
        self.assertEqual(rec.events.count(E.RUN_END), 1)

    async def test_brain_is_told_when_its_answer_is_no_longer_wanted(self):
        for interrupt in ("abort", "wake word"):
            bridge, rec, calls, turn, release = await self.start_slow_turn()
            cancelled: list[str] = []
            bridge._cancel_brain = lambda why=interrupt: cancelled.append(why)
            await (bridge.on_stop(abort=True) if interrupt == "abort" else bridge.on_start())
            self.assertEqual(cancelled, [interrupt])
            release.set()
            await turn

    async def test_finished_turn_cancels_nothing(self):
        bridge, rec, stt, calls = build()
        bridge._cancel_brain = lambda: self.fail("nothing was in progress")
        for _ in range(2):
            await bridge.on_start()
            await bridge.on_audio(tone(400))
            await bridge.on_stop(abort=False)
        await bridge.on_stop(abort=True)


class TurnTests(unittest.IsolatedAsyncioTestCase):
    """The music has to know when someone talks to the assistant."""

    def build(self, **options):
        bridge, rec, stt, calls = build(**options)
        seen: list[bool] = []
        bridge._on_turn = seen.append
        return bridge, seen

    async def test_a_turn_begins_with_the_wake_word_and_ends_after_the_answer(self):
        for options, speech in (({}, tone(400)), ({}, silence(400)), ({"tts_error": True}, tone(400))):
            bridge, seen = self.build(**options)
            await bridge.on_start()
            self.assertEqual(seen, [True])
            await bridge.on_audio(speech)
            self.assertEqual(seen, [True])
            await bridge.on_stop(abort=False)
            self.assertEqual(seen, [True, False])

    async def test_a_cancelled_turn_ends_once(self):
        bridge, seen = self.build()
        await bridge.on_start()
        await bridge.on_stop(abort=True)
        await bridge.on_stop(abort=True)
        self.assertEqual(seen, [True, False])

    async def test_waking_it_again_is_still_the_same_silence(self):
        bridge, seen = self.build()
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        send = bridge._send_audio

        async def woken_while_speaking(pcm: bytes) -> None:
            bridge._send_audio = send
            await bridge.on_start()

        bridge._send_audio = woken_while_speaking
        await bridge.on_stop(abort=False)
        self.assertEqual(seen, [True, True])


class QuestionReply(str):
    listen = True


class ConversationTests(unittest.IsolatedAsyncioTestCase):
    async def intent_end(self, reply):
        bridge, rec, stt, calls = build()
        bridge._brain = lambda text: reply
        await bridge.on_start()
        await bridge.on_audio(tone(400))
        await bridge.on_stop(abort=False)
        self.assertEqual(rec.events, FULL_TURN)
        return rec.data(E.INTENT_END)

    async def test_microphone_reopens_after_a_question(self):
        self.assertEqual(await self.intent_end(QuestionReply("Confirmi?")), {"continue_conversation": "1"})

    async def test_microphone_stays_closed_after_an_answer(self):
        self.assertEqual(await self.intent_end("Gata."), {"continue_conversation": "0"})


class FakeAPIClient:
    """A connection to the Echo that the test opens, speaks through and drops."""

    all: list["FakeAPIClient"] = []

    def __init__(self, *_args, **_options):
        self.sent: list[Any] = []
        self.ready = asyncio.Event()
        FakeAPIClient.all.append(self)

    async def connect(self, on_stop, login):
        self.drop = on_stop

    async def device_info(self):
        return SimpleNamespace(name="echo", model="biscuit")

    async def list_entities_services(self):
        return ["an entity"], ["a service"]

    def subscribe_voice_assistant(self, *, handle_start, handle_stop, handle_audio):
        self.start, self.stop, self.audio = handle_start, handle_stop, handle_audio
        return lambda: None

    def send_voice_assistant_event(self, event, data):
        self.sent.append(E(int(event)))

    def send_voice_assistant_audio(self, pcm): ...

    def _get_connection(self):
        return SimpleNamespace(send_message=lambda request: None)

    async def disconnect(self): ...


class FakePart:
    def __init__(self, log):
        self.log = log

    def attach(self, client, entities, services):
        self.log.append(f"attached to {entities[0]} and {services[0]}")
        client.ready.set()

    def detach(self):
        self.log.append("detached")


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeAPIClient.all.clear()
        patched = mock.patch("aioesphomeapi.APIClient", FakeAPIClient)
        patched.start()
        self.addCleanup(patched.stop)
        self.log: list[Any] = []
        self.answers = threading.Event()

    async def connect(self):
        def brain(text):
            self.answers.wait(5)
            return "Gata."

        running = asyncio.create_task(run(
            "echo", stt=FakeSTT("ceva"), brain=brain, tts=lambda text: [b"\0\0"], on_turn=self.log.append,
            cancel_brain=lambda: self.log.append("cancel"), parts=[FakePart(self.log)]))
        while not FakeAPIClient.all or not FakeAPIClient.all[-1].ready.is_set():
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.01)
        return running, FakeAPIClient.all[-1]

    def happened(self):
        done, self.log[:] = list(self.log), []
        return done

    async def test_every_connection_is_handed_to_the_parts_and_what_waited_goes_on(self):
        running, client = await self.connect()
        self.assertEqual(self.happened(), ["attached to an entity and a service", False])
        await client.drop(False)
        await asyncio.wait_for(running, 2)
        self.assertEqual(self.happened(), ["detached"])

    async def test_a_turn_that_loses_its_connection_ends_there_and_never_later(self):
        running, client = await self.connect()
        await client.start()
        await client.audio(tone(400))
        thinking = asyncio.create_task(client.stop(False))
        await asyncio.sleep(0.05)
        self.happened()
        await client.drop(False)
        await asyncio.wait_for(running, 2)
        self.assertEqual(self.happened(), ["detached", "cancel", False])
        self.answers.set()                                  # the old answer comes when a new turn may be open
        with self.assertNoLogs("echo.bridge", "ERROR"):
            await asyncio.wait_for(thinking, 2)
        self.assertEqual(self.happened(), [])


class FakeWakeClient:
    def __init__(self, active, available=("okay_nabu", "hey_jarvis")):
        self.config = SimpleNamespace(
            active_wake_words=list(active), max_active_wake_words=2,
            available_wake_words=[SimpleNamespace(id=i, wake_word=i) for i in available])
        self.sets: list[list[str]] = []

    async def get_voice_assistant_configuration(self, timeout):
        return self.config

    async def set_voice_assistant_configuration(self, active_wake_words):
        self.sets.append(active_wake_words)


class WakeWordTests(unittest.IsolatedAsyncioTestCase):
    async def test_sets_the_wake_word_only_when_it_differs(self):
        for active, sets in ((["okay_nabu"], [["hey_jarvis"]]), ([], [["hey_jarvis"]]), (["hey_jarvis"], [])):
            client = FakeWakeClient(active)
            await use_wake_word(client, "hey_jarvis")
            self.assertEqual(client.sets, sets)

    async def test_unknown_wake_word_changes_nothing(self):
        client = FakeWakeClient(["okay_nabu"])
        with self.assertLogs("echo.bridge", "ERROR"):
            await use_wake_word(client, "hey_claude")
        self.assertEqual(client.sets, [])


class SubscriptionTests(unittest.IsolatedAsyncioTestCase):
    """After a network drop the Echo may ignore a new subscriber until our dead connection expires."""

    async def hold(self, connection, seconds=0.1):
        from aioesphomeapi import APIClient

        self.assertTrue(callable(APIClient._get_connection))     # not public: notice if it goes away
        disconnected = asyncio.Event()
        asyncio.get_running_loop().call_later(seconds, disconnected.set)
        await asyncio.wait_for(
            hold_subscription(SimpleNamespace(_get_connection=connection), disconnected, every=0.02), 2)

    async def test_subscription_is_renewed_until_the_disconnect(self):
        from aioesphomeapi import VoiceAssistantSubscriptionFlag

        sent: list[Any] = []
        await self.hold(lambda: SimpleNamespace(send_message=sent.append))
        self.assertGreaterEqual(len(sent), 2)
        for request in sent:
            self.assertTrue(request.subscribe)
            self.assertEqual(request.flags, VoiceAssistantSubscriptionFlag.API_AUDIO)
        count = len(sent)
        await asyncio.sleep(0.05)
        self.assertEqual(len(sent), count)

    async def test_a_closing_link_is_left_to_the_disconnect(self):
        from aioesphomeapi import APIConnectionError

        def closing():
            raise APIConnectionError("closing")

        await self.hold(closing)


if __name__ == "__main__":
    unittest.main(verbosity=2)
