"""Small real checks of the parts that work on this PC. Free, and without the Echo.

    python windows/checks.py voice|chain|windows|clock|weather|claude|account|music
"""

from __future__ import annotations

import asyncio
import http.client
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "bridge"), str(ROOT / "brain"), str(ROOT / "windows")]

import firewall  # noqa: E402

from adapters import RATE, LocalSTT, piper_voice, write_wav  # noqa: E402
from claude_pc import PLAN, ClaudeCode, login_method  # noqa: E402
from echo_speaker import FRAME, SoundStream, wav_header  # noqa: E402
from echo_speaker import RATE as MUSIC_RATE  # noqa: E402
from get_model import model_path  # noqa: E402
from music import SITE, Music, MusicWindow, find_browser  # noqa: E402
from pc import DEFAULT_APPS, VOLUME_DOWN, VOLUME_UP, WindowsPC  # noqa: E402
from stt_check import read_wav, word_errors  # noqa: E402
from tools import ToolError  # noqa: E402
from weather import weather_tool  # noqa: E402

SAMPLE = ("Bună! Sunt Liana, vocea asistentului tău. Pornesc muzica pe Spotify, îți citesc știrile de pe HotNews "
          "și îți spun ce a mai făcut Claude Code. Mă auzi clar?")


def play_on_this_pc(path: Path) -> None:
    if sys.platform != "win32":
        print("(sunetul se redă doar pe Windows)")
        return
    import winsound

    player: Any = winsound
    try:
        player.PlaySound(str(path), player.SND_FILENAME)
    except RuntimeError:
        print(f"PC-ul nu are o ieșire de sunet pornită. Vocea e în {path.name}.")


def voice(tts: Any = None, play: Optional[Callable[[Path], None]] = play_on_this_pc,
          path: Path = ROOT / "mostra-liana.wav") -> None:
    """Exactly the sound the Echo will get."""
    tts = tts or piper_voice(model_path("liana"))
    started = time.perf_counter()
    pcm = b"".join(tts(SAMPLE))
    if not pcm:
        raise SystemExit("vocea nu a scos niciun sunet")
    print(f"{len(pcm) / 2 / RATE:.1f} s de vorbire, făcute în {time.perf_counter() - started:.2f} s")
    write_wav(path, pcm)
    print(f"salvată în {path.name}")
    if play:
        play(path)


def chain(stt: Any = None, tts: Any = None) -> None:
    """A recorded question goes the whole way the Echo's will: speech, a pretend answer, voice."""
    from main import build_brain

    stt = stt or LocalSTT(model_path())
    tts = tts or piper_voice(model_path("liana"))
    stt.load()
    print(f"device: {stt.device}")
    question = read_wav(ROOT / "bridge" / "fixtures" / "cat_e_ceasul.wav")
    answer = build_brain("fake").reply

    started = time.perf_counter()
    stt.reset()
    stt.feed(question)
    heard = stt.finish()
    print(f"auzit: {heard}")
    if word_errors("Cât e ceasul?", heard) > 1:
        raise SystemExit("întrebarea era „Cât e ceasul?”")
    if not next(iter(tts(answer(heard))), b""):
        raise SystemExit("vocea nu a scos niciun sunet")
    print(f"primul sunet: după {time.perf_counter() - started:.2f} s")


def windows(pc: Any = None) -> None:
    """Only what can be undone: nothing is locked, put to sleep or shut down."""
    pc = pc or WindowsPC()
    pc.press(VOLUME_DOWN)
    pc.press(VOLUME_UP)
    pc.open(DEFAULT_APPS["Calculator"])
    print("trimise: volum mai încet, volum mai tare, deschide Calculatorul")


def clock(zone: Optional[str] = None, west: int = time.timezone) -> None:
    """The Echo asks this PC for the time and the time zone, and its alarms ring by them."""
    from aioesphomeapi.posix_tz import parse_posix_tz
    from aioesphomeapi.timezone import get_local_timezone

    zone = asyncio.run(get_local_timezone()) if zone is None else zone            # what the Echo will be told
    try:
        right = parse_posix_tz(zone).std_offset_seconds == west
    except ValueError:
        right = False
    if not right:
        raise SystemExit(f"boxa ar primi alt ceas: fusul orar nu e cel al PC-ului („{zone}”), deci alarmele ar suna la altă oră")
    print(f"ora boxei: {time.strftime('%H:%M')}, fusul {zone.split(',')[0]}")


def weather() -> None:
    report = json.loads(weather_tool(None).run(city="București"))
    print(f"vremea: {report['place']}, {report['now']['temperature_c']} °C")


def login_command(root: Path = ROOT) -> str:
    """Ready to paste into PowerShell, whatever folder it is in."""
    program = root / ".venv" / "Lib" / "site-packages" / "claude_agent_sdk" / "_bundled" / "claude.exe"
    return (f'& "{program}"' if " " in str(program) else str(program)) + " auth login"


def claude(sessions: Optional[Callable[[], list]] = None, login: Callable[[], str] = login_method) -> None:
    """Reads counts and the sign-in state. No task is started, so nothing is used from any plan."""
    found = (sessions or (lambda: ClaudeCode().sessions(100)))()
    print(f"sesiuni găsite: {len(found)}")
    method = login()
    print("conectat: da" if method == PLAN else f"conectat: nu ({method})")
    if method != PLAN:
        print(f"DE FĂCUT: conectează-te cu abonamentul tău Claude. Deschide PowerShell și lipește: {login_command()}")


class Visitor:
    """Stands in for the Echo: fetches the sound from the PC's address on the network, and measures it."""

    volume: Optional[float] = None

    def __init__(self, here: str) -> None:
        self.on_end: Callable[[str], None] = lambda why: None
        self.here = here
        self.heard = 0                                    # bytes, from the first one that is not silence
        self.since: Optional[float] = None
        self._stream = SoundStream(lambda why: self.on_end(why))
        self.feed = self._stream.feed

    def start(self) -> None:
        threading.Thread(target=self._visit, args=(self._stream.open(self.here),), daemon=True).start()

    def stop(self) -> None:
        self._stream.shut()

    def set_volume(self, level: float) -> None: ...

    def close(self) -> None:
        self._stream.close()

    def _visit(self, url: str) -> None:
        place = urlsplit(url)
        connection = http.client.HTTPConnection(place.hostname or "", place.port, timeout=15)
        try:
            connection.request("GET", place.path)
            sound = connection.getresponse()
            self.here = place.hostname or ""
            sound.read(len(wav_header()))
            while block := sound.read(MUSIC_RATE * FRAME // 50):
                if self.since is None and any(block):
                    self.since = time.monotonic()
                elif self.since:
                    self.heard += len(block)
        except (OSError, http.client.HTTPException) as exc:
            print(f"sunetul s-a oprit: {type(exc).__name__}")
        finally:
            connection.close()


def account(make_window: Callable[..., Any] = MusicWindow) -> None:
    """The person signs in to YouTube. Only they see the window, and only Google sees the password."""
    print("ACUM: în fereastra YouTube Music apasă „Conectează-te” (dreapta sus), intră în contul tău Premium, apoi închide "
          "fereastra. Dacă ești deja conectat sau vrei muzică cu reclame, doar închide-o.")
    try:
        make_window(lambda sound: None).sign_in()
    except ToolError as exc:
        raise SystemExit(f"conectarea la YouTube nu s-a terminat: {exc}") from exc


def music(make_window: Callable[..., Any] = MusicWindow, catalogue: Any = None, seconds: float = 6, patience_s: float = 180,
          look_every_s: float = 0.5, here: str = "192.0.2.1", network: Callable[[str], str] = firewall.network,
          allowed: Optional[Callable[[str], Optional[bool]]] = None) -> None:
    """A real song goes the whole way to the address where the Echo will fetch it. The PC stays silent.

    ``here`` only decides which of the PC's networks is used: this one, outside, means the one to the internet.
    """
    if not (browser := find_browser()):
        raise SystemExit("muzica are nevoie de Chrome sau Edge")
    print(f"browser: {browser.name}")
    visitor = Visitor(here)
    window = make_window(visitor.feed)
    player = Music(visitor, window=window, catalogue=catalogue)
    try:
        _open_site(window, patience_s, look_every_s)
        print(player.play("artist", "Nicolae Guță"))
        _measure(visitor, window, seconds, min(30, patience_s), look_every_s)
        _tell_account(window.account())
        if allowed or sys.platform == "win32":
            _check_firewall(visitor.here, network, allowed or _allowed, patience_s, look_every_s)
    except (ConnectionError, ToolError) as exc:
        raise SystemExit(f"muzica nu a pornit: {exc}") from exc
    finally:
        player.close()
        visitor.close()


def _tell_account(account: str) -> None:
    print("cont YouTube: " + {"premium": "Premium, fără reclame", "free": "conectat, dar fără Premium, deci cu reclame"}
          .get(account, "neconectat, deci cu reclame"))
    if account != "premium":
        print("DE FĂCUT: dacă vrei muzica fără reclame, pornește CONECTEAZA-YOUTUBE.cmd și intră în contul tău Premium.")


def _open_site(window: Any, patience_s: float, look_every_s: float) -> None:
    """The first time Google asks about cookies. That answer is the person's, so wait for it."""
    window.open(SITE)
    told, end = False, time.monotonic() + patience_s
    while time.monotonic() < end:
        try:
            host = window.state().host
        except ConnectionError:                           # between two pages; or the person closed the window
            if not window.is_open():
                raise
            host = ""
        if host == urlsplit(SITE).hostname:
            return
        if host.startswith("consent.") and not told:
            told = True
            print("ACUM: Google te întreabă ceva în fereastra YouTube Music. Alege tu acolo; eu aștept.")
        time.sleep(look_every_s)
    raise SystemExit("întrebarea Google din fereastra YouTube Music a rămas fără răspuns" if told
                     else "YouTube Music nu s-a deschis")


def _measure(visitor: Visitor, window: Any, seconds: float, patience_s: float, look_every_s: float) -> None:
    end = time.monotonic() + patience_s
    while not visitor.since and time.monotonic() < end:
        time.sleep(look_every_s)
    if not visitor.since:
        raise SystemExit("melodia merge, dar la boxă ar ajunge doar liniște")
    time.sleep(seconds)
    took, got = time.monotonic() - visitor.since, visitor.heard / FRAME / MUSIC_RATE
    print(f"muzica: {window.state().song}, {got:.1f} s de sunet în {took:.1f} s")
    if got < 0.8 * took:
        raise SystemExit("sunetul vine cu întreruperi")


def _allowed(kind: str) -> Optional[bool]:
    return firewall.verdict(firewall.rules(), firewall.program(), kind)


def _check_firewall(here: str, network: Callable[[str], str], allowed: Callable[[str], Optional[bool]],
                    patience_s: float, look_every_s: float) -> None:
    """The visitor above came from this PC, which Windows never stops. The Echo comes from outside."""
    kind = network(here)
    print(f"rețeaua: {kind or 'necunoscută'}")
    if not (kind == "Public" and allowed(kind)):
        if kind == "Public":
            print("DE FĂCUT: Windows crede că rețeaua de acasă e publică și ține boxa afară. Setări → Rețea și internet → "
                  "proprietățile conexiunii → alege „Rețea privată”.")
        kind = "Private" if kind in ("", "Public") else kind
    if (answer := allowed(kind)) is None:
        print("ACUM: dacă Windows te întreabă de Python, bifează rețelele private și apasă „Permite”.")
        end = time.monotonic() + patience_s
        while (answer := allowed(kind)) is None and time.monotonic() < end:
            time.sleep(look_every_s)
    print("paravan: " + {True: "lasă boxa să ia muzica", False: "blochează Python", None: "nicio regulă pentru Python"}[answer])
    if not answer:
        print("DE FĂCUT: lasă boxa să ajungă la PC. Caută în Start „Windows Firewall”, deschide „Permite unei aplicații”, "
              "apasă „Modificare setări” și bifează Python la rețele private. Dacă nu e în listă, adaugă programul "
              f"{firewall.program()}. Dacă ai alt program de protecție, cu paravanul lui, permite Python acolo.")


CHECKS = {check.__name__: check for check in (voice, chain, windows, clock, weather, claude, account, music)}

if __name__ == "__main__":
    CHECKS[sys.argv[1]]()
