"""EchoLocal installed on the Echo: it starts by itself every time the Echo gets power.

    python cable/install.py on      # installs it, restarts the Echo and checks everything again
    python cable/install.py off     # takes all of it out, restarts the Echo and checks that it is as before

The system of the Echo gets one small new file, /init.base.rc; nothing in it is replaced. The rest is on its
storage, in /data/misc/echolocal. No Wi-Fi is needed. If the power goes in the middle, the Echo starts either
as it was or completely installed; the same command then finishes the work.

The key of the connection stays the same from one installation to the next. This PC keeps it in cable/echo.json.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from cable import (ECHOD, MODELS_DIR, NAME, PORT, ROOT, SCRIPTS, STATE, THERE, Adb, Trouble, awake, connected, different, fetch,
                   files, look, our_python, problem, put, restart, speak_utf8)

HERE = Path(__file__).resolve().parent
KEPT = HERE / "echo.json"
PROGRAM = f"{STATE}/program"


def parts(echod: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """The program and the wake words, each with its name on the Echo."""
    known = files(echod)
    program = {name: known[name] for name in (*SCRIPTS, "echod")}
    program.update({name: HERE / "permanent" / name for name in ("boot.sh", "init.base.rc")})
    return program, {name.partition("/")[2]: path for name, path in known.items() if name.startswith("models/")}


def our_key(kept: Path) -> str:
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        key = json.loads(kept.read_text(encoding="utf-8"))["psk"]
        if len(base64.b64decode(key, validate=True)) == 32:
            return key
    key = base64.b64encode(secrets.token_bytes(32)).decode()
    kept.write_text(json.dumps({"name": NAME, "psk": key}, indent=1) + "\n", encoding="utf-8")
    return key


def switch(adb: Adb, what: str) -> None:
    """The only moment in which the system of the Echo can be written."""
    put(adb, {"switch.sh": HERE / "permanent" / "switch.sh"}, say=lambda line: None)
    adb("shell", "sync")                                               # now, so that the system stays open as little as possible
    adb("remount")
    said = adb("shell", f"sh {THERE}/switch.sh {what} 2>&1; true").splitlines() or [""]
    for line in said:
        print(f"  boxa: {line}")
    if "system: ext4 ro," not in said[-1]:
        raise Trouble("sistemul boxei a rămas deschis la scriere. NU scoate cablul și nu reporni boxa; rulează din nou aceeași comandă")
    if not said[-1].startswith("DONE"):
        raise Trouble("sistemul boxei a rămas cum era; motivul e mai sus")


def answers(adb: Adb, key: str, run: Callable[..., Any] = subprocess.run) -> str:
    """What EchoLocal says about itself, through the cable and with our key."""
    port = adb("forward", "tcp:0", f"tcp:{PORT}")
    try:
        done = run([our_python(), "-X", "utf8", str(HERE / "hello.py"), "127.0.0.1", port], cwd=ROOT, env={**os.environ, "ECHO_PSK": key},
                   capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise Trouble("EchoLocal rulează, dar nu răspunde") from None
    finally:
        with contextlib.suppress(Trouble):
            adb("forward", "--remove", f"tcp:{port}")
    if done.returncode:
        raise Trouble(f"EchoLocal rulează, dar nu răspunde: {done.stderr.decode('utf-8', 'replace').strip().splitlines()[-1:]}")
    return done.stdout.decode("utf-8", "replace").strip()


def on(adb: Adb, kept: Path = KEPT, wait: Callable[[float], Any] = time.sleep, run: Callable[..., Any] = subprocess.run) -> None:
    echo = look(adb)
    if why := problem(echo, trial=False):
        raise Trouble(why)
    if echo.trial == "1":
        raise Trouble("proba din memorie e încă pornită. Întâi: python cable/cable.py off")
    program, models = parts(fetch(ECHOD, MODELS_DIR))
    key = our_key(kept)
    print("1. Trimit programul în memoria de stocare a boxei.")
    put(adb, program, f"{PROGRAM}.new")
    put(adb, models, f"{STATE}/models")
    adb.write(f"{STATE}/name", f"{NAME}\n".encode())
    adb.write(f"{STATE}/psk", f"{key}\n".encode())
    print("2. Adaug în sistemul boxei fișierul care îl pornește.")
    switch(adb, "on")
    print("3. Repornesc boxa, ca să văd că pornește singur.")
    back = awake(adb, restart(adb, wait), wait)
    if back.running != "1":
        raise Trouble(f"EchoLocal nu a pornit singur ({back.state or 'nu spune de ce'}). Boxa revine cu: python cable/install.py off")
    if wrong := different(adb, program, PROGRAM) + different(adb, models, f"{STATE}/models"):
        raise Trouble(f"după repornire nu mai sunt la fel: {', '.join(wrong)}")
    print(f"4. Răspunde: {answers(adb, key, run)}.")
    adb("shell", f"rm -rf {PROGRAM}.old")
    print("GATA: EchoLocal e instalat pe boxă și pornește singur de fiecare dată când o bagi în priză.")


def off(adb: Adb, wait: Callable[[float], Any] = time.sleep) -> None:
    echo = look(adb)
    if why := problem(echo, trial=False):
        raise Trouble(why)
    if echo.trial == "1":
        raise Trouble("pe boxă e numai proba din memorie. Se scoate cu: python cable/cable.py off")
    if echo.permanent == "1":
        print("1. Scot din sistemul boxei fișierul care pornește EchoLocal.")
        switch(adb, "off")
    print("2. Repornesc boxa.")
    back = restart(adb, wait)
    if back.permanent != "0" or back.running != "0" or back.selinux != "Enforcing":
        raise Trouble(f"boxa nu e ca înainte: {back}")
    adb("shell", f"rm -rf {STATE}")
    print("GATA: boxa e ca înainte de instalare.")


def main() -> int:
    p = argparse.ArgumentParser(description="EchoLocal installed on the Echo, or taken out")
    p.add_argument("what", choices=["on", "off"])
    p.add_argument("--adb", nargs="+", help="another adb program")
    args = p.parse_args()
    speak_utf8()
    try:
        with connected(args.adb) as adb:
            (on if args.what == "on" else off)(adb)
        return 0
    except Trouble as trouble:
        print(f"EROARE: {trouble}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
