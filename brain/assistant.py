"""Puts the assistant together: which tools Claude gets on this computer.

Settings (environment variables, all optional):

    HOME_CITY           city for weather questions that name none
    HA_URL, HA_TOKEN    Home Assistant address and long-lived access token
    PC_TASK_DIR         folder where new Claude Code tasks start (default: the home folder)
    APP_PORT            port of the phone app (default: 8765; empty: no app)

``pc_apps.json`` in the project folder adds programs the assistant may open.
Sign-in for the voice brain: ``ant auth login``, or ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import atexit
import importlib.util
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, MutableMapping, Optional, Sequence

from app import NAME, PORT, App, Phones, announce, is_here, phone_tool
from brain import Brain
from claude_pc import Claude, ClaudeCode, claude_tools
from clock import Clock, Echo, clock_tools
from home import home_tools
from journal import Journal
from music import Music, Speaker, find_browser, music_tools
from pc import PC, WindowsPC, load_apps, pc_tools
from tools import Tool, Toolbox
from weather import weather_tool

log = logging.getLogger("echo.assistant")

APPS_FILE = Path(__file__).resolve().parent.parent / "pc_apps.json"
TYPED = "scris în aplicația de pe telefon; răspunsul se citește pe ecran"
SECRETS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HA_TOKEN", "ECHO_PSK")


def build_music(speaker: Speaker) -> Optional[Music]:
    """Nothing is opened before the first song."""
    if not (find_browser() and importlib.util.find_spec("ytmusicapi")):
        log.warning("no music: it needs Chrome or Edge, and the ytmusicapi package")
        return None
    return Music(speaker)


def build_toolbox(env: Mapping[str, str], *, pc: Optional[PC] = None, claude: Optional[Claude] = None,
                  music: Optional[Music] = None, clock: Optional[Clock] = None, more: Sequence[Tool] = ()) -> Toolbox:
    tools = [weather_tool(env.get("HOME_CITY")), *more]
    if clock:
        tools += clock_tools(clock)
    if pc:
        tools += pc_tools(pc, load_apps(APPS_FILE), timers=clock.timers if clock else tuple)
    if music:
        tools += music_tools(music)
    if claude:
        tools += claude_tools(claude, env.get("PC_TASK_DIR") or str(Path.home()))
    url, token = env.get("HA_URL", ""), env.get("HA_TOKEN", "")
    if url or token:
        if not (token and url.startswith(("http://", "https://"))):
            raise SystemExit("Home Assistant needs both HA_URL (http://...:8123) and HA_TOKEN")
        tools += home_tools(url, token)
    return Toolbox(tools)


def _anthropic_client() -> Any:
    import anthropic  # lazy: tests do not need the package

    # The brain sets the time limits and retries by itself: the client would wait as long as
    # the server asks, and the Echo gives up after 90 s.
    return anthropic.Anthropic(max_retries=0)


def sign_in(env: MutableMapping[str, str], make_client: Callable[[], Any] = _anthropic_client) -> Any:
    client = make_client()
    # Programs started from here inherit the environment. Claude Code must not see the API
    # key (it would bill it instead of the user's plan), and no task needs the other secrets.
    # An ``ant auth login`` is a file, so ClaudeCode hides that one itself.
    for name in SECRETS:
        env.pop(name, None)
    return client


@dataclass(frozen=True)
class Assistant:
    """What the bridge talks to, and what has to be closed at the end."""

    reply: Callable[[str], str]
    brain: Brain
    toolbox: Toolbox
    journal: Journal
    clock: Clock
    music: Optional[Music]
    app: Optional[App]
    quiet: Callable[[], None]

    def cancel(self) -> None:
        self.brain.cancel()
        if self.music:
            self.music.cancel()

    def on_turn(self, active: bool) -> None:
        if self.music:
            self.music.turn(active)

    def close(self) -> None:
        self.quiet()
        if self.app:
            self.app.close()
        self.clock.close()
        if self.music:
            self.music.close()


def build(env: MutableMapping[str, str], speaker: Speaker, echo: Echo, echo_host: str, *,
          make_client: Callable[[], Any] = _anthropic_client) -> Assistant:
    """Everything. ``echo_host`` tells which of this PC's networks is the one of the house."""
    port = env.get("APP_PORT", str(PORT))
    phones = Phones() if port else None
    music, clock, journal = build_music(speaker), Clock(echo, volume=lambda: speaker.volume), Journal()
    toolbox = build_toolbox(
        env,
        pc=WindowsPC() if sys.platform == "win32" else None,
        claude=ClaudeCode() if importlib.util.find_spec("claude_agent_sdk") else None,
        music=music,
        clock=clock,
        more=[phone_tool(phones, f"http://{NAME}:{port}")] if phones else [],
    )
    client = sign_in(env, make_client)
    log.info("tools: %s", ", ".join(spec["name"] for spec in toolbox.specs))
    brain = Brain(client, toolbox=toolbox, on_cost=journal.spent)
    app, quiet = None, lambda: None
    if phones:
        app = App(phones, toolbox=toolbox, brain=Brain(client, toolbox=toolbox, on_cost=journal.spent, note=TYPED),
                  journal=journal, clock=clock, music=music, volume=lambda: speaker.volume,
                  connected=lambda: echo.connected, port=int(port))
        if app.start("127.0.0.1" if is_here(echo_host) else ""):
            quiet = announce(echo_host, app.port)
    assistant = Assistant(journal.keeping("voice", brain.reply), brain, toolbox, journal, clock, music, app, quiet)
    atexit.register(assistant.close)
    return assistant
