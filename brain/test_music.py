"""Tests for the music: what is searched, what the window does, and when the Echo sings (offline).

Run:  ../.venv/bin/python test_music.py            (from brain/)

``WindowTests`` need Chrome or Edge: an invisible one plays a tone from a page of our own.
"""
from __future__ import annotations

import array
import http.server
import io
import math
import os
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from dataclasses import replace
from pathlib import Path
from unittest import mock

from music import SITE, Catalogue, Music, MusicWindow, State, find_browser, music_tools
from tools import Toolbox, ToolError

ARTIST = {"resultType": "artist", "artist": "Nicolae Guta", "shuffleId": "RDAO1", "radioId": "RDEM1"}
SONG = {"resultType": "song", "title": "Prietenii Sunt Ca Umbrele", "videoId": "Sz6F",
        "artists": [{"name": "Nicolae Guta"}, {"name": "Cristi Dules"}]}


class FakeYTMusic:
    def __init__(self, **hits):
        self.hits, self.asked = hits, []

    def search(self, query, filter):
        self.asked.append((query, filter))
        found = self.hits.get(filter, [])
        if isinstance(found, Exception):
            raise found
        return found


class CatalogueTests(unittest.TestCase):
    def find(self, kind, **hits):
        self.site = FakeYTMusic(**hits)
        return Catalogue(lambda: self.site).find(kind, "ceva")

    def test_an_artist_means_songs_of_that_artist(self):
        self.assertEqual(self.find("artist", artists=[ARTIST]),
                         ("Nicolae Guta", "https://music.youtube.com/watch?list=RDAO1"))
        self.assertEqual(self.site.asked, [("ceva", "artists")])

    def test_a_song_goes_on_with_similar_ones(self):
        self.assertEqual(self.find("song", songs=[SONG]),
                         ("Prietenii Sunt Ca Umbrele, Nicolae Guta, Cristi Dules",
                          "https://music.youtube.com/watch?v=Sz6F&list=RDAMVMSz6F"))

    def test_albums_and_playlists(self):
        self.assertEqual(self.find("album", albums=[{"title": "Thriller", "playlistId": "OLAK5", "artists": []}]),
                         ("Thriller", "https://music.youtube.com/watch?list=OLAK5"))
        self.assertEqual(self.find("playlist", playlists=[{"title": "Old Manele", "browseId": "VLRDC1"}]),
                         ("Old Manele", "https://music.youtube.com/watch?list=RDC1"))

    def test_results_that_cannot_be_played_are_passed_over(self):
        self.assertIn("RDAO1", self.find("artist", artists=[{"artist": "X"}, ARTIST])[1])

    def test_nothing_found_and_no_network_are_explained(self):
        with self.assertRaisesRegex(ToolError, "nothing"):
            self.find("song", songs=[])
        with self.assertRaisesRegex(ToolError, "reached"):
            self.find("song", songs=OSError("no route"))


class FakeCatalogue:
    meanwhile = staticmethod(lambda: None)

    def find(self, kind, query):
        self.meanwhile()
        if query == "nimic":
            raise ToolError("nothing found")
        return query.title(), f"https://music.example/{query}"


class FakeWindow:
    """A player that starts at once; ``states`` can put something else in the way first."""

    def __init__(self, log):
        self.log, self.states = log, []
        self.now = State(host="music.youtube.com")
        self.songs = 0

    def _song(self):
        self.songs += 1
        self.now = State(host="music.youtube.com", playing=True, time=1, id=str(self.songs), title=f"Song {self.songs}",
                         artist="Someone")

    def open(self, url):
        self.log.append(f"open {url.rsplit('/', 1)[1]}")
        self._song()

    def skip(self, step):
        self.log.append(f"skip {step}")
        self._song()

    def state(self):
        return self.states.pop(0) if self.states else self.now

    def hold(self, from_start=False):
        self.log.append("hold at start" if from_start else "hold")

    def go(self):
        self.log.append("go")

    def close(self):
        self.log.append("close")


class FakeSpeaker:
    def __init__(self, log):
        self.log, self.volume, self.broken = log, 0.4, None
        self.on_end = lambda why: None

    def feed(self, sound): ...

    def start(self):
        if self.broken:
            raise self.broken
        self.log.append("echo starts")

    def stop(self):
        self.log.append("echo stops")

    def set_volume(self, level):
        self.log.append(f"volume {level:.2f}")
        self.volume = level


class MusicTests(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.window, self.speaker, self.catalogue = FakeWindow(self.log), FakeSpeaker(self.log), FakeCatalogue()
        self.now = 1000.0
        self.music = Music(self.speaker, window=self.window, catalogue=self.catalogue, patience_s=0.3, look_every_s=0.01,
                           clock=lambda: self.now)
        self.addCleanup(self.music.close)
        self.toolbox = Toolbox(music_tools(self.music))

    def call(self, name, **args):
        return self.toolbox.call(name, args)

    def turn(self, active):
        self.music.turn(active)
        self.music.settled()

    def happened(self):
        done, self.log[:] = list(self.log), []
        return done

    def playing(self):
        self.turn(True)
        self.call("music_play", kind="artist", query="guta")
        self.turn(False)
        self.happened()

    def test_the_song_starts_from_its_beginning_once_the_answer_was_spoken(self):
        self.turn(True)
        result = self.call("music_play", kind="artist", query="guta")
        self.assertEqual(self.happened(), ["open guta", "hold at start"])
        self.assertFalse(result.is_error)
        self.assertIn("Song 1", result.content)
        self.assertIn("Guta", result.content)
        self.turn(False)
        self.assertEqual(self.happened(), ["go", "echo starts"])

    def test_a_display_can_look_at_any_time(self):
        self.assertIsNone(self.music.now())
        self.playing()
        song = {"title": "Song 1", "artist": "Someone", "art": "", "ad": False, "playing": True, "busy": False}
        self.assertEqual(self.music.now(), song)
        inside, go_on = threading.Event(), threading.Event()
        self.catalogue.find = lambda kind, query: inside.set() or go_on.wait(5) and (query, "https://x/new")
        finding = threading.Thread(target=self.call, args=("music_play",), kwargs={"kind": "song", "query": "x"})
        finding.start()
        self.assertTrue(inside.wait(5))
        self.assertEqual(self.music.now(), {**song, "busy": True})             # at once, not when it is found
        go_on.set()
        finding.join()
        self.assertEqual(self.music.now()["title"], "Song 2")
        self.call("music_control", action="pause")
        self.assertFalse(self.music.now()["playing"])
        self.window.state = mock.Mock(side_effect=ConnectionError("closed"))
        self.assertIsNone(self.music.now())

    def test_music_paused_in_its_own_window_can_be_started_again(self):
        self.playing()
        self.window.now = replace(self.window.now, playing=False)              # by hand, or because a phone took the account
        self.assertFalse(self.music.now()["playing"])
        self.assertIn("Paused", self.call("music_control", action="status").content)
        self.assertFalse(self.call("music_control", action="resume").is_error)
        self.assertEqual(self.happened(), ["go"])
        self.window.now = replace(self.window.now, playing=True)
        self.assertTrue(self.music.now()["playing"])
        self.call("music_control", action="resume")                            # nothing to do
        self.assertEqual(self.happened(), [])

    def test_music_that_waits_for_the_end_of_a_conversation_is_not_shown_as_paused(self):
        self.playing()
        self.turn(True)
        self.window.now = replace(self.window.now, playing=False)
        self.assertTrue(self.music.now()["playing"])

    def test_the_music_waits_while_someone_talks_to_the_assistant(self):
        self.playing()
        self.turn(True)
        self.assertEqual(self.happened(), ["echo stops", "hold"])
        self.turn(True)                                     # woken again before the answer came
        self.assertEqual(self.happened(), [])
        self.turn(False)
        self.assertEqual(self.happened(), ["go", "echo starts"])

    def test_without_music_a_conversation_changes_nothing(self):
        self.turn(True)
        self.turn(False)
        self.assertEqual(self.happened(), [])

    def test_pause_keeps_it_silent_until_resume(self):
        self.playing()
        self.turn(True)
        self.assertFalse(self.call("music_control", action="pause").is_error)
        self.turn(False)
        self.assertEqual(self.happened(), ["echo stops", "hold"])
        self.turn(True)
        self.assertFalse(self.call("music_control", action="resume").is_error)
        self.turn(False)
        self.assertEqual(self.happened(), ["go", "echo starts"])

    def test_next_and_previous_name_the_new_song(self):
        self.playing()
        self.turn(True)
        self.happened()
        self.assertIn("Song 2", self.call("music_control", action="next").content)
        self.assertIn("Song 3", self.call("music_control", action="previous").content)
        self.turn(False)
        self.assertEqual(self.happened(), ["skip 1", "hold at start", "skip -1", "hold at start", "go", "echo starts"])

    def test_an_advertisement_is_let_through_and_mentioned(self):
        advertised = State(host="music.youtube.com", playing=True, id="s", title="Saint Tropez", artist="Florin Salam", ad=True)
        self.turn(True)
        self.window.states = [State(host="music.youtube.com", id="s", ad=True), advertised]     # loading, then heard
        result = self.call("music_play", kind="song", query="saint tropez")
        self.assertFalse(result.is_error)
        self.assertRegex(result.content, "advertisement.*Saint Tropez, Florin Salam")
        self.window.states = [advertised]
        self.assertRegex(self.call("music_control", action="status").content, "advertisement.*Saint Tropez, Florin Salam")
        self.turn(False)
        self.assertEqual(self.happened(), ["open saint tropez", "hold at start", "go", "echo starts"])

    def test_what_is_playing(self):
        self.assertIn("No music", self.call("music_control", action="status").content)
        self.playing()
        self.assertIn("Song 1", self.call("music_control", action="status").content)

    def test_control_without_music_is_refused(self):
        for action in ("pause", "resume", "next", "previous"):
            self.assertTrue(self.call("music_control", action=action).is_error)
        self.assertEqual(self.happened(), [])

    def test_a_failed_search_leaves_the_old_music_alone(self):
        self.playing()
        self.turn(True)
        result = self.call("music_play", kind="song", query="nimic")
        self.assertTrue(result.is_error)
        self.assertRegex(result.content, "nothing found.*before goes on after your answer")
        self.call("music_control", action="pause")
        self.assertNotIn("before", self.call("music_play", kind="song", query="nimic").content)
        self.call("music_control", action="resume")
        self.turn(False)
        self.assertEqual(self.happened(), ["echo stops", "hold", "go", "echo starts"])

    def test_a_new_song_that_does_not_start_says_that_the_old_one_is_gone(self):
        self.window.states = [State(host="music.youtube.com", refused="Private")]
        self.assertNotIn("before", self.call("music_play", kind="song", query="x").content)
        self.playing()
        self.window.states = [State(host="music.youtube.com", refused="Private")]
        self.assertRegex(self.call("music_play", kind="song", query="x").content, "Private.*from before is gone")
        self.assertTrue(self.call("music_control", action="resume").is_error)

    def test_a_song_cancelled_while_it_is_searched_never_starts(self):
        self.turn(True)
        self.catalogue.meanwhile = self.music.cancel
        self.assertTrue(self.call("music_play", kind="song", query="x").is_error)
        self.turn(False)
        self.assertEqual(self.happened(), [])

    def test_a_song_cancelled_while_it_loads_never_starts(self):
        self.turn(True)
        self.window.states = [State(host="music.youtube.com")] * 1000
        threading.Timer(0.05, self.music.cancel).start()
        self.assertIn("NOT DONE", self.call("music_play", kind="song", query="x").content)
        self.window.states = []
        self.turn(False)
        self.assertEqual(self.happened(), ["open x", "hold at start"])

    def test_a_cancelled_question_keeps_the_music_that_was_playing(self):
        self.playing()
        self.turn(True)
        self.music.cancel()
        self.turn(False)
        self.assertEqual(self.happened(), ["echo stops", "hold", "go", "echo starts"])

    def test_the_consent_page_is_left_to_the_user(self):
        self.window.states = [State(host="consent.youtube.com")] * 100
        self.turn(True)
        result = self.call("music_play", kind="song", query="x")
        self.assertTrue(result.is_error)
        self.assertIn("consent", result.content)
        self.turn(False)
        self.assertEqual(self.happened(), ["open x", "hold at start"])

    def test_a_song_that_cannot_be_played_is_explained(self):
        for state, reason in ((State(host="music.youtube.com", refused="Not available in your country"), "country"),
                              (State(host="music.youtube.com"), "did not start"),
                              (State(host="music.youtube.com", playing=True, time=1, id="t", deaf="NotAllowed"), "NotAllowed")):
            self.window.states = [state] * 1000
            result = self.call("music_play", kind="song", query="x")
            self.assertTrue(result.is_error)
            self.assertIn(reason, result.content)

    def test_when_the_echo_stops_by_itself_the_song_waits(self):
        self.playing()
        self.speaker.on_end("the firewall blocks Python")
        self.music.settled()
        self.assertEqual(self.happened(), ["hold"])
        self.turn(True)
        self.assertIn("firewall", self.call("music_control", action="status").content)
        self.assertIn("firewall", self.call("music_control", action="resume").content)
        self.turn(False)
        self.assertEqual(self.happened(), ["go", "echo starts"])
        self.assertNotIn("firewall", self.call("music_control", action="status").content)

    def test_music_stopped_by_hand_on_the_echo_is_simply_paused(self):
        self.playing()
        self.speaker.on_end("")
        self.music.settled()
        self.turn(True)
        self.turn(False)
        self.assertEqual(self.happened(), ["hold"])
        self.assertEqual(self.call("music_control", action="status").content, "Paused: Song 1, Someone.")

    def lose_the_echo(self):
        self.playing()
        self.turn(True)
        self.happened()
        self.speaker.broken = ConnectionError("the Echo is not connected")
        with self.assertLogs("echo.music", "WARNING"):
            self.turn(False)
        self.assertEqual(self.happened(), ["go", "hold"])
        self.assertIn("not connected", self.call("music_control", action="status").content)
        self.speaker.broken = None

    def test_the_song_goes_on_when_the_echo_is_soon_back(self):
        self.lose_the_echo()
        self.now += 20
        self.turn(False)                                    # the bridge says so after it has connected again
        self.assertEqual(self.happened(), ["go", "echo starts"])

    def test_an_echo_that_comes_back_much_later_stays_silent(self):
        self.lose_the_echo()
        self.now += 3600
        self.turn(False)
        self.assertEqual(self.happened(), [])
        self.assertIn("Paused", self.call("music_control", action="status").content)

    def test_music_asked_for_without_talking_starts_at_once_or_says_why_not(self):
        self.assertIn("Playing on the Echo: Song 1", self.call("music_play", kind="song", query="x").content)
        self.assertEqual(self.happened(), ["open x", "go", "echo starts"])
        self.call("music_control", action="pause")
        self.happened()
        for broken in (ConnectionError("the Echo is not connected"), OSError("no address")):
            self.speaker.broken = broken
            with self.assertLogs("echo.music", "WARNING"):
                result = self.call("music_control", action="resume")
            self.assertTrue(result.is_error)
            self.assertIn(str(broken), result.content)
            self.speaker.broken = None
            self.turn(False)
            self.assertEqual(self.happened(), ["go", "hold"])

    def test_volume_of_the_echo(self):
        for args, level in (({"action": "up"}, 0.5), ({"action": "down"}, 0.4), ({"action": "set", "level": 75}, 0.75),
                            ({"action": "set", "level": 0}, 0.0), ({"action": "down"}, 0.0)):
            self.assertFalse(self.call("echo_volume", **args).is_error)
            self.assertEqual(self.happened(), [f"volume {level:.2f}"])
        self.assertTrue(self.call("echo_volume", action="set").is_error)
        self.speaker.volume = None
        self.assertTrue(self.call("echo_volume", action="up").is_error)

    def test_a_closed_window_is_opened_again_by_the_next_request(self):
        self.playing()
        self.window.state = lambda: (_ for _ in ()).throw(ConnectionError("closed"))
        self.assertIn("closed", self.call("music_control", action="status").content)


PAGE = """<title>player</title><div id=movie_player></div><script>
  const video = document.createElement('video'); document.body.append(video);
  const player = document.querySelector('#movie_player'); let song = 1;
  const name = () => navigator.mediaSession.metadata = new MediaMetadata({title: 'Tone ' + song, artist: 'Test',
    artwork: [{src: 'https://x/small.jpg'}, {src: 'https://x/big.jpg'}]});
  Object.assign(player, {
    playVideo() { video.play() }, pauseVideo() { video.pause() }, seekTo(t) { video.currentTime = t },
    getCurrentTime() { return video.currentTime }, getVideoData() { return {video_id: 'id' + song, title: 'Tone', author: 'x'} },
    nextVideo() { song++; name(); video.currentTime = 0; video.play() },
    previousVideo() { song--; name(); video.currentTime = 0; video.play() },
    getPlayerResponse() { return {playabilityStatus: {status: 'OK'}} }});
  name();
  fetch('/tone.wav').then(r => r.blob()).then(b => { video.src = URL.createObjectURL(b); video.play() });
</script>"""


def tone(seconds=20, rate=48000):
    wave_file = io.BytesIO()
    with wave.open(wave_file, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(array.array("h", (int(8000 * math.sin(2 * math.pi * 440 * i / rate))
                                          for i in range(rate))).tobytes() * seconds)
    return wave_file.getvalue()


@unittest.skipUnless(find_browser(), "needs Chrome or Edge")
class SignInTests(unittest.TestCase):
    """The person signs in themself, in a window that no program can look into."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.window = MusicWindow(lambda sound: None, profile=Path(folder.name) / "new", browser=Path("chrome.exe"))
        self.browser, self.in_use = mock.Mock(), mock.Mock(return_value=False)
        self.browser.return_value.poll.return_value = 0                        # the person has closed it
        for patch in (mock.patch("music.subprocess.Popen", self.browser), mock.patch("music.SETTLED_S", 0.1),
                      mock.patch.object(self.window, "_in_use", self.in_use, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_is_an_ordinary_window_on_the_profile_of_the_music(self):
        self.window.sign_in(patience_s=5)
        command = self.browser.call_args.args[0]
        self.assertEqual(command[0], "chrome.exe")
        self.assertIn(f"--user-data-dir={self.window.profile}", command)
        self.assertEqual(command[-1], SITE)
        self.assertNotIn("remote-debugging", " ".join(command))
        self.browser.return_value.terminate.assert_not_called()

    def test_it_waits_until_the_person_closes_the_window(self):
        self.browser.return_value.poll.side_effect = [None, None, None, *[0] * 100]
        self.window.sign_in(patience_s=5)
        self.assertGreater(self.browser.return_value.poll.call_count, 3)

    def test_a_browser_that_starts_itself_again_is_still_the_same_window(self):
        # Chrome does so after an update, Edge too: the first process ends at once, a new one takes the profile.
        began = time.monotonic()
        self.in_use.side_effect = lambda: 0.05 < time.monotonic() - began < 0.5
        self.window.sign_in(patience_s=5)
        self.assertGreater(time.monotonic() - began, 0.5)

    def test_a_window_left_open_does_not_keep_the_music_away(self):
        self.browser.return_value.poll.return_value = None
        with self.assertRaisesRegex(ToolError, "rămas deschisă"):
            self.window.sign_in(patience_s=0.3)
        self.browser.return_value.terminate.assert_called_once_with()

    def test_not_while_another_window_uses_the_profile(self):
        with mock.patch.object(self.window, "_address", return_value="ws://there"), self.assertRaisesRegex(ToolError, "închide-o"):
            self.window.sign_in()
        self.in_use.return_value = True                                        # a sign-in window tells no address
        with self.assertRaisesRegex(ToolError, "închide-o"):
            self.window.sign_in()
        self.browser.assert_not_called()

    def test_the_music_says_which_window_is_in_its_way(self):
        self.in_use.return_value = True
        with self.assertRaisesRegex(ToolError, "still open"):
            self.window.open(SITE)
        self.browser.assert_not_called()

    def test_a_computer_without_a_browser(self):
        with mock.patch("music.find_browser", return_value=None):
            window = MusicWindow(lambda sound: None, profile=self.window.profile)
        with self.assertRaisesRegex(ToolError, "Chrome or Edge"):
            window.sign_in()


class LockTests(unittest.TestCase):
    """Whether a browser runs on the profile, by the lock it keeps there."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.window = MusicWindow(lambda sound: None, profile=Path(folder.name), browser=Path("chrome.exe"))

    def test_on_windows_nobody_can_delete_the_file_of_a_running_browser(self):
        lock = self.window.profile / "lockfile"
        with mock.patch("music.sys.platform", "win32"):
            self.assertFalse(self.window._in_use())
            lock.touch()                                                       # left behind by a power cut
            self.assertFalse(self.window._in_use())
            self.assertFalse(lock.exists())
            with mock.patch.object(Path, "unlink", side_effect=PermissionError(13, "in use")):
                self.assertTrue(self.window._in_use())

    @unittest.skipIf(os.name == "nt", "the lock is a link only elsewhere")
    def test_elsewhere_the_lock_names_the_process(self):
        lock = self.window.profile / "SingletonLock"
        with mock.patch("music.sys.platform", "darwin"):
            self.assertFalse(self.window._in_use())
            lock.symlink_to(f"some-host.local-{os.getpid()}")
            self.assertTrue(self.window._in_use())
            gone = subprocess.Popen(["true"])
            gone.wait()
            lock.unlink()
            lock.symlink_to(f"some-host.local-{gone.pid}")
            self.assertFalse(self.window._in_use())


class WindowTests(unittest.TestCase):
    def setUp(self):
        sound = tone()

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body, kind = (sound, "audio/wav") if self.path == "/tone.wav" else (PAGE.encode(), "text/html")
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *_): ...

        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{site.server_address[1]}/"
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.heard: list[bytes] = []
        self.window = MusicWindow(self.heard.append, profile=Path(folder.name), switches=("--headless=new", "--mute-audio"))
        self.addCleanup(self.window.close)

    def until(self, ready, seconds=10):
        end = time.monotonic() + seconds
        while not (found := ready()) and time.monotonic() < end:
            time.sleep(0.05)
        return found

    def listen(self, seconds):
        self.heard.clear()
        time.sleep(seconds)
        return array.array("h", b"".join(self.heard))

    def test_what_the_user_does_with_the_window_does_not_matter(self):
        self.window.open("about:blank")
        page = self.window._page
        self.assertTrue(self.window._run("matchMedia('(display-mode: standalone)').matches"))   # a window without tabs
        window_id = page.call("Browser.getWindowForTarget")["windowId"]
        page.call("Browser.setWindowBounds", windowId=window_id, bounds={"windowState": "minimized"})
        self.window.open(self.url)                              # a hidden page would load no music
        self.assertTrue(self.until(lambda: self.window.state().time > 0.1))

        page.call("Page.close")                                 # closed, while the browser lives on (Edge may)
        self.assertTrue(self.until(lambda: not self.window.is_open()))
        self.window.open(self.url)
        self.assertTrue(self.until(lambda: self.window.state().time > 0.1))
        self.assertGreater(len(self.listen(0.5)), 0)

    def test_the_page_tells_whose_music_it_is(self):
        self.window.open(self.url)
        self.assertTrue(self.until(lambda: self.window.state().time > 0.1))
        self.assertEqual(self.window.account(), "")              # the page has not said yet
        for signed_in, subscriber, account in ((False, False, "none"), (True, False, "free"), (True, True, "premium")):
            said = f"{{LOGGED_IN: {str(signed_in).lower()}, IS_SUBSCRIBER: {str(subscriber).lower()}}}"
            self.window._run(f"window.ytcfg = {{get: key => ({said})[key]}}, true")
            self.assertEqual(self.window.account(), account)

    def test_the_whole_life_of_a_window(self):
        with self.assertRaises(ConnectionError):
            self.window.state()
        self.window.open(self.url)
        self.assertTrue(self.until(lambda: self.window.state().time > 0.3))
        state = self.window.state()
        self.assertEqual((state.id, state.song, state.playing, state.ad, state.refused, state.deaf),
                         ("id1", "Tone 1, Test", True, False, "", ""))
        self.assertEqual(state.art, "https://x/big.jpg")
        self.assertIn("--disable-features=HardwareMediaKeyHandling", self.window._process.args)   # else the keys of the
                                                                # keyboard pause the Echo, not what the PC plays

        sound = self.listen(1)                                  # stereo, 48 kHz, as loud as the page made it
        self.assertAlmostEqual(len(sound) / 96000, 1, delta=0.25)
        self.assertAlmostEqual(max(sound), 8000, delta=200)
        self.assertEqual(sound[0::2], sound[1::2])

        self.window.hold(from_start=True)
        time.sleep(0.2)
        self.assertEqual(len(self.listen(0.4)), 0)
        state = self.window.state()
        self.assertEqual((state.playing, state.time), (False, 0))

        self.window.go()
        self.assertTrue(self.until(lambda: self.heard))
        time.sleep(3.5)
        before = self.window.state().time
        self.window.hold()                                      # a little back: that part was still on its way
        self.assertAlmostEqual(self.window.state().time, before - 3, delta=0.3)

        self.window.skip(1)
        self.assertEqual(self.until(lambda: self.window.state()).title, "Tone 2")

        again = MusicWindow(self.heard.append, profile=self.window.profile)     # the program was started again
        self.addCleanup(again.close)
        again.open(self.url)
        self.assertTrue(self.until(lambda: again.state().time > 0.1))
        self.assertGreater(len(self.listen(0.5)), 0)

        self.assertTrue(self.window._in_use())                  # a real browser keeps its lock, and gives it back
        again.close()
        self.assertTrue(self.until(lambda: not self.window._in_use()))
        self.assertTrue(self.until(lambda: not self.window.is_open()))
        with self.assertRaises(ConnectionError):
            self.window.state()


if __name__ == "__main__":
    unittest.main()
