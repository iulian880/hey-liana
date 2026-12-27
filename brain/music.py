"""Music on the Echo: YouTube Music plays in a small browser window on the PC, its sound goes to the Echo.

* The window is a Chrome or Edge with a profile of its own, driven over its DevTools connection on
  this computer only. It is the ordinary site: its questions are the user's to answer, never ours,
  and so is the sign-in (with a Premium account there are no advertisements).
* The page hands over the sound of its player instead of playing it on the PC. So the PC stays
  silent, and nothing else the PC plays can reach the Echo.
* The music waits while someone talks to the assistant, and goes on where it was.
"""
from __future__ import annotations

import base64
import binascii
import http.client
import json
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Protocol

from tools import Tool, ToolError

log = logging.getLogger("echo.music")

SITE = "https://music.youtube.com/"
PROFILE = Path(__file__).resolve().parent.parent / "music-profile"
FILTERS = {"artist": "artists", "song": "songs", "album": "albums", "playlist": "playlists"}
VOLUME_STEP = 0.1
SIGN_IN_WITHIN_S = 600
SETTLED_S = 5                                            # a browser that closes, or starts itself again, needs less
BACK_S = 3                                               # the Echo is about two behind the page, and one to repeat
ECHO_BACK_WITHIN_S = 120                                 # later, nobody expects the music any more
CANCELLED = "NOT DONE. The user stopped the assistant"

STILL_OPEN = ("o fereastră YouTube Music e încă deschisă; închide-o (și asistentul, dacă merge), apoi pornește din nou")

CONSENT = ("Google asks for consent in the music window on the PC. Only the user may answer: tell them to choose "
           "there once, then to ask for the music again")

# Runs in every page before the page's own code. A main-thread processor, because the site allows no audio module
# of ours; the browser queues its calls, so a busy page delays the sound but loses none.
TAP = r"""(() => {
  if (window !== window.top || window.echo) return;
  const echo = window.echo = {held: false, problem: ''};
  const hook = () => {
    const video = document.querySelector('video');
    if (!video) return setTimeout(hook, 100);
    try {
      const context = new AudioContext({sampleRate: 48000}), tap = context.createScriptProcessor(4096, 2, 2);
      tap.onaudioprocess = ({inputBuffer}) => {
        if (echo.held) return;
        const left = inputBuffer.getChannelData(0), right = inputBuffer.getChannelData(1);
        const both = new Int16Array(2 * left.length), whole = x => 32767 * Math.max(-1, Math.min(1, x));
        for (let i = 0; i < left.length; i++) { both[2 * i] = whole(left[i]); both[2 * i + 1] = whole(right[i]) }
        window.echoSound(btoa(String.fromCharCode.apply(null, new Uint8Array(both.buffer))));
      };
      context.createMediaElementSource(video).connect(tap).connect(context.destination);  // and leaves it silent
    } catch (error) { echo.problem = String(error) }
  };
  hook();
})()"""

# While an advertisement plays, the player says nothing about itself and the media session names the advertiser.
STATE = """(() => {
  const player = document.querySelector('#movie_player'), video = document.querySelector('video');
  if (!video || !player || !player.getVideoData) return {host: location.hostname};
  const ad = player.classList.contains('ad-showing'), data = player.getVideoData() || {};
  const song = !ad && navigator.mediaSession.metadata || {title: data.title, artist: data.author};
  const {status, reason} = (player.getPlayerResponse() || {}).playabilityStatus || {};
  return {host: location.hostname, playing: !video.paused && video.readyState > 2 && video.currentTime > 0, ad,
          time: ad ? 0 : player.getCurrentTime() || 0, id: data.video_id || '', title: song.title || '',
          artist: song.artist || '', art: ((song.artwork || []).at(-1) || {}).src || '', refused: status && status !== 'OK' ? reason || status : '',
          deaf: window.echo ? echo.problem : ''};
})()"""
ACCOUNT = """!window.ytcfg ? '' : ytcfg.get('IS_SUBSCRIBER') ? 'premium' : ytcfg.get('LOGGED_IN') ? 'free' : 'none'"""
PLAYER = "document.querySelector('#movie_player')"


@dataclass(frozen=True)
class State:
    host: str = ""
    playing: bool = False                                # there is sound: the song, or an advertisement
    ad: bool = False                                     # it comes before the song named here
    time: float = 0
    id: str = ""
    title: str = ""
    artist: str = ""
    art: str = ""                                        # address of its cover
    refused: str = ""                                    # why YouTube does not play it
    deaf: str = ""                                       # why the page cannot hand over its sound

    @property
    def song(self) -> str:
        return ", ".join(filter(None, (self.title, self.artist)))

    @property
    def heard(self) -> str:
        return ("an advertisement of YouTube, then " if self.ad else "") + self.song


class Speaker(Protocol):
    """The Echo's media player (bridge/echo_speaker.py). ConnectionError when the Echo is not there."""

    on_end: Callable[[str], None]                        # why it stopped by itself; "": someone stopped it there
    volume: Optional[float]

    def feed(self, sound: bytes) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def set_volume(self, level: float) -> None: ...


class Window(Protocol):
    def open(self, url: str) -> None: ...
    def state(self) -> State: ...
    def hold(self, from_start: bool = False) -> None: ...
    def go(self) -> None: ...
    def skip(self, step: int) -> None: ...
    def close(self) -> None: ...


# --- finding it ------------------------------------------------------------
def _site() -> Any:
    from ytmusicapi import YTMusic  # lazy: asks the site for a visitor number; no account

    return YTMusic(location="RO")


class Catalogue:
    def __init__(self, site: Callable[[], Any] = _site) -> None:
        self._make, self._site = site, None

    def find(self, kind: str, query: str) -> tuple[str, str]:
        """(what was found, its address)"""
        try:
            self._site = self._site or self._make()
            hits = self._site.search(query, filter=FILTERS[kind])
        except Exception as exc:                         # no network, or the site has changed
            raise ToolError(f"YouTube Music could not be reached ({type(exc).__name__})") from exc
        for hit in hits:
            if place := self._place(kind, hit):
                people = [person["name"] for person in hit.get("artists") or []]
                name = hit.get("title") or hit.get("artist") or ""
                return ", ".join([name.strip(), *people]), f"{SITE}watch?{place}"
        raise ToolError(f"nothing found for this {kind}")

    @staticmethod
    def _place(kind: str, hit: dict) -> Optional[str]:
        if kind == "song":                               # RDAMVM: the song, then similar ones
            return f"v={hit['videoId']}&list=RDAMVM{hit['videoId']}" if hit.get("videoId") else None
        listed = {"artist": hit.get("shuffleId"), "album": hit.get("playlistId"),
                  "playlist": (hit.get("browseId") or "")[2:]}[kind]           # "VL" goes before a playlist's id
        return f"list={listed}" if listed else None


# --- the window ------------------------------------------------------------
def find_browser() -> Optional[Path]:
    """Chrome, else the Edge that every Windows has."""
    if sys.platform == "darwin":
        places = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    else:
        roots = [Path(root) for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA") if (root := os.environ.get(name))]
        places = [root / program for program in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")
                  for root in roots]
    return next((place for place in places if place.is_file()), None)


class _DevTools:
    """One page's DevTools connection: commands from any thread, events on a thread of its own."""

    def __init__(self, url: str, on_sound: Callable[[bytes], None]) -> None:
        self._url, self._on_sound = url, on_sound
        self._lock = threading.Lock()
        self._number = 0
        self._waiting: dict[int, Future] = {}
        self._socket: Any = None
        self._open: Future = Future()
        self.closed = threading.Event()
        threading.Thread(target=self._read, name="music-window", daemon=True).start()
        self._open.result(10)

    def call(self, method: str, **params: Any) -> dict:
        answer: Future = Future()
        with self._lock:
            if self.closed.is_set():
                raise ConnectionError("the music window was closed")
            self._number += 1
            number = self._number
            self._waiting[number] = answer
        try:
            self._socket.send(json.dumps({"id": number, "method": method, "params": params}))
            return answer.result(15)
        except Exception as exc:
            raise ConnectionError(f"the music window does not answer ({type(exc).__name__})") from exc
        finally:
            self._waiting.pop(number, None)

    def _read(self) -> None:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect

        try:
            with connect(self._url, max_size=None, compression=None, proxy=None) as self._socket:
                self._open.set_result(None)
                for message in self._socket:
                    self._handle(json.loads(message))
        except (OSError, WebSocketException) as exc:
            if not self._open.done():
                self._open.set_exception(ConnectionError(f"the music window cannot be reached ({type(exc).__name__})"))
        finally:
            with self._lock:
                self.closed.set()
                waiting = list(self._waiting.values())
            for answer in waiting:
                if not answer.done():
                    answer.set_exception(ConnectionError("the music window was closed"))

    def _handle(self, message: dict) -> None:
        if answer := self._waiting.get(message.get("id", 0)):
            if "error" in message:
                answer.set_exception(ConnectionError(message["error"].get("message", "refused")))
            else:
                answer.set_result(message.get("result", {}))
        elif message.get("method") == "Runtime.bindingCalled":
            try:
                self._on_sound(base64.b64decode(message["params"]["payload"], validate=True))
            except binascii.Error:
                log.debug("the page sent something that is not sound")
        elif message.get("method") == "Page.javascriptDialogOpening":         # "Leave site?"
            self._socket.send(json.dumps({"id": 0, "method": "Page.handleJavaScriptDialog", "params": {"accept": True}}))


class MusicWindow:
    """YouTube Music in a browser window of its own."""

    def __init__(self, on_sound: Callable[[bytes], None], *, profile: Path = PROFILE, browser: Optional[Path] = None,
                 switches: tuple[str, ...] = ()) -> None:
        self.profile = profile
        self._on_sound, self._browser, self._switches = on_sound, browser or find_browser(), switches
        self._port_file = profile / "DevToolsActivePort"                       # the browser writes it
        self._page: Optional[_DevTools] = None
        self._process: Optional[subprocess.Popen] = None                       # if this program started it

    def is_open(self) -> bool:
        return bool(self._page) and not self._page.closed.is_set()

    def open(self, url: str) -> None:
        if not self.is_open():
            self._start()
        self._connected().call("Page.navigate", url=url)

    def state(self) -> State:
        return State(**(self._run(STATE) or {}))

    def account(self) -> str:
        """premium (no advertisements), free, none, or "" while the page has not said."""
        return self._run(ACCOUNT)

    def sign_in(self, patience_s: float = SIGN_IN_WITHIN_S) -> None:
        """An ordinary window where the person signs in themself; returns when they close it.

        Google lets nobody sign in while a program can look into the window, and no program should.
        Trouble is told in Romanian: the person reads it, not Claude.
        """
        if self._address() or self._in_use():
            raise ToolError(STILL_OPEN)
        window = self._browse(SITE)
        used = time.monotonic()
        end = used + patience_s
        while (now := time.monotonic()) < end:
            if window.poll() is None or self._in_use():                        # the one we started may hand over to another
                used = now
            elif now - used > SETTLED_S:
                return
            time.sleep(0.05)
        window.terminate()
        window.wait(10)
        raise ToolError("fereastra a rămas deschisă prea mult")

    def hold(self, from_start: bool = False) -> None:
        """Pause, a little back: that much was still on its way to the Echo."""
        where = "0" if from_start else f"Math.max(0, {PLAYER}.getCurrentTime() - {BACK_S})"
        self._run(f"echo.held = true, {PLAYER}.pauseVideo(), "
                  f"{PLAYER}.classList.contains('ad-showing') || {PLAYER}.seekTo({where}), true")

    def go(self) -> None:
        self._run(f"echo.held = false, {PLAYER}.playVideo(), true")

    def skip(self, step: int) -> None:
        self._run(f"{PLAYER}.{'nextVideo' if step > 0 else 'previousVideo'}(), {PLAYER}.playVideo(), true")

    def close(self) -> None:
        if self.is_open():
            try:
                self._connected().call("Browser.close")
            except ConnectionError:
                pass                                                           # it closes before it answers
        if self._process:
            try:
                self._process.wait(5)
            except subprocess.TimeoutExpired:
                log.warning("the music window is still closing")

    def _connected(self) -> _DevTools:
        if not self._page:
            raise ConnectionError("the music window is not open")
        return self._page

    def _run(self, script: str) -> Any:
        answer = self._connected().call("Runtime.evaluate", expression=script, returnByValue=True, userGesture=True)
        if problem := answer.get("exceptionDetails"):
            raise ConnectionError(f"the music page is not ready ({problem.get('text', 'error')})")
        return answer.get("result", {}).get("value")

    def _start(self) -> None:
        address = self._address()                                              # one left open by an earlier start
        if not address:
            address = self._launch()
        page = _DevTools(address, self._on_sound)
        for method, params in (("Page.enable", {}), ("Runtime.enable", {}), ("Runtime.addBinding", {"name": "echoSound"}),
                               ("Emulation.setFocusEmulationEnabled", {"enabled": True}),      # it also plays minimised
                               ("Page.addScriptToEvaluateOnNewDocument", {"source": TAP})):
            page.call(method, **params)
        self._page = page

    def _browse(self, *arguments: str) -> subprocess.Popen:
        if not self._browser:
            raise ToolError("music needs Chrome or Edge on the PC")
        self.profile.mkdir(parents=True, exist_ok=True)
        return subprocess.Popen(
            [str(self._browser), f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
             *self._switches, *arguments],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _in_use(self) -> bool:
        """Whether a browser runs on the profile, also one that tells no address. A crash may leave the lock behind."""
        if sys.platform == "win32":
            try:
                (self.profile / "lockfile").unlink(missing_ok=True)            # a running browser lets nobody delete it
                return False
            except PermissionError:
                return True
        try:
            os.kill(int(os.readlink(self.profile / "SingletonLock").rpartition("-")[2]), 0)     # asks, does no harm
            return True
        except (OSError, ValueError):
            return False

    def _launch(self) -> str:
        end = time.monotonic() + SETTLED_S
        while self._in_use():
            if time.monotonic() > end:
                raise ToolError("another YouTube Music window is still open on the PC; the user has to close it first")
            time.sleep(0.1)
        self._port_file.unlink(missing_ok=True)
        self._process = self._browse(
            "--remote-debugging-port=0", "--autoplay-policy=no-user-gesture-required",
            "--disable-backgrounding-occluded-windows",                        # else a covered window loads no music
            "--disable-features=HardwareMediaKeyHandling",                     # those keys are for what the PC plays
            "--window-size=420,640",
            "--app=data:text/html,<title>Music</title>")                       # about:blank would open one with tabs
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if address := self._address():
                return address
            time.sleep(0.1)
        raise ToolError("the browser for the music did not start")

    def _address(self) -> Optional[str]:
        """Where a page of the running browser can be reached; None if it does not run."""
        def ask(method: str, path: str) -> Any:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                connection.request(method, path)
                return json.load(connection.getresponse())
            finally:
                connection.close()

        try:
            port = int(self._port_file.read_text().split()[0])
            pages = [page for page in ask("GET", "/json") if page.get("type") == "page"]
            pages.sort(key=lambda page: not page["url"].startswith(SITE))
            page = pages[0] if pages else ask("PUT", "/json/new?about:blank")  # its window was closed, but it runs on
            return page["webSocketDebuggerUrl"]
        except (OSError, ValueError, LookupError, http.client.HTTPException):
            return None


# --- what the user wants ---------------------------------------------------
@contextmanager
def told_to_claude() -> Iterator[None]:
    try:
        yield
    except ConnectionError as exc:
        raise ToolError(str(exc)) from exc


class Music:
    def __init__(self, speaker: Speaker, *, window: Optional[Window] = None, catalogue: Any = None,
                 patience_s: float = 20, look_every_s: float = 0.2, clock: Callable[[], float] = time.monotonic) -> None:
        self._speaker, self._catalogue = speaker, catalogue or Catalogue()
        self._window: Window = window or MusicWindow(speaker.feed)
        self._patience_s, self._look_every_s, self._clock = patience_s, look_every_s, clock
        self._lock = threading.RLock()                   # one thing at a time, in this order
        self._work = ThreadPoolExecutor(1, "music")
        self._loaded = False                             # there is a song in the window
        self._wanted = False                             # and the user wants to hear it
        self._sounding = False                           # the Echo plays it
        self._shown: Optional[dict] = None               # what a display saw last
        self._talking = False                            # someone talks to the assistant
        self._trouble = ""                               # why it is silent, if the user does not know
        self._lost: Optional[float] = None               # when the Echo was found gone
        self._cancels = self._heeded = 0                 # what is being done stops when they differ
        speaker.on_end = lambda why: self._later(self._ended, why)

    # --- the bridge: never waits, the browser may take a moment -------------
    def turn(self, active: bool) -> None:
        """Someone started or finished talking to the assistant."""
        self._later(self._turn, active)

    def cancel(self) -> None:
        """The user stopped the assistant: give up what a tool is doing now. Waits for nothing."""
        self._cancels += 1

    def now(self) -> Optional[dict]:
        """For a display that looks often: what is on, told at once even while a song is being found."""
        if not self._lock.acquire(blocking=False):
            return {**(self._shown or {}), "busy": True}
        try:
            song = self._window.state() if self._loaded else None
            self._shown = song and {"title": song.title, "artist": song.artist, "art": song.art, "ad": song.ad,
                                    "playing": self._is_on(song), "busy": False}
        except ConnectionError:
            self._shown = None
        finally:
            self._lock.release()
        return self._shown

    def settled(self) -> None:
        """Wait until everything asked so far is done."""
        self._work.submit(lambda: None).result()

    def close(self) -> None:
        self._work.shutdown(cancel_futures=True)
        self._window.close()

    # --- the tools ---------------------------------------------------------
    def play(self, kind: str, query: str) -> str:
        with self._doing():
            try:
                found, url = self._catalogue.find(kind, query)
            except ToolError as exc:
                still = ". The music from before goes on after your answer; pause it if they do not want that"
                raise ToolError(f"{exc}{still if self._wanted and self._talking else ''}") from exc
            self._heed()
            self._silence()
            before, self._loaded, self._wanted = self._loaded, False, False
            try:
                with told_to_claude():
                    self._window.open(url)
                    song = self._settle(State())
            except ToolError as exc:
                gone = ". The music from before is gone; to have it back, ask for it with music_play"
                raise ToolError(f"{exc}{gone if before else ''}") from exc
            self._loaded = True
            return f"Found the {kind}: {found}. {self._begin(song)}"

    def control(self, action: str) -> str:
        with self._doing():
            if action == "status":
                return self._status()
            if not self._loaded:
                raise ToolError("no music was started")
            with told_to_claude():
                if action == "pause":
                    self._wanted = False
                    self._silence()
                    return "The music is paused."
                if action == "resume":
                    return self._begin(self._window.state(), from_start=False)
                before = self._window.state()
                self._silence()
                self._window.skip(1 if action == "next" else -1)
                return self._begin(self._settle(before))

    def volume(self, action: str, level: Optional[int] = None) -> str:
        if action == "set":
            if level is None:
                raise ToolError("level is needed for set")
            wanted = level / 100
        else:
            if self._speaker.volume is None:
                raise ToolError("the Echo has not told its volume yet; use set with a level")
            step = VOLUME_STEP if action == "up" else -VOLUME_STEP
            wanted = min(1.0, max(0.0, self._speaker.volume + step))
        with told_to_claude():
            self._speaker.set_volume(wanted)
        return f"The Echo's volume is now {round(wanted * 100)}%."

    # --- with the lock -----------------------------------------------------
    @contextmanager
    def _doing(self) -> Iterator[None]:
        """One thing the user asked for, unless they change their mind meanwhile."""
        asked = self._cancels
        with self._lock:
            self._heeded = asked
            yield

    def _heed(self) -> None:
        if self._cancels != self._heeded:
            raise ToolError(CANCELLED)

    def _begin(self, song: State, from_start: bool = True) -> str:
        """The song is to be heard: now, or after the answer about it was spoken."""
        self._heed()
        self._wanted, trouble, self._trouble = True, self._told_trouble(), ""
        if self._talking:
            if from_start:
                self._window.hold(from_start=True)
            return f"On the Echo right after your answer: {song.heard}.{trouble}"
        if not self._sounding:
            self._sound()
        elif not song.playing:                           # it was paused in its own window
            self._window.go()
        if not self._sounding:                           # nobody waits for a spoken answer: say it now
            self._wanted = False
            raise ToolError(self._trouble)
        return f"Playing on the Echo: {song.heard}.{trouble}"

    def _sound(self) -> None:
        self._window.go()
        try:
            self._speaker.start()
        except OSError as exc:
            log.warning("no music on the Echo: %s", exc)
            self._window.hold()
            self._trouble = str(exc)
            if isinstance(exc, ConnectionError):         # it may soon be back
                self._lost = self._lost or self._clock()
            else:
                self._wanted = False
            return
        self._sounding, self._lost = True, None

    def _silence(self) -> None:
        if self._sounding:
            self._sounding = False
            self._speaker.stop()                         # first: it is the one that is heard
            self._window.hold()

    def _settle(self, before: State) -> State:
        """Wait until another song than ``before`` really plays."""
        try:
            return self._watch(before)
        except ToolError:
            try:
                self._window.hold(from_start=True)       # nor may it start later, unheard
            except ConnectionError:
                log.debug("there is no player on the page")
            raise

    def _watch(self, before: State) -> State:
        end, now = time.monotonic() + self._patience_s, State()
        while time.monotonic() < end:
            self._heed()
            now = self._window.state()
            if now.host.startswith("consent."):
                raise ToolError(CONSENT)
            if now.refused:
                raise ToolError(f"YouTube Music does not play it: {now.refused}")
            if now.playing and now.id and (now.id != before.id or now.time < before.time):
                if now.deaf:
                    raise ToolError(f"the sound cannot be taken from the browser: {now.deaf}")
                return now
            time.sleep(self._look_every_s)
        log.warning("the music page is stuck at %s", now)
        raise ToolError(f"YouTube Music did not start playing within {self._patience_s:.0f} seconds")

    def _status(self) -> str:
        if not self._loaded:
            return "No music was started." + self._told_trouble()
        try:
            song = self._window.state()
        except ConnectionError as exc:
            return f"No music: {exc}."
        return f"{'Playing' if self._is_on(song) else 'Paused'}: {song.heard}.{self._told_trouble()}"

    def _is_on(self, song: State) -> bool:
        """It is heard, or goes on by itself after the conversation."""
        return self._wanted and not self._lost and (song.playing or self._talking)

    def _told_trouble(self) -> str:
        return f" Last time it stopped because {self._trouble}." if self._trouble else ""

    # --- on the music's own thread -------------------------------------------
    def _later(self, job: Callable[..., None], *args: Any) -> None:
        def run() -> None:
            try:
                with self._lock:
                    job(*args)
            except Exception as exc:                     # nobody waits for the result
                log.warning("music: %s failed (%s: %s)", job.__name__.strip("_"), type(exc).__name__, exc)

        try:
            self._work.submit(run)
        except RuntimeError:
            log.debug("music is closing")

    def _turn(self, active: bool) -> None:
        self._talking = active
        if self._lost and self._clock() - self._lost > ECHO_BACK_WITHIN_S:
            self._wanted, self._lost = False, None
        if active:
            self._silence()
        elif self._wanted and not self._sounding:
            self._sound()

    def _ended(self, why: str) -> None:
        self._sounding = self._wanted = False
        self._trouble = why
        self._window.hold()


def music_tools(music: Music) -> list[Tool]:
    def choice(*values: str, **more: Any) -> dict:
        return {"type": "string", "enum": list(values), **more}

    return [
        Tool("music_play", "Play music from YouTube Music on this Echo. The result names what was found: tell the user. "
                           "If it is not what they meant, try once more with other words.",
             {"kind": choice(*FILTERS, description="artist: that artist's songs. song: one song, then similar ones. "
                                                   "playlist: also for a genre, a mood or an occasion."),
              "query": {"type": "string", "maxLength": 200,
                        "description": "The name, spelled right; for a song or an album also the artist."}},
             ("kind", "query"), music.play),
        Tool("music_control", "Control the music on the Echo. pause also means stop. "
                              "status tells the song, and why the music stopped by itself.",
             {"action": choice("pause", "resume", "next", "previous", "status")}, ("action",), music.control),
        Tool("echo_volume", "Change how loud the Echo is, its voice and its music. set needs level.",
             {"action": choice("up", "down", "set"),
              "level": {"type": "integer", "minimum": 0, "maximum": 100, "description": "Percent, for set."}},
             ("action",), music.volume),
    ]
