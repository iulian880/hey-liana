"""Starts the assistant for the installed Echo, over Wi-Fi.

    python cable/run.py                  # the free trial brain
    python cable/run.py --brain claude   # Claude: every question is a paid API call

The key comes from cable/echo.json and goes through the environment, not on the command line.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from zeroconf import IPVersion, Zeroconf

from cable import ROOT, our_python, speak_utf8

LAST = ROOT / "cable" / "last-address.txt"


def find(name: str, seconds: float = 20) -> str:
    """The address the Echo announces; Windows does not resolve its .local name."""
    kind = "_esphomelib._tcp.local."
    try:
        with Zeroconf() as net:
            said = net.get_service_info(kind, f"{name}.{kind}", int(seconds * 1000))
            return next(iter(said.parsed_addresses(IPVersion.V4Only)), "") if said else ""
    except OSError:                                  # no network yet
        return ""


def answers(host: str, port: int = 6053) -> bool:
    try:
        with socket.create_connection((host, port), 3):
            return True
    except OSError:
        return False


def where(name: str, last: Path = LAST) -> str:
    """Its last address if it still answers there, as the announcement often gets lost on Wi-Fi. The key proves it is our Echo."""
    known = last.read_text(encoding="ascii").strip() if last.exists() else ""
    host = known if known and answers(known) else find(name)
    if host and host != known:
        last.write_text(host, encoding="ascii")
    return host


def wait_for(name: str, look: Callable[[str], str] = where, sleep: Callable[[float], None] = time.sleep) -> str:
    """Started together with Windows, this may come before the Wi-Fi or the Echo: it looks until it finds it."""
    told = False
    while not (host := look(name)):
        if not told:
            print("Nu găsesc boxa pe Wi-Fi. E în priză și PC-ul e pe rețeaua de acasă? Caut mai departe. Oprire: Ctrl+C.", flush=True)
            told = True
        sleep(5)
    return host


def main() -> int:
    speak_utf8()
    echo = json.loads((ROOT / "cable" / "echo.json").read_text(encoding="utf-8"))
    try:
        host = os.environ.get("ECHO_HOST") or wait_for(echo["name"].lower().replace(" ", "-"))
    except KeyboardInterrupt:
        return 0
    print(f"Boxa e pe Wi-Fi, la {host}. Oprire: Ctrl+C.", flush=True)
    brain = [] if "--brain" in sys.argv else ["--brain", "fake"]
    command = [our_python(), "-X", "utf8", "-u", str(ROOT / "bridge" / "main.py"), "--host", host, "--stt", "local", "--tts", "piper", *brain, *sys.argv[1:]]
    try:
        return subprocess.run(command, cwd=ROOT, env={**os.environ, "ECHO_PSK": echo["psk"]}).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
