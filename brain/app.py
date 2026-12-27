"""The phone app: a small web page this PC serves at home, for one's own phone.

* It opens at http://jarvis.local:8765 on the home network only; nothing goes over the internet.
* A phone is let in with a six-digit code that only the PC shows (or the Echo says). It then gets
  an address with a long secret in it, which its home screen remembers. Whoever has that address
  may do what the buttons do, so it is written nowhere else and never sent to another site.
* The buttons run the same tools Claude has, but only those in BUTTONS, and the risky ones ask first.
* A typed message goes to Claude, in a conversation apart from the spoken one.
"""
from __future__ import annotations

import contextlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs

from clock import Clock
from journal import Journal
from tools import Tool, Toolbox, ToolError

log = logging.getLogger("echo.app")

ROOT = Path(__file__).resolve().parent.parent
PAGES, KEY_FILE = ROOT / "app", ROOT / "phone-key.txt"
NAME, PORT = "jarvis.local", 8765
CODE_LASTS_S, TRIES, LOCKED_S = 10 * 60, 5, 10 * 60
LONGEST_WORDS, MOST_BYTES = 2000, 10_000

BUTTONS = frozenset(("music_play music_control echo_volume alarm_set alarm_change timer_start timer_cancel "
                     "pc_open pc_media pc_volume pc_power").split())
TYPES = {"css": "text/css", "js": "text/javascript", "png": "image/png", "webmanifest": "application/manifest+json"}
RULES = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                                    "manifest-src 'self'; img-src 'self' https://*.googleusercontent.com https://*.ytimg.com; "
                                    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
         "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}

STOPPED = "Oprit."
UNREACHABLE = "Claude nu răspunde acum. Pe PC, în fereastra programului, scrie de ce."
BUSY = "Liana încă răspunde la mesajul dinainte."
IN_ROMANIAN = (                                          # the tools speak English, to Claude
    ("not connected|does not answer", "Boxa nu e conectată."),
    ("has not told its volume", "Boxa nu a spus încă ce volum are. Încearcă peste câteva secunde."),
    ("asks for consent", "Google te întreabă ceva în fereastra de muzică de pe PC. Răspunde acolo, apoi încearcă din nou."),
    ("window is still open", "Pe PC e deschisă încă o fereastră YouTube Music. Închide-o, apoi încearcă din nou."),
    ("nothing found", "Nu am găsit nimic. Încearcă alt nume."),
    ("does not play it", "YouTube Music nu vrea să pornească melodia asta. Încearcă alta."),
    ("did not start playing", "Melodia nu a pornit la timp. Încearcă din nou."),
    ("could not be reached", "YouTube Music nu răspunde. PC-ul are internet?"),
    ("no music was started|window is not open", "Nu e pornită nicio muzică."),
    ("no such timer|no alarm", "Nu mai există. Lista s-a schimbat între timp."),
    ("nothing was planned", "Nu era nimic de anulat."),
    ("could not open", "Windows nu a putut deschide programul."),
)


def in_romanian(trouble: str) -> str:
    return next((said for pattern, said in IN_ROMANIAN if re.search(pattern, trouble)), "Nu a mers. Încearcă din nou.")


def is_near(address: str) -> bool:
    """An address of this house, not of the internet."""
    try:
        return ipaddress.ip_address(address).is_private
    except ValueError:
        return False


def own_address(towards: str) -> str:
    """This PC's address in the network that leads to ``towards``."""
    for host in (towards, "192.0.2.1"):                  # the second one is nowhere: the way to the internet
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((host, 9))                 # sends nothing
                return probe.getsockname()[0]
            except OSError:
                continue
    return "127.0.0.1"


def is_here(host: str) -> bool:
    """This very computer: a simulator, not a real Echo."""
    return host == "localhost" or host.startswith("127.")


def _register(address: str, port: int) -> Any:
    from zeroconf import ServiceInfo, Zeroconf           # comes with aioesphomeapi

    radio = Zeroconf(interfaces=[address])
    try:
        radio.register_service(ServiceInfo("_http._tcp.local.", "Jarvis._http._tcp.local.", port,
                                           addresses=[socket.inet_aton(address)], server=f"{NAME}."), allow_name_change=True)
    except BaseException:
        radio.close()
        raise
    return radio


def announce(echo_host: str, port: int, *, every: float = 5) -> Callable[[], None]:
    """This PC answers to jarvis.local, also after its network came late or changed, until the returned function is called."""
    over = threading.Event()

    def speak() -> None:                                 # on its own thread: zeroconf waits, and may not in an event loop
        radio, known = None, ""
        while True:
            address = "" if over.is_set() else own_address(echo_host)
            if address != known:
                known = address
                if radio:
                    with contextlib.suppress(Exception): # it says goodbye in a network that may be gone
                        radio.close()
                    radio = None
                if address and (is_here(echo_host) or not is_here(address)):
                    log.warning("Aplicația pentru telefon: http://%s:%d sau http://%s:%d", NAME, port, address, port)
                    try:
                        radio = _register(address, port)
                    except Exception as exc:
                        log.warning("the name %s does not work here (%s); the address does", NAME, type(exc).__name__)
            if over.is_set():
                return
            over.wait(every)

    def quiet() -> None:
        over.set()
        speaker.join(5)

    speaker = threading.Thread(target=speak, name="announce", daemon=True)
    speaker.start()
    return quiet


class Phones:
    """Which phones may enter: those that once typed the code of the day."""

    def __init__(self, file: Optional[Path] = None, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._file, self._clock = file or KEY_FILE, clock
        self._lock = threading.Lock()
        self._code, self._until, self._wrong, self._locked = "", 0.0, 0, float("-inf")
        self.key = self._load()

    def code(self) -> str:
        """Six digits to type on the phone; "" for a while after too many wrong ones."""
        with self._lock:
            now = self._clock()
            if now < self._locked:
                return ""
            if not self._code or now > self._until:
                self._code, self._until, self._wrong = f"{secrets.randbelow(10**6):06}", now + CODE_LASTS_S, 0
            return self._code

    def pair(self, code: str) -> str:
        """The key, for the right code."""
        with self._lock:
            if not self._code or self._clock() > self._until:
                return ""
            if hmac.compare_digest(code.encode(), self._code.encode()):
                self._code = ""
                return self.key
            self._wrong += 1
            if self._wrong >= TRIES:
                self._code, self._locked = "", self._clock() + LOCKED_S
                log.warning("too many wrong codes: no phone can be added for %d minutes", LOCKED_S // 60)
            return ""

    def _load(self) -> str:
        try:
            key = self._file.read_text("utf-8").strip()
            if re.fullmatch(r"[\w-]{32,}", key, re.ASCII):
                return key
        except (OSError, ValueError):
            pass
        key = secrets.token_urlsafe(24)
        try:
            self._file.touch(mode=0o600)
            self._file.write_text(key + "\n", "utf-8")
        except OSError as exc:
            log.warning("the phones will have to be added again next time (%s)", type(exc).__name__)
        return key


def phone_tool(phones: Phones, address: str) -> Tool:
    def phone_code() -> str:
        if not (code := phones.code()):
            raise ToolError(f"too many wrong codes were typed; there is a new one in {LOCKED_S // 60} minutes")
        return (f"The code is {code}, for the next minutes. On the phone, connected to the Wi-Fi of the house, open "
                f"{address} and type it. Say the digits one by one.")

    return Tool("phone_code", "The code that adds a phone to the assistant's app. Only when the user asks for it.", {}, (), phone_code)


class App:
    def __init__(self, phones: Phones, *, toolbox: Toolbox, brain: Any, journal: Journal, clock: Clock, music: Any,
                 volume: Callable[[], Optional[float]], connected: Callable[[], bool], port: int = PORT) -> None:
        self.phones, self.port = phones, port
        self._toolbox, self._brain, self._journal = toolbox, brain, journal
        self._clock, self._music, self._volume, self._connected = clock, music, volume, connected
        tools = {spec["name"]: spec for spec in toolbox.specs}
        self._buttons = BUTTONS & tools.keys()
        self._apps = tools["pc_open"]["input_schema"]["properties"]["name"]["enum"] if "pc_open" in tools else []
        self._lock = threading.Lock()                    # guards the next one
        self._asked: Optional[list[str]] = None          # what Claude is answering a phone; each message is its own list
        self._server: Optional[ThreadingHTTPServer] = None

    def start(self, address: str = "") -> bool:
        """Serve in the background. Without the app the assistant still works, so trouble is only told."""
        handler = type("Handler", (_Handler,), {"app": self})
        try:
            self._server = _Server((address, self.port), handler)
        except OSError as exc:
            log.warning("no phone app: port %d cannot be used (%s)", self.port, exc.strerror)
            return False
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, args=(0.1,), name="app", daemon=True).start()
        return True

    def close(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    # --- what the page asks for ---------------------------------------------
    def state(self) -> dict:
        return {"echo": self._connected(), "volume": self._volume(), "music": self._music.now() if self._music else None,
                "timers": [{"id": timer.id, "name": timer.name, "total": timer.total, "left": self._clock.left(timer)}
                           for timer in self._clock.timers()],
                "talk": self._journal.last, "busy": self._asked is not None, "spent": self._journal.spending(),
                "apps": self._apps, "can": {"music": bool(self._music), "pc": bool(self._apps)}}

    def alarms(self) -> dict:
        try:
            return {"alarms": self._clock.alarms()}
        except ToolError as exc:
            return {"error": in_romanian(str(exc))}

    def talk(self, after: int) -> dict:
        return {"talk": self._journal.after(after)}

    def do(self, tool: str, args: dict, confirmed: bool) -> Optional[dict]:
        """Press a button; None if there is no such button."""
        if tool not in self._buttons:
            return None
        result = self._toolbox.call(tool, args, confirmed=confirmed)
        if result.question:
            return {"question": result.question}
        return {"error": in_romanian(result.content)} if result.is_error else {"done": result.content}

    def say(self, words: str) -> bool:
        """Ask Claude. The answer comes with ``talk``; False while the one before is still on its way."""
        with self._lock:
            if self._asked:
                return False
            self._asked = asked = [words]
        threading.Thread(target=self._answer, args=(asked,), name="phone talk", daemon=True).start()
        return True

    def stop(self) -> None:
        """Done at once: the request to Claude cannot be interrupted, but nobody waits for it any more."""
        if asked := self._asked:
            self._brain.cancel()
            if self._music:
                self._music.cancel()
            self._end(asked, STOPPED)

    def _answer(self, asked: list[str]) -> None:
        try:
            answer = self._brain.reply(asked[0])
            said, asks = str(answer) or STOPPED, getattr(answer, "listen", False)
        except Exception:
            if self._asked is asked:
                log.exception("Claude could not be asked")
            said, asks = UNREACHABLE, False
        self._end(asked, said, asks)

    def _end(self, asked: list[str], said: str, asks: bool = False) -> None:
        with self._lock:
            if self._asked is not asked:                 # it was stopped before
                return
            self._journal.said("phone", asked[0], said, asks)
            self._asked = None


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"        # there it would let two programs share the port

    def handle_error(self, request: Any, client_address: Any) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            log.debug("a phone hung up")
        else:
            log.exception("a request of the phone app failed")


class _Refused(Exception):
    def __init__(self, status: int, said: str = "") -> None:
        super().__init__(status)
        self.status, self.said = status, said


class _Handler(BaseHTTPRequestHandler):
    app: App
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "Jarvis", ""
    timeout = 60                                         # a phone that went away

    def do_GET(self) -> None:
        self._handle(self._get)

    def do_POST(self) -> None:
        self._handle(self._post)

    def log_message(self, *_: Any) -> None: ...          # the addresses have the key in them

    def _handle(self, answer: Callable[[str, str], None]) -> None:
        try:
            body = self._body() if self.command == "POST" else ""
            if not (is_near(self.client_address[0]) and self._knows_us()):
                raise _Refused(403)
            path, _, query = self.path.partition("?")
            answer(path, body or query)
        except _Refused as refused:
            self._json({"error": refused.said or "Nu se poate."}, refused.status)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def _knows_us(self) -> bool:
        """Asked for by our name or by number: another site that borrows our address has a name of its own."""
        host = self.headers.get("Host", "").partition(":")[0].lower()
        try:
            return host in (NAME, "localhost") or bool(ipaddress.IPv4Address(host))
        except ValueError:
            return False

    def _get(self, path: str, query: str) -> None:
        if path == "/":
            self._show_code()
            return self._file("pair.html", "text/html")
        inside, page = self._where(path)
        if inside and page is None:
            return self._send(b"", "text/plain", 308, {"Location": path + "/"})
        if inside and page == "":
            return self._file("index.html", "text/html")
        if inside and page == "api/state":
            return self._json(self.app.state())
        if inside and page == "api/alarms":
            return self._json(self.app.alarms())
        if inside and page == "api/talk":
            after = parse_qs(query).get("after", ["0"])[0]
            if not re.fullmatch(r"\d{1,9}", after, re.ASCII):
                raise _Refused(400)
            return self._json(self.app.talk(int(after)))
        name = page if inside else path[1:]
        kind = TYPES.get((name or "").rpartition(".")[2])
        if not (kind and re.fullmatch(r"[a-z0-9-]+\.[a-z]+", name or "", re.ASCII)):
            raise _Refused(404)
        self._file(str(name), kind)

    def _post(self, path: str, body: str) -> None:
        try:
            asked = json.loads(body)
        except ValueError:
            raise _Refused(400) from None
        if not isinstance(asked, dict):
            raise _Refused(400)
        if path == "/pair":
            if not (key := self.app.phones.pair(re.sub(r"\s", "", str(asked.get("code"))))):
                raise _Refused(403, "Codul nu e bun. Uită-te pe PC: s-ar putea să fie altul acum." if self._show_code()
                               else f"Prea multe coduri greșite. Încearcă din nou peste {LOCKED_S // 60} minute.")
            log.warning("Un telefon a intrat în aplicație.")
            return self._json({"open": f"/{key}/"})
        inside, page = self._where(path)
        if not inside:
            raise _Refused(404)
        if page == "api/do":
            tool, args = asked.get("tool"), asked.get("args", {})
            if not (isinstance(tool, str) and isinstance(args, dict)):
                raise _Refused(400)
            if (outcome := self.app.do(tool, args, asked.get("confirmed") is True)) is None:
                raise _Refused(404)
            return self._json(outcome)
        if page == "api/say":
            words = asked.get("words")
            if not isinstance(words, str) or not 0 < len(words := words.strip()) <= LONGEST_WORDS:
                raise _Refused(400, "Mesajul e gol sau prea lung.")
            if not self.app.say(words):
                raise _Refused(409, BUSY)
            return self._json({}, 202)
        if page == "api/stop":
            self.app.stop()
            return self._json({})
        raise _Refused(404)

    def _show_code(self) -> bool:
        """On the computer. False when no code works for a while."""
        code = self.app.phones.code()
        if code:
            log.warning("Codul pentru telefon: %s", code)
        return bool(code)

    def _where(self, path: str) -> tuple[bool, Optional[str]]:
        """Whether the address has the key, and what comes after it (None: not even a slash)."""
        key, slash, page = path[1:].partition("/")
        inside = hmac.compare_digest(key.encode("utf-8", "replace"), self.app.phones.key.encode())
        return inside, page if slash else None

    def _body(self) -> str:
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdigit() or int(length) > MOST_BYTES:
            self.close_connection = True                 # what follows cannot be told from a next request
            if length.isdigit():
                self.rfile.read(min(int(length), 100_000))
            raise _Refused(400)
        return self.rfile.read(int(length)).decode("utf-8", "replace")

    # --- answers -------------------------------------------------------------
    def _file(self, name: str, kind: str) -> None:
        try:
            content = (PAGES / name).read_bytes()
        except OSError:
            raise _Refused(404) from None
        self._send(content, kind if kind == "image/png" else f"{kind}; charset=utf-8", 200, {"Cache-Control": "no-cache"})

    def _json(self, content: dict, status: int = 200) -> None:
        self._send(json.dumps(content, ensure_ascii=False).encode(), "application/json", status, {"Cache-Control": "no-store"})

    def _send(self, content: bytes, kind: str, status: int, headers: dict[str, str]) -> None:
        self.send_response(status)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(content)), **RULES, **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)
