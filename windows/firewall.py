"""What Windows Firewall does with a visitor from the network. Only reads; nothing is ever changed.

The Echo comes to the PC for its music, so Windows has to let it reach Python. Windows asks the
person the first time a program waits for visitors, and keeps the answer as rules in the registry.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any, Callable, Iterable, Optional

RULES = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules"
PROFILES = {"DomainAuthenticated": "Domain"}              # the rules have a name of their own for it
TCP = "6"


def program() -> str:
    """The program the rules are about: in a .venv, the Python it was made from."""
    if sys.platform != "win32":
        return sys.executable
    import ctypes

    windows: Any = ctypes
    path = windows.create_unicode_buffer(32768)
    windows.windll.kernel32.GetModuleFileNameW(None, path, len(path))
    return path.value


def rules() -> list[str]:
    import winreg                                         # Windows only

    registry: Any = winreg
    found: list[str] = []
    try:
        with registry.OpenKey(registry.HKEY_LOCAL_MACHINE, RULES) as key:
            while True:
                found.append(str(registry.EnumValue(key, len(found))[1]))
    except OSError:                                       # no more, or not for us to read
        return found


def verdict(rules: Iterable[str], program: str, network: str) -> Optional[bool]:
    """May a visitor on this kind of network reach the program over TCP? None: no rule, so Windows asks or refuses."""
    allowed = None
    for rule in rules:
        fields: dict[str, list[str]] = {}
        for field in rule.split("|"):
            name, _, value = field.partition("=")
            fields.setdefault(name, []).append(value)
        about = {name: values[0] for name, values in fields.items()}
        if (about.get("Active") != "TRUE" or about.get("Dir") != "In" or about.get("Protocol", TCP) != TCP
                or about.get("App", "").lower() != program.lower()):
            continue
        if "Profile" in fields and PROFILES.get(network, network) not in fields["Profile"]:
            continue
        if about.get("Action") == "Block":                # wins over any other
            return False
        allowed = True
    return allowed


def network(address: str, run: Callable[..., Any] = subprocess.run) -> str:
    """Public, Private or DomainAuthenticated: what Windows calls the network of this address. Empty if unknown."""
    question = (f"(Get-NetConnectionProfile -InterfaceIndex (Get-NetIPAddress -IPAddress {address}).InterfaceIndex)"
                ".NetworkCategory")
    try:
        answer = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", question], stdin=subprocess.DEVNULL,
                     capture_output=True, text=True, errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return answer.stdout.strip()
