"""Tests for music on the Echo: the stream it opens and the commands it gets (offline).

Run:  ../.venv/bin/python test_echo_speaker.py            (from bridge/)
"""

from __future__ import annotations

import asyncio
import socket
import struct
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

from echo_speaker import CHANNELS, RATE, EchoSpeaker, SoundStream

FRAMES = 4096                                              # what the browser hands over at once
BLOCK_S = FRAMES / RATE


def block(number: int) -> bytes:
    return struct.pack("<h", number) * (FRAMES * CHANNELS)


SIZE = len(block(0))


def number(sound: bytes) -> int:
    return struct.unpack("<h", sound[:2])[0]


class StreamTests(unittest.TestCase):
    def stream(self, **options) -> SoundStream:
        self.ends: list[str] = []
        self.ended = threading.Event()

        def on_end(why):
            self.ends.append(why)
            self.ended.set()

        stream = SoundStream(on_end, **{"cushion_s": 0, **options})
        self.addCleanup(stream.close)
        return stream

    def get(self, url):
        answer = urllib.request.urlopen(url, timeout=5)
        self.addCleanup(answer.close)
        return answer

    def test_the_echo_gets_a_wav_in_the_only_format_it_plays(self):
        header = self.get(self.stream().open("127.0.0.1")).read(44)
        self.assertEqual((header[:4], header[8:12], header[36:40]), (b"RIFF", b"WAVE", b"data"))
        kind, channels, rate, _, _, bits = struct.unpack("<HHIIHH", header[20:36])
        self.assertEqual((kind, channels, rate, bits), (1, 2, 48000, 16))

    def test_silence_goes_first_and_then_the_sound_in_order(self):
        stream = self.stream(cushion_s=0.5)
        answer = self.get(stream.open("127.0.0.1"))
        answer.read(44)
        self.assertEqual(answer.read(96000), bytes(96000))
        for n in (1, 2, 3):
            stream.feed(block(n))
        self.assertEqual([number(answer.read(SIZE)) for _ in range(3)], [1, 2, 3])

    def test_the_start_of_a_song_waits_for_the_echo(self):
        stream = self.stream()
        url = stream.open("127.0.0.1")
        stream.feed(block(1))
        answer = self.get(url)
        answer.read(44)
        self.assertEqual(number(answer.read(SIZE)), 1)

    def test_an_echo_that_falls_behind_gets_the_newest_sound(self):
        stream = self.stream(backlog_s=5 * BLOCK_S)
        answer = self.get(stream.open("127.0.0.1"))
        for n in range(1, 3001):                           # four minutes of sound in a moment
            stream.feed(block(n))
        answer.read(44)
        seen = []
        while not seen or seen[-1] < 3000:
            seen.append(number(answer.read(SIZE)))
        self.assertEqual(seen, sorted(seen))
        self.assertLess(len(seen), 1000)

    def test_only_who_knows_the_address_can_listen_and_every_start_has_a_new_one(self):
        stream = self.stream()
        first, second = stream.open("127.0.0.1"), stream.open("127.0.0.1")
        self.assertGreater(len(second.rsplit("/", 1)[1]), 20)
        for wrong in (first, second.rsplit("/", 1)[0] + "/music.wav"):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.get(wrong)
            self.assertEqual(refused.exception.code, 404)
        self.assertEqual(self.get(second).status, 200)

    def test_our_own_stop_ends_the_stream_quietly(self):
        stream = self.stream()
        answer = self.get(stream.open("127.0.0.1"))
        stream.shut()
        self.assertEqual(len(answer.read()), 44)
        stream.feed(block(1))                              # nobody listens: nothing happens
        self.assertFalse(self.ended.wait(0.2))

    def test_an_echo_that_hangs_up_is_noticed(self):
        stream, trouble = self.stream(), []
        url = stream.open("127.0.0.1")
        stream._server.handle_error = lambda *_: trouble.append(sys.exc_info()[1])
        address, path = stream._server.server_address, url.rsplit("/", 1)[1]
        with socket.create_connection(address) as echo:
            echo.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            echo.sendall(f"GET /{path} HTTP/1.1\r\n\r\n".encode())
            echo.recv(100)
        for n in range(30):
            stream.feed(block(n))
            time.sleep(0.01)
        self.assertTrue(self.ended.wait(2))
        self.assertEqual((len(self.ends), trouble), (1, []))

    def test_an_echo_that_never_comes_is_noticed(self):
        self.stream(fetch_within_s=0.1).open("127.0.0.1")
        self.assertTrue(self.ended.wait(2))
        self.assertIn("firewall", self.ends[0].lower())

    def test_a_long_silence_or_no_sound_at_all_ends_the_stream(self):
        stream = self.stream(quiet_s=3 * BLOCK_S)
        answer = self.get(stream.open("127.0.0.1"))
        for _ in range(5):
            stream.feed(bytes(SIZE))
        self.assertEqual(len(answer.read()), 44 + 3 * SIZE)
        self.assertTrue(self.ended.wait(2))

        self.assertEqual(len(self.get(self.stream(nothing_s=0.1).open("127.0.0.1")).read()), 44)
        self.assertTrue(self.ended.wait(2))


class FakeClient:
    """The part of aioesphomeapi's client that plays media."""

    connected_address = "127.0.0.1"

    def __init__(self):
        self.commands, self.on_state = [], None

    def subscribe_states(self, on_state):
        self.on_state = on_state

    def media_player_command(self, key, **command):
        self.commands.append((key, command))

    def number_command(self, key, state, device_id=0):
        self.commands.append((key, state, device_id))


class SpeakerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aioesphomeapi import MediaPlayerInfo, NumberInfo, SensorInfo

        self.player = MediaPlayerInfo(object_id="speaker", key=7)
        self.main = NumberInfo(object_id="volume_main", key=9, device_id=2)
        self.entities = [SensorInfo(object_id="light", key=3), NumberInfo(object_id="volume_voice", key=8), self.main, self.player]
        self.client = FakeClient()
        self.speaker = EchoSpeaker()
        self.addCleanup(self.speaker.close)

    def attach(self, *entities):
        self.speaker.attach(self.client, entities or self.entities, [])

    def tell(self, **values):
        from aioesphomeapi import MediaPlayerEntityState

        self.client.on_state(MediaPlayerEntityState(key=7, **values))

    async def test_start_and_stop_from_another_thread(self):
        from aioesphomeapi import MediaPlayerCommand

        self.attach()
        await asyncio.to_thread(self.speaker.start)
        await asyncio.to_thread(self.speaker.stop)
        await asyncio.sleep(0)
        (key, start), stop = self.client.commands
        self.assertEqual(key, 7)
        self.assertRegex(start["media_url"], r"^http://127\.0\.0\.1:\d+/.+\.wav$")
        self.assertEqual(stop, (7, {"command": MediaPlayerCommand.STOP}))

    async def test_stop_says_nothing_to_an_echo_that_plays_nothing(self):
        self.attach()
        self.speaker.stop()
        await asyncio.sleep(0)
        self.assertEqual(self.client.commands, [])

    async def test_the_volume_is_that_of_the_whole_echo_voice_included(self):
        from aioesphomeapi import NumberState

        self.attach()
        self.assertIsNone(self.speaker.volume)
        self.tell(volume=1.0)                               # the music's share of the volume: not what is heard
        self.assertIsNone(self.speaker.volume)
        self.client.on_state(NumberState(key=9, state=50, device_id=2))
        self.assertAlmostEqual(self.speaker.volume, 0.5)
        self.speaker.set_volume(0.55)
        await asyncio.sleep(0)
        self.assertEqual(self.client.commands, [(9, 55, 2)])
        self.assertAlmostEqual(self.speaker.volume, 0.55)

    async def test_a_device_with_only_a_media_player_has_that_volume(self):
        self.attach(self.player)
        self.tell(volume=0.4)
        self.assertAlmostEqual(self.speaker.volume, 0.4)
        self.speaker.set_volume(0.55)
        await asyncio.sleep(0)
        self.assertEqual(self.client.commands, [(7, {"volume": 0.55})])

    async def test_music_stopped_on_the_echo_itself_is_over(self):
        from aioesphomeapi import MediaPlayerCommand, MediaPlayerState

        ends = []
        self.speaker.on_end = ends.append
        self.attach()
        self.tell(state=MediaPlayerState.PAUSED)            # nothing of ours was playing
        self.assertEqual(ends, [])
        self.speaker.start()
        self.tell(state=MediaPlayerState.PLAYING)
        self.assertEqual(ends, [])
        self.tell(state=MediaPlayerState.PAUSED)            # its button, or the word "stop"
        self.tell(state=MediaPlayerState.PAUSED)
        await asyncio.sleep(0)
        self.assertEqual(ends, [""])
        self.assertEqual(self.client.commands[-1], (7, {"command": MediaPlayerCommand.STOP}))

    async def test_without_a_connection_it_says_so(self):
        with self.assertRaises(ConnectionError):
            self.speaker.start()
        self.speaker.stop()                                 # nothing to stop: no complaint
        self.attach()
        self.speaker.detach()
        with self.assertRaises(ConnectionError):
            self.speaker.set_volume(0.5)

    async def test_a_device_without_a_media_player_is_left_alone(self):
        with self.assertLogs("echo.speaker", "WARNING"):
            self.speaker.attach(self.client, [], [])
        with self.assertRaises(ConnectionError):
            self.speaker.start()


if __name__ == "__main__":
    unittest.main()
