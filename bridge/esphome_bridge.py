"""ESPHome Voice Assistant bridge for an echolocal-flashed Echo Dot.

The Echo (running echolocal's `echod`) is an ESPHome *device/server*: it runs
wake-word detection locally and opens a voice "turn". This bridge is the ESPHome
native-API *client* that drives the pipeline for that turn:

    mic audio (from device)  ->  STT (local)  ->  brain (Claude)  ->  TTS (Piper)  ->  audio (to device)

Design notes
------------
* The turn logic lives in :class:`VoiceBridge`, decoupled from the network so it
  can be unit-tested offline (see ``test_bridge.py``). STT, TTS, brain, the
  endpointer and the two device sinks (``emit_event`` / ``send_audio``) are injected.
* End of speech arrives two ways: the device flags the last audio chunk
  (aioesphomeapi -> ``handle_stop(False)``), or our own endpointer hears the
  speaker stop (the usual ESPHome model, where the *server* does VAD). A
  ``_finalized`` guard makes the pipeline run exactly once per turn.
* A turn can be cancelled or superseded (stop button, wake word again) while its
  answer is still being computed or spoken. Each turn has a number; every step
  checks it is still the current one, so a stale reply never reaches the device.
* Blocking work (STT, Claude, TTS) runs in worker threads so the API
  connection keeps answering keepalives meanwhile.
* The real ``aioesphomeapi`` import is lazy (only in :func:`run`), mirroring the
  lazy Anthropic client in ``brain.py``.
* Audio is 16 kHz, mono, signed-16-bit little-endian PCM in both directions.
"""

from __future__ import annotations

import asyncio
import logging
from enum import IntEnum
from typing import Any, Awaitable, Callable, Iterable, Optional, Protocol, Sequence

try:  # package import (python -m) or script import (python bridge/main.py)
    from .vad import END, SPEECH_START, Endpointer
except ImportError:  # pragma: no cover - depends on how it is launched
    from vad import END, SPEECH_START, Endpointer

log = logging.getLogger("echo.bridge")

# --- Audio contract (must match the device) --------------------------------
AUDIO_RATE = 16000          # Hz
AUDIO_CHANNELS = 1          # mono
AUDIO_SAMPLE_WIDTH = 2      # bytes (s16le)
TTS_CHUNK_BYTES = 2048      # 1024 samples = 64 ms per API audio message

FALLBACK_REPLY = "Îmi pare rău, nu pot răspunde acum."


class VoiceEvent(IntEnum):
    """Mirror of aioesphomeapi.VoiceAssistantEventType (same wire values).

    Kept local so the turn logic and its tests need no third-party import.
    The network adapter maps these to the library enum by integer value.
    """

    ERROR = 0
    RUN_START = 1
    RUN_END = 2
    STT_START = 3
    STT_END = 4
    INTENT_START = 5
    INTENT_END = 6
    TTS_START = 7
    TTS_END = 8
    WAKE_WORD_START = 9
    WAKE_WORD_END = 10
    STT_VAD_START = 11
    STT_VAD_END = 12
    WAKE_WORD_REJECTED = 13
    TTS_STREAM_START = 98
    TTS_STREAM_END = 99
    INTENT_PROGRESS = 100


# --- Injected collaborator interfaces --------------------------------------
class STT(Protocol):
    """Speech-to-text accumulator. feed() is called per audio chunk (fast,
    buffer only); finish() does the actual transcription and returns text."""

    def reset(self) -> None: ...
    def feed(self, pcm: bytes) -> None: ...
    def finish(self) -> str: ...


# A brain maps a user utterance to a spoken reply (Claude, via brain.py). A reply with a
# true ``listen`` attribute is a question: the device then listens without the wake word.
BrainFn = Callable[[str], str]
# A TTS maps text to an iterable of 16 kHz mono s16le PCM chunks (Piper).
TTSFn = Callable[[str], Iterable[bytes]]
# Device sinks (provided by the network adapter or a test double).
EmitFn = Callable[[VoiceEvent, Optional[dict]], Awaitable[None]]
SendAudioFn = Callable[[bytes], Awaitable[None]]


class Part(Protocol):
    """Something of the Echo besides the conversation: its player, its alarms. Told of every connection."""

    def attach(self, client: Any, entities: Sequence[Any], services: Sequence[Any]) -> None: ...
    def detach(self) -> None: ...


class _TurnSuperseded(Exception):
    """The turn was cancelled, or a newer one started, while it was running."""


class VoiceBridge:
    """Drives one voice turn's pipeline, network-agnostic."""

    def __init__(
        self,
        stt: STT,
        brain: BrainFn,
        tts: TTSFn,
        emit_event: EmitFn,
        send_audio: SendAudioFn,
        *,
        cancel_brain: Callable[[], None] = lambda: None,
        on_turn: Callable[[bool], None] = lambda active: None,
        endpointer: Optional[Endpointer] = None,
        pace: float = 0.0,
        chunk_bytes: int = TTS_CHUNK_BYTES,
    ) -> None:
        self._stt = stt
        self._brain = brain
        self._cancel_brain = cancel_brain  # tells it that its answer is no longer wanted
        self._on_turn = on_turn        # True: someone talks to the assistant; False: done. Must not block
        self._tts = tts
        self._emit = emit_event
        self._send_audio = send_audio
        self._vad = endpointer or Endpointer()
        self._pace = pace              # fraction of real time to pace TTS (0 = no pacing)
        self._chunk_bytes = chunk_bytes
        self._turn = 0                 # number of the current turn
        self._active = False           # a turn is open (listening, thinking or speaking)
        self._finalized = True         # not accepting audio (none until on_start)

    # --- aioesphomeapi callbacks -----------------------------------------
    async def on_start(
        self,
        conversation_id: str = "",
        flags: int = 0,
        audio_settings: object = None,
        wake_word_phrase: Optional[str] = None,
    ) -> int:
        """Device opened a turn. Return the UDP port for audio, or 0 to receive
        it over the API connection (what we want)."""
        log.info("turn start (wake=%r)", wake_word_phrase)
        if self._active:
            self._cancel_brain()
        self._turn += 1                # supersedes any reply still in flight
        self._active = True
        self._finalized = False
        self._on_turn(True)
        self._stt.reset()
        self._vad.reset()
        await self._emit(VoiceEvent.RUN_START, None)
        await self._emit(VoiceEvent.STT_START, None)
        return 0

    async def on_audio(self, data: bytes, data2: Optional[bytes] = None) -> None:
        """A chunk of microphone PCM arrived (channel 0 in ``data``)."""
        if self._finalized:
            return  # late chunks after the turn closed
        self._stt.feed(data)
        for event in self._vad.feed(data):
            if event == SPEECH_START:
                await self._emit(VoiceEvent.STT_VAD_START, None)
            elif event == END:
                await self._finish()
                return

    async def on_stop(self, abort: bool = False) -> None:
        """Device ended the audio (abort=False) or cancelled the turn (abort=True)."""
        if not abort:
            await self._finish()
        elif self.drop():
            log.info("turn aborted by device")
            await self._emit(VoiceEvent.RUN_END, None)

    @property
    def active(self) -> bool:
        return self._active

    def drop(self) -> bool:
        """End the open turn without an answer; False if there is none."""
        if not self._active:
            return False
        self._cancel_brain()
        self._turn += 1                # stops the pipeline wherever it is
        self._active = False
        self._finalized = True
        self._on_turn(False)
        return True

    # --- pipeline --------------------------------------------------------
    async def _finish(self) -> None:
        if self._finalized:
            return  # already handled (endpointer and device end can both fire)
        self._finalized = True
        turn = self._turn
        try:
            await self._pipeline(turn)
        except _TurnSuperseded:
            log.info("turn %d superseded; dropping its reply", turn)
        except Exception as exc:  # keep the device out of a stuck "thinking" state
            log.exception("pipeline failed")
            if turn == self._turn:
                await self._emit(VoiceEvent.ERROR, {"code": "pipeline-error", "message": str(exc)[:200]})
                await self._emit(VoiceEvent.RUN_END, None)
        finally:
            if turn == self._turn:
                self._active = False
                self._on_turn(False)

    def _check(self, turn: int) -> None:
        if turn != self._turn:
            raise _TurnSuperseded

    async def _pipeline(self, turn: int) -> None:
        async def emit(event: VoiceEvent, data: Optional[dict] = None) -> None:
            self._check(turn)
            await self._emit(event, data)

        if self._vad.heard_speech:
            await emit(VoiceEvent.STT_VAD_END)
            text = ((await asyncio.to_thread(self._stt.finish)) or "").strip()
        else:
            text = ""  # never transcribe silence: speech models invent words on it
        await emit(VoiceEvent.STT_END, {"text": text})
        if not text:
            log.info("no speech; closing turn")
            await emit(VoiceEvent.RUN_END)
            return
        log.info("heard: %r", text)

        await emit(VoiceEvent.INTENT_START)
        try:
            answer = (await asyncio.to_thread(self._brain, text)) or ""
        except Exception:
            log.exception("brain failed")
            answer = ""
        reply = answer.strip() or FALLBACK_REPLY
        listen = getattr(answer, "listen", False)
        await emit(VoiceEvent.INTENT_END, {"continue_conversation": "1" if listen else "0"})
        log.info("reply: %r", reply)

        await emit(VoiceEvent.TTS_START, {"text": reply})
        sentences = iter(await asyncio.to_thread(self._tts, reply))
        pcm = await asyncio.to_thread(next, sentences, None)
        await emit(VoiceEvent.TTS_STREAM_START)
        while pcm is not None:                       # each sentence is made while the one before it is heard
            coming = asyncio.create_task(asyncio.to_thread(next, sentences, None))
            try:
                await self._stream(pcm, turn)
            finally:
                pcm = await coming
        await emit(VoiceEvent.TTS_STREAM_END)
        await emit(VoiceEvent.RUN_END)

    async def _stream(self, pcm: bytes, turn: int) -> None:
        step = self._chunk_bytes
        secs_per_chunk = step / (AUDIO_RATE * AUDIO_CHANNELS * AUDIO_SAMPLE_WIDTH)
        for off in range(0, len(pcm), step):
            self._check(turn)
            await self._send_audio(pcm[off : off + step])
            if self._pace:
                await asyncio.sleep(secs_per_chunk * self._pace)


async def use_wake_word(client: Any, wanted: str) -> None:
    """Make ``wanted`` the only active wake word, if the device knows it and it is not already."""
    config = await client.get_voice_assistant_configuration(timeout=10)
    known = [word.id for word in config.available_wake_words]
    if wanted not in known:
        log.error("the device does not know the wake word %r; it has: %s", wanted, ", ".join(known) or "none")
    elif list(config.active_wake_words) != [wanted]:
        await client.set_voice_assistant_configuration([wanted])
        log.info("wake word set to %s", wanted)


async def hold_subscription(client: Any, disconnected: asyncio.Event, *, every: float = 10) -> None:
    """Wait for the disconnect, renewing the voice subscription meanwhile.

    After a network drop the Echo can hold our dead connection for minutes. Until then it
    silently ignores a new subscriber, and nothing tells us. Asking again is harmless: on
    the connection that already has the subscription it changes nothing.
    """
    from aioesphomeapi import APIConnectionError, VoiceAssistantSubscriptionFlag  # lazy
    from aioesphomeapi.api_pb2 import SubscribeVoiceAssistantRequest

    request = SubscribeVoiceAssistantRequest(subscribe=True, flags=VoiceAssistantSubscriptionFlag.API_AUDIO)
    while not disconnected.is_set():
        try:
            await asyncio.wait_for(disconnected.wait(), every)
        except asyncio.TimeoutError:
            try:
                # Not public, but subscribe_voice_assistant() would register the callbacks twice.
                client._get_connection().send_message(request)
            except APIConnectionError:
                log.debug("subscription not renewed: the link is closing")


async def run(
    host: str,
    *,
    port: int = 6053,
    noise_psk: Optional[str] = None,
    stt: STT,
    brain: BrainFn,
    tts: TTSFn,
    cancel_brain: Callable[[], None] = lambda: None,
    on_turn: Callable[[bool], None] = lambda active: None,
    parts: Sequence[Part] = (),
    wake_word: Optional[str] = None,
    endpointer: Optional[Endpointer] = None,
    connect_retries: int = 30,
) -> None:
    """Connect to the device and serve voice turns until it disconnects."""
    from aioesphomeapi import APIClient, APIConnectionError, VoiceAssistantEventType  # lazy

    disconnected = asyncio.Event()

    async def on_disconnect(expected: bool) -> None:
        log.warning("disconnected from %s (expected=%s)", host, expected)
        disconnected.set()

    client = None
    for attempt in range(1, connect_retries + 1):
        client = APIClient(host, port, "", noise_psk=noise_psk)
        try:
            await client.connect(on_stop=on_disconnect, login=True)
            break
        except APIConnectionError as exc:
            if attempt == connect_retries:
                raise
            log.warning("connect %s:%s failed (%s); retry %d/%d", host, port, exc, attempt, connect_retries)
            await asyncio.sleep(1)
    assert client is not None

    info = await client.device_info()
    log.info("connected to %s (%s, model=%s)", info.name, host, info.model)

    async def emit(event: VoiceEvent, data: Optional[dict]) -> None:
        log.debug("-> %s %s", event.name, data or "")
        client.send_voice_assistant_event(VoiceAssistantEventType(int(event)), data)

    async def send_audio(pcm: bytes) -> None:
        client.send_voice_assistant_audio(pcm)

    bridge = VoiceBridge(
        stt=stt, brain=brain, tts=tts, emit_event=emit, send_audio=send_audio,
        cancel_brain=cancel_brain, on_turn=on_turn, endpointer=endpointer, pace=0.9,
    )
    unsubscribe = client.subscribe_voice_assistant(
        handle_start=bridge.on_start,
        handle_stop=bridge.on_stop,
        handle_audio=bridge.on_audio,
    )
    try:
        if wake_word:
            await use_wake_word(client, wake_word)
        entities, services = await client.list_entities_services()
        for part in parts:
            part.attach(client, entities, services)
        if not bridge.active:
            on_turn(False)             # what waited for the Echo to come back can go on
        log.info("voice assistant subscribed; waiting for turns (Ctrl-C to quit)")
        await hold_subscription(client, disconnected)
    finally:
        for part in parts:
            part.detach()
        bridge.drop()                  # nobody is there to hear the answer
        try:
            unsubscribe()          # sends subscribe=False; may fail on a dead link
        except Exception:
            log.debug("unsubscribe after disconnect failed", exc_info=True)
        await client.disconnect()
