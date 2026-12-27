"""Music on the Echo: a live WAV that its own media player opens, like a radio station.

The Echo plays 48 kHz stereo WAV from an address, and falls silent by itself while it speaks.
Whoever has the sound calls ``feed``; ``start`` tells the Echo to play it and ``stop`` to stop.

* Every start gets a new random address, so nobody else on the network can listen in.
* Some silence goes ahead, so that a hiccup of the Wi-Fi is not heard. Sound that waited too
  long is dropped, or the music would lag further behind after every hiccup.
* The Echo comes to the PC for the sound, so the firewall of the PC has to let it in.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import socket
import struct
import threading
from collections import deque
from dataclasses import dataclass
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional, Sequence

from clarity import ClearMusic

log = logging.getLogger("echo.speaker")

RATE, CHANNELS = 48000, 2
FRAME = CHANNELS * 2                          # bytes; 16-bit samples
SEND_BUFFER = 32 * 1024                       # a big one would hide old sound from us

NOT_FETCHED = ("the Echo did not come for the music. The firewall of the PC probably blocks Python: "
               "allow it for private networks")
HUNG_UP = "the Echo stopped the music by itself, or the network broke"
QUIET = "the music had been silent for a long time"


def wav_header() -> bytes:
    """Sizes at their maximum: the end is not known."""
    return (b"RIFF\xff\xff\xff\xffWAVEfmt " + struct.pack("<IHHIIHH", 16, 1, CHANNELS, RATE, RATE * FRAME, FRAME, 16)
            + b"data\xff\xff\xff\xff")


class _Listener:
    """The sound waiting for one visit of the Echo."""

    def __init__(self, backlog: int) -> None:
        self.path = f"/{secrets.token_urlsafe(18)}.wav"
        self.came = threading.Event()
        self.closed = False
        self._backlog, self._waiting = backlog, 0
        self._blocks: deque[bytes] = deque()
        self._news = threading.Condition()

    def put(self, sound: bytes) -> None:
        with self._news:
            self._blocks.append(sound)
            self._waiting += len(sound)
            while self._waiting > self._backlog and len(self._blocks) > 1:
                self._waiting -= len(self._blocks.popleft())
            self._news.notify()

    def take(self, timeout: float) -> Optional[bytes]:
        """The next sound, or None: closed, or nothing came."""
        with self._news:
            self._news.wait_for(lambda: self.closed or self._blocks, timeout)
            if self.closed or not self._blocks:
                return None
            sound = self._blocks.popleft()
            self._waiting -= len(sound)
            return sound

    def close(self) -> None:
        with self._news:
            self.closed = True
            self._news.notify()


class SoundStream:
    """The web server behind the address. ``on_end`` hears why a stream ended, unless ``shut`` ended it."""

    def __init__(self, on_end: Callable[[str], None], *, cushion_s: float = 0.6, backlog_s: float = 1.5,
                 quiet_s: float = 300, nothing_s: float = 10, fetch_within_s: float = 8, clear: bool = False) -> None:
        self._on_end = on_end
        self._cushion, self._backlog = (round(seconds * RATE) * FRAME for seconds in (cushion_s, backlog_s))
        self._quiet, self._nothing_s, self._fetch_within_s = round(quiet_s * RATE) * FRAME, nothing_s, fetch_within_s
        self._clear = ClearMusic(RATE, CHANNELS) if clear else bytes
        self._lock = threading.Lock()
        self._server: Optional[ThreadingHTTPServer] = None
        self._listener: Optional[_Listener] = None

    def open(self, echo_host: str) -> str:
        """The address where the sound fed from now on can be heard, on the network the Echo is in."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((echo_host, 9))                                      # sends nothing
            here = probe.getsockname()[0]
        listener = _Listener(self._backlog)
        with self._lock:
            before, self._listener = self._listener, listener
            if self._server and self._server.server_address[0] != here:        # the PC changed networks
                self._stop_server()
            if not self._server:
                self._server = ThreadingHTTPServer((here, 0), self._handler())
                self._server.daemon_threads = True
                threading.Thread(target=self._server.serve_forever, name="sound", daemon=True).start()
            port = self._server.server_address[1]
        if before:
            before.close()
        threading.Thread(target=self._expect, args=(listener,), daemon=True).start()
        return f"http://{here}:{port}{listener.path}"

    def feed(self, sound: bytes) -> None:
        if listener := self._listener:
            listener.put(self._clear(sound))

    def shut(self) -> bool:
        """End the stream; False if there was none."""
        with self._lock:
            listener, self._listener = self._listener, None
        if listener:
            listener.close()
        return bool(listener)

    def close(self) -> None:
        self.shut()
        with self._lock:
            self._stop_server()

    def _stop_server(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def _ended(self, listener: _Listener, why: str) -> None:
        with self._lock:
            if self._listener is not listener:                                 # our own doing
                return
            self._listener = None
        listener.close()
        log.warning("music ended: %s", why)
        self._on_end(why)

    def _expect(self, listener: _Listener) -> None:
        if not listener.came.wait(self._fetch_within_s):
            self._ended(listener, NOT_FETCHED)

    def _send(self, listener: _Listener, write: Callable[[bytes], Any]) -> None:
        silent = 0
        try:
            write(wav_header() + bytes(self._cushion))
            while silent < self._quiet and (sound := listener.take(self._nothing_s)) is not None:
                silent = 0 if any(sound) else silent + len(sound)
                write(sound)
            why = QUIET
        except OSError:
            why = HUNG_UP
        self._ended(listener, why)

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        stream = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 120                                                      # an Echo that vanished

            def handle(self) -> None:
                try:
                    self.request.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SEND_BUFFER)
                    super().handle()
                except OSError:
                    log.debug("a visitor hung up before asking for anything")

            def do_GET(self) -> None:
                listener = stream._listener
                if not listener or not secrets.compare_digest(self.path.encode(), listener.path.encode()):
                    self.send_error(404)
                    return
                listener.came.set()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                try:
                    self.end_headers()
                except OSError:
                    stream._ended(listener, HUNG_UP)
                    return
                stream._send(listener, self.wfile.write)

            def log_message(self, format: str, *args: Any) -> None:
                log.debug(format, *args)

        return Handler


@dataclass(frozen=True)
class _Link:
    client: Any
    loop: asyncio.AbstractEventLoop
    player: int
    main: Optional[tuple[int, int]]           # the volume of the whole Echo: its key and device
    host: str


class EchoSpeaker:
    """The Echo's media player, for code on any thread. The bridge attaches it to each new connection."""

    def __init__(self) -> None:
        self.on_end: Callable[[str], None] = lambda why: None                  # "": someone stopped it there
        self.volume: Optional[float] = None                                    # 0 to 1, once the Echo told us
        self._link: Optional[_Link] = None
        self._stream = SoundStream(lambda why: self.on_end(why), clear=True)
        self.feed = self._stream.feed

    # --- the bridge, in its event loop -------------------------------------
    def attach(self, client: Any, entities: Sequence[Any], services: Sequence[Any]) -> None:
        from aioesphomeapi import (  # lazy
            MediaPlayerCommand, MediaPlayerEntityState, MediaPlayerInfo, MediaPlayerState, NumberInfo, NumberState)

        player = next((entity for entity in entities if isinstance(entity, MediaPlayerInfo)), None)
        if player is None:
            log.warning("the device has no media player: no music")
            return
        # The player's own volume is only the music's share of the main one, and the voice has none of it.
        main = next(((entity.key, entity.device_id) for entity in entities
                     if isinstance(entity, NumberInfo) and entity.object_id == "volume_main"), None)

        def on_state(state: Any) -> None:
            if isinstance(state, NumberState) and (state.key, state.device_id) == main:
                self.volume = state.state / 100
            elif isinstance(state, MediaPlayerEntityState) and state.key == player.key:
                if not main:
                    self.volume = state.volume
                if state.state == MediaPlayerState.PAUSED and self._stream.shut():   # we never pause it: someone there did
                    self._command(link, command=MediaPlayerCommand.STOP)
                    self.on_end("")

        self._link = link = _Link(client, asyncio.get_running_loop(), player.key, main, client.connected_address)
        client.subscribe_states(on_state)

    def detach(self) -> None:
        self._link = None

    # --- the music, on any thread ------------------------------------------
    def start(self) -> None:
        link = self._linked()
        self._command(link, media_url=self._stream.open(link.host))

    def stop(self) -> None:
        if self._stream.shut() and self._link:
            from aioesphomeapi import MediaPlayerCommand  # lazy

            self._command(self._link, command=MediaPlayerCommand.STOP)

    def set_volume(self, level: float) -> None:
        link = self._linked()
        if link.main:
            key, device = link.main
            link.loop.call_soon_threadsafe(link.client.number_command, key, round(level * 100), device)
        else:
            self._command(link, volume=level)
        self.volume = level

    def close(self) -> None:
        self._stream.close()

    def _linked(self) -> _Link:
        if not self._link:
            raise ConnectionError("the Echo is not connected")
        return self._link

    @staticmethod
    def _command(link: _Link, **command: Any) -> None:
        link.loop.call_soon_threadsafe(partial(link.client.media_player_command, link.player, **command))
