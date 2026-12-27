"""Instant PC controls: media keys, volume, apps, searches, lock, sleep, shutdown.

These answer in a moment. Anything else on the PC goes through ``claude_pc.py``.
``WindowsPC`` is the only part that touches Windows; tests replace it.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Sequence
from urllib.parse import quote_plus

from tools import Tool, ToolError

log = logging.getLogger("echo.pc")

# Windows virtual-key codes (win32 docs, "Virtual-Key Codes").
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
VOLUME_MUTE, VOLUME_DOWN, VOLUME_UP = 0xAD, 0xAE, 0xAF
PERCENT_PER_PRESS = 2                    # Windows moves the volume 2% per key press
POWER_OFF_DELAY_S = 60                   # time to say "anulează"
SLEEP_DELAY_S = 12                       # lets the spoken answer finish

DEFAULT_APPS = {
    "Spotify": "spotify:",
    "YouTube": "https://www.youtube.com/",
    "Netflix": "https://www.netflix.com/",
    "Gmail": "https://mail.google.com/",
    "Discord": "discord://",
    "Steam": "steam://open/main",
    "Chrome": "chrome",
    "Calculator": "calc",
    "Explorer": "explorer",
    "Settings": "ms-settings:",
}
SEARCH = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
}


def load_apps(path: Path) -> dict[str, str]:
    """The built-in apps plus the user's own ``{"name": "program, file or link"}``."""
    if not path.exists():
        return dict(DEFAULT_APPS)
    extra = json.loads(path.read_text(encoding="utf-8-sig"))      # Notepad may add a BOM
    if not isinstance(extra, dict) or not all(isinstance(v, str) for v in extra.values()):
        raise ValueError(f'{path}: expected {{"name": "program, file or link"}}')
    return {**DEFAULT_APPS, **extra}


class PC(Protocol):
    def press(self, key: int, times: int = 1) -> None: ...
    def open(self, target: str) -> None: ...
    def lock(self) -> None: ...
    def sleep(self) -> None: ...
    def shutdown(self, *flags: str) -> None: ...


class WindowsPC:
    """The real thing. Every call fails loudly so Claude never reports a false success."""

    def __init__(self) -> None:
        import ctypes

        self._windll = getattr(ctypes, "windll")         # exists on Windows only

    def press(self, key: int, times: int = 1) -> None:
        for _ in range(times):
            self._windll.user32.keybd_event(key, 0, 0, 0)
            self._windll.user32.keybd_event(key, 0, 2, 0)          # KEYEVENTF_KEYUP

    def open(self, target: str) -> None:
        try:
            getattr(os, "startfile")(target)
        except OSError as exc:
            raise ToolError(f"Windows could not open it ({exc.strerror})") from exc

    def lock(self) -> None:
        if not self._windll.user32.LockWorkStation():
            raise ToolError("Windows refused to lock the screen")

    def sleep(self) -> None:
        if not self._windll.powrprof.SetSuspendState(0, 0, 0):
            raise ToolError("Windows refused to sleep")

    def shutdown(self, *flags: str) -> None:
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "shutdown.exe")
        done = subprocess.run([str(exe), *flags], capture_output=True, timeout=15,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode:
            raise ToolError(f"shutdown.exe failed with code {done.returncode}")


class _Power:
    """Sleep, shutdown and restart, all delayed so that they can be called off."""

    QUESTIONS = {
        "sleep": "Pun calculatorul în sleep. Confirmi?",
        "shutdown": "Închid calculatorul într-un minut, iar ce e nesalvat se pierde. Confirmi?",
        "restart": "Repornesc calculatorul într-un minut, iar ce e nesalvat se pierde. Confirmi?",
    }

    def __init__(self, pc: PC, timer: Callable[..., Any], timers: Callable[[], Sequence[Any]]) -> None:
        self._pc, self._make_timer, self._timers = pc, timer, timers
        self._sleep_timer: Any = None
        self._power_off = False

    def confirm(self, action: str) -> Optional[str]:
        question = self.QUESTIONS.get(action)
        if question and self._timers():                  # they run here, not on the Echo
            return question.replace("Confirmi?", "Cronometrele pornite nu mai sună. Confirmi?")
        return question

    def run(self, action: str) -> str:
        if action == "lock":
            self._pc.lock()
            return "Locked."
        if action == "cancel":
            return self._cancel()
        note = "The assistant stops working until the PC is on again."
        if action == "sleep":
            if self._sleep_timer:
                self._sleep_timer.cancel()
            self._sleep_timer = self._make_timer(SLEEP_DELAY_S, self._sleep_now)
            self._sleep_timer.start()
            return f"The PC sleeps in {SLEEP_DELAY_S} seconds. {note}"
        # With a delay Windows closes programs by force. Without force, one unsaved document would leave
        # the PC half shut down, and only someone at the keyboard could go on or cancel.
        self._pc.shutdown("/s" if action == "shutdown" else "/r", "/t", str(POWER_OFF_DELAY_S))
        self._power_off = True
        return f"{action.capitalize()} in {POWER_OFF_DELAY_S} seconds; it can still be cancelled. {note}"

    def _cancel(self) -> str:
        if not self._sleep_timer and not self._power_off:
            raise ToolError("nothing was planned by the assistant")
        if self._sleep_timer:
            self._sleep_timer.cancel()
            self._sleep_timer = None
        if self._power_off:
            self._pc.shutdown("/a")
            self._power_off = False
        return "Cancelled."

    def _sleep_now(self) -> None:
        self._sleep_timer = None
        try:
            self._pc.sleep()
        except Exception:
            log.exception("sleep failed")


def pc_tools(pc: PC, apps: dict[str, str], *, timer: Callable[..., Any] = threading.Timer,
             timers: Callable[[], Sequence[Any]] = tuple) -> list[Tool]:
    """``timers`` are the countdowns that end when this PC goes off."""
    power = _Power(pc, timer, timers)

    def media(action: str) -> str:
        pc.press(MEDIA_KEYS[action])
        return f"Sent the {action} media key."

    def volume(action: str, level: Optional[int] = None) -> str:
        if action == "mute":
            pc.press(VOLUME_MUTE)
            return "Toggled mute."
        if action == "set":
            if level is None:
                raise ToolError("level is needed for set")
            pc.press(VOLUME_DOWN, 100 // PERCENT_PER_PRESS)        # down to zero, then up
            if presses := round(level / PERCENT_PER_PRESS):
                pc.press(VOLUME_UP, presses)
            return f"Volume set to about {level}%."
        pc.press(VOLUME_UP if action == "up" else VOLUME_DOWN, 5)
        return f"Volume {action} by 10%."

    def open_app(name: str) -> str:
        pc.open(apps[name])
        return f"Asked Windows to open {name}."

    def search(site: str, query: str) -> str:
        pc.open(SEARCH[site] + quote_plus(query))
        return f"Opened a {site} search on the PC screen."

    def choice(*values: str, **more: Any) -> dict:
        return {"type": "string", "enum": list(values), **more}

    return [
        Tool("pc_media", "Control what plays on the PC itself, not the music on the Echo. play_pause toggles.",
             {"action": choice(*MEDIA_KEYS)}, ("action",), media),
        Tool("pc_volume", "Change the PC's own volume, not the Echo's. mute toggles; set needs level.",
             {"action": choice("up", "down", "mute", "set"),
              "level": {"type": "integer", "minimum": 0, "maximum": 100, "description": "Percent, for set."}},
             ("action",), volume),
        Tool("pc_open", "Open an app or site on the PC.", {"name": choice(*apps)}, ("name",), open_app),
        Tool("pc_search", "Show search results on the PC screen, e.g. to find a song or a video.",
             {"site": choice(*SEARCH), "query": {"type": "string", "maxLength": 200}}, ("site", "query"), search),
        Tool("pc_power", "Lock, sleep, shut down or restart the PC, or cancel a planned one.",
             {"action": choice("lock", "sleep", "shutdown", "restart", "cancel")}, ("action",),
             power.run, power.confirm),
    ]
