"""The Echo on a USB cable: starts EchoLocal in its memory and talks to it, with nothing installed.

    python cable/cable.py check     # only looks: is it our Echo, does it accept this PC?
    python cable/cable.py talk      # starts EchoLocal in the memory of the Echo, then the bridge
    python cable/cable.py off       # restarts the Echo: nothing of the above is left

No Wi-Fi is needed: the conversation goes through the cable. ``talk`` writes only to memory, plus one
empty folder that ``off`` removes. What stays is the right time in the clock of the Echo and what it
writes in its own logs at any start. The key of the connection is new at every start and is kept nowhere.
What EchoLocal told about itself is kept on this PC, in cable/echod.log.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator, NamedTuple, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bridge"))

from get_model import MODELS_DIR, Model, fetch  # noqa: E402

FILES = Path(__file__).resolve().parent / "echo"
LOG = Path(__file__).resolve().parent / "echod.log"
ECHOD = Model("echod-arm-0.0.19", "https://github.com/ygelfand/echolocal/releases/download/0.0.19/echod-arm",
              "34b1b46dd6f107faee8f547ca7a144dcb440f6e19f0d98ad415149c2738fa689", 14_472_548)
THERE = "/mnt/echolocal"                     # memory
STATE = "/data/misc/echolocal"               # start.sh mounts memory over it
PORT = 6053
SETTLED_S = 120                              # by then all of Amazon's services have started, and start.sh can stop them
NAME = "Echo Dot"
DEVICE, BUILD = "biscuit_puffin", "0013759592580"
SCRIPTS = {                                  # what echod 0.0.19 expects to find; with another text it would rewrite the system
    "start_animation.sh": "e1238657f956face2fbf7cd11ef98b5239c5c3b1e6d192d7ed9430e9b7ed20e8",
    "stop_animation.sh": "74cb7cb6282212af5a2091f0b122f35fb332440acee13b518369d8539bdcedc0"}

LOOK = r"""
echo "root=$(id -u)"
echo "device=$(getprop ro.product.device)"
echo "build=$(getprop ro.build.version.incremental)"
echo "boot=$(cat /proc/sys/kernel/random/boot_id)"
echo "why=$(cat /proc/life_cycle_reason 2>/dev/null | tr '\n' ' ')"
read -r up idle < /proc/uptime
echo "up_s=${up%%.*}"
echo "selinux=$(getenforce)"
echo "state=$(getprop echolocal.state)"
[ -e /system/app/echod ] && echo "official=1" || echo "official=0"
[ -e /init.base.rc ] && echo "permanent=1" || echo "permanent=0"
while read -r device point type options rest; do
    [ "$point" = / ] && system="$type $options"
    [ "$point" = /mnt ] && mnt="$type"
    [ "$point" = /data/misc/echolocal ] && trial=1
done < /proc/mounts
echo "system=$system"
echo "mnt=$mnt"
echo "trial=${trial:-0}"
while read -r name amount unit; do
    [ "$name" = MemAvailable: ] && echo "free_kb=$amount"
done < /proc/meminfo
cat /proc/net/tcp /proc/net/tcp6 2>/dev/null | grep -q ":17A5 [0-9A-F]*:0000 0A " && echo "running=1" || echo "running=0"
"""


class Trouble(Exception):
    """Something the person can act on, in their language."""


class Adb:
    """The few commands we need, for one device."""

    def __init__(self, program: Sequence[str], serial: str = "", run: Callable[..., Any] = subprocess.run) -> None:
        self._program, self._serial, self._run = list(program), serial, run

    def __call__(self, *args: str, data: bytes = b"", timeout_s: float = 60) -> str:
        to = ["-s", self._serial] if self._serial else []
        try:
            done = self._run([*self._program, *to, *args], input=data, capture_output=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            raise Trouble(f"boxa nu a răspuns în {timeout_s:.0f} s (adb {args[0]})") from None
        except OSError as exc:
            raise Trouble(f"adb nu pornește: {exc}") from None
        out, err = (stream.decode("utf-8", "replace").replace("\r\n", "\n").strip() for stream in (done.stdout, done.stderr))
        if done.returncode:
            raise Trouble(f"adb {args[0]}: {err or out or f'cod {done.returncode}'}")
        return out

    def only(self, wait: Callable[[float], Any] = time.sleep) -> Adb:
        """The one Echo on the cable, if it lets this PC in. adb needs a few seconds to find it."""
        for _ in range(10):
            listed = [line.split()[:2] for line in self("devices").splitlines()[1:] if len(line.split()) >= 2]
            if any(state in ("device", "unauthorized") for _, state in listed):
                break
            wait(1)
        if not listed:
            raise Trouble("nu văd boxa. E legată la PC cu un cablu care duce și date?")
        ready = [serial for serial, state in listed if state == "device"]
        if len(ready) == 1:
            return Adb(self._program, ready[0], self._run)
        if ready:
            raise Trouble("sunt legate mai multe aparate Android. Lasă numai boxa")
        if listed[0][1] == "unauthorized":
            raise Trouble("boxa nu primește încă acest PC: lipsește cheia lui de pe ea")
        raise Trouble(f"boxa e legată, dar nu răspunde încă ({listed[0][1]})")

    def write(self, path: str, data: bytes) -> None:
        self("shell", f"umask 077; cat > {path}", data=data)


def find_adb() -> list[str]:
    if found := shutil.which("adb"):
        return [found]
    raise Trouble("lipsește adb. Se instalează cu: winget install Google.PlatformTools")


class Echo(NamedTuple):
    root: str = ""
    device: str = ""
    build: str = ""
    boot: str = ""                           # another one after every restart
    why: str = ""                            # why it started last
    up_s: str = "0"
    selinux: str = ""
    state: str = ""                          # what echod says about itself
    official: str = ""                       # installed by EchoLocal's own installer
    permanent: str = ""                      # installed by install.py
    trial: str = ""                          # started in memory by this file
    system: str = ""
    mnt: str = ""
    free_kb: str = "0"
    running: str = ""


def look(adb: Adb) -> Echo:
    """Reads only."""
    said = dict(line.split("=", 1) for line in adb("shell", LOOK).splitlines() if "=" in line)
    return Echo(**{name: said[name] for name in Echo._fields if name in said})


def problem(echo: Echo, trial: bool = True) -> Optional[str]:
    """Why nothing should be done to it, or None. The trial asks for a little more than the installation."""
    if echo.device != DEVICE:
        return f"nu e boxa noastră, ci „{echo.device}”"
    if echo.build != BUILD:
        return f"boxa are alt sistem ({echo.build}) decât cel verificat ({BUILD})"
    if echo.root != "0":
        return "boxa nu mai dă drepturi depline prin cablu"
    if int(echo.up_s) < SETTLED_S:
        return f"boxa abia a pornit. Mai așteaptă {SETTLED_S - int(echo.up_s)} s și încearcă din nou"
    if echo.official != "0":
        return "pe boxă e deja instalarea făcută de programul EchoLocal, care nu se potrivește cu a noastră"
    if trial and not echo.system.startswith("ext4 ro,"):
        return f"sistemul boxei poate fi scris acum ({echo.system.split(',')[0]}). Repornește boxa"
    if trial and echo.mnt != "tmpfs":
        return "folderul de lucru al boxei nu e în memorie"
    return None


def files(echod: Path) -> dict[str, Path]:
    """What goes to the Echo: its name there, and where it is here."""
    found = {path.relative_to(FILES).as_posix(): path for path in sorted(FILES.rglob("*")) if path.is_file()}
    if wrong := [name for name, digest in SCRIPTS.items() if hashlib.sha256(found[name].read_bytes()).hexdigest() != digest]:
        raise Trouble(f"pe PC s-a schimbat {', '.join(wrong)}. Nu trimit nimic pe boxă")
    return {**found, "echod": echod}


def sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def different(adb: Adb, wanted: dict[str, Path], folder: str) -> list[str]:
    """Which files of the Echo are missing or not the same as here."""
    said = adb("shell", f"cd {folder} && sha1sum {' '.join(sorted(wanted))} 2>/dev/null; true")
    there = {name: digest for digest, name in (line.split(None, 1) for line in said.splitlines() if len(line.split()) == 2)}
    return [name for name, path in wanted.items() if there.get(name) != sha1(path)]


def put(adb: Adb, wanted: dict[str, Path], folder: str = THERE, say: Callable[[str], Any] = print) -> None:
    """Sends what is missing or different, then compares everything again."""
    folders = " ".join(sorted({str(PurePosixPath(folder, name).parent) for name in wanted}))
    adb("shell", f"umask 077; mkdir -p {folders}")
    for name in different(adb, wanted, folder):
        say(f"  trimit {name} ({wanted[name].stat().st_size / 1e6:.1f} MB)")
        adb("push", str(wanted[name]), f"{folder}/{name}", timeout_s=120)
    if wrong := different(adb, wanted, folder):
        raise Trouble(f"pe boxă au ajuns greșit: {', '.join(wrong)}")


PARTS = {"capture": "microfoanele", "speaker": "difuzorul", "buttons": "butoanele"}


def start(adb: Adb, echod: Path, key: str, say: Callable[[str], Any] = print) -> None:
    put(adb, files(echod), say=say)
    adb.write(f"{THERE}/name", f"{NAME}\n".encode())
    adb.write(f"{THERE}/psk", f"{key}\n".encode())
    said = adb("shell", f"sh {THERE}/start.sh 2>&1; true", timeout_s=120)
    for line in said.splitlines():
        say(f"  boxa: {line}")
    if not (said.splitlines() or [""])[-1].startswith("READY"):
        raise Trouble("EchoLocal nu a pornit pe boxă; motivul e mai sus. Boxa revine la normal cu: python cable/cable.py off")
    if silent := [name for part, name in PARTS.items() if f"NOTE not working: {part}" in said]:
        say(f"ATENȚIE: EchoLocal a pornit, dar nu a putut deschide {' și '.join(silent)}.")


def key_there(adb: Adb) -> str:
    return adb("shell", f"cat {STATE}/psk")


def our_python() -> str:
    """The Python that has the packages of the bridge; ``python`` alone may be another one."""
    ours = (ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python")
    return next((str(path) for path in ours if path.exists()), sys.executable)


def keep_log(adb: Adb) -> None:
    """The log of the trial is in the memory of the Echo: a restart erases it."""
    with contextlib.suppress(Trouble):
        if text := adb("shell", f"[ ! -f {THERE}/echod.log ] || cat {THERE}/echod.log"):
            LOG.write_text(text + "\n", encoding="utf-8")


def ending(adb: Adb, boot: str, code: int, wait: Callable[[float], Any] = time.sleep) -> str:
    """Why the conversation is over: the bridge itself only sees a lost connection. ``code`` is what the bridge ended with."""
    now = None
    for again in range(40):
        with contextlib.suppress(Trouble):
            now = look(adb)
            break
        if not again:
            print("Nu mai văd boxa. Aștept cel mult 2 minute, ca să aflu de ce.")
        wait(3)
    if now is None:
        return ("Boxa nu a revenit: cablul e scos sau ea e oprită. Nu s-a stricat nimic."
                "\nScoate cablul 10 secunde, pune-l la loc, așteaptă 3 minute și rulează din nou check.")
    if now.boot != boot:
        return (f"BOXA A REPORNIT SINGURĂ ({now.why.strip() or 'motiv necunoscut'}). Nu s-a stricat nimic."
                "\nLeag-o direct în alt port USB 3 sau USB-C al PC-ului, fără hub, dă volumul mai încet și încearcă din nou."
                "\nDacă se repetă, oprește-te: portul nu îi dă destul curent.")
    keep_log(adb)
    if now.running != "1":
        return "EchoLocal s-a oprit pe boxă; boxa e întreagă. Din nou: talk."
    if code:
        return f"Programul de pe PC s-a oprit cu o eroare (cod {code}); e scrisă mai sus. Boxa e în regulă."
    return "Legătura cu boxa s-a încheiat. Din nou: talk."


def awake(adb: Adb, echo: Echo, wait: Callable[[float], Any] = time.sleep) -> Echo:
    """An installed EchoLocal needs a minute or two after every start of the Echo. This waits until it listens or gives up."""
    for _ in range(60):
        if echo.running == "1" or echo.state.startswith("resting"):
            break
        wait(3)
        with contextlib.suppress(Trouble):                              # the Echo may cut the cable for a moment while it starts
            echo = look(adb)
    return echo


def talk(adb: Adb, brain: str, extra: Sequence[str], run: Callable[..., Any] = subprocess.run,
         wait: Callable[[float], Any] = time.sleep) -> int:
    echo = look(adb)
    if why := problem(echo):
        raise Trouble(why)
    if echo.permanent == "1" and echo.running != "1":
        print("EchoLocal e instalat pe boxă și încă pornește. Aștept cel mult 3 minute.")
        echo = awake(adb, echo, wait)
        if echo.running != "1":
            raise Trouble(f"EchoLocal e instalat, dar nu rulează ({echo.state or 'nu spune de ce'}). Scoate cablul 10 secunde și pune-l la loc")
    if echo.running == "1":
        print("EchoLocal e deja pornit pe boxă.")
    else:
        print("Leagă boxa direct într-un port USB 3 sau USB-C al PC-ului, fără hub: de acolo ia și curentul.")
        print("Pornesc EchoLocal în memoria boxei. Nu instalez nimic.")
        start(adb, fetch(ECHOD, MODELS_DIR), base64.b64encode(secrets.token_bytes(32)).decode())
    key = key_there(adb)                    # start.sh may have joined an earlier start: only the Echo knows its key
    port = adb("forward", "tcp:0", f"tcp:{PORT}")
    print("Gata. Când scrie „waiting for turns”, spune „Hey Liana”, așteaptă sunetul sau lumina, apoi întreabă."
          "\nPrima dată vorbește cu boxa dată încet (butonul minus). Oprire: Ctrl+C.")
    command = [our_python(), "-X", "utf8", "-u", str(ROOT / "bridge" / "main.py"), "--host", "127.0.0.1", "--port", port,
               "--stt", "local", "--tts", "piper", "--brain", brain, "--once", *extra]
    try:
        code = run(command, cwd=ROOT, env={**os.environ, "ECHO_PSK": key}).returncode     # not on the command line: others read it
    finally:
        with contextlib.suppress(Trouble):                              # with the cable out, adb has already dropped it
            adb("forward", "--remove", f"tcp:{port}")
    print(ending(adb, echo.boot, code, wait))
    return code


def restart(adb: Adb, wait: Callable[[float], Any] = time.sleep) -> Echo:
    """Restarts the Echo and returns what it is after that."""
    before = look(adb)
    if before.device != DEVICE:
        raise Trouble(f"nu e boxa noastră, ci „{before.device}”. Nu am repornit nimic")
    adb("reboot")
    print("Boxa repornește. Durează 2-3 minute.")
    for _ in range(120):
        wait(3)
        with contextlib.suppress(Trouble):
            back = look(adb)
            if back.boot not in ("", before.boot):
                return back
    raise Trouble("boxa nu a revenit în 6 minute. Scoate cablul 10 secunde și pune-l la loc, apoi mai încearcă o dată")


def off(adb: Adb, wait: Callable[[float], Any] = time.sleep) -> None:
    """A restart empties the memory; then the empty folder goes too."""
    if look(adb).permanent == "1":
        raise Trouble("EchoLocal e instalat permanent. Se scoate cu: python cable/install.py off")
    keep_log(adb)
    back = restart(adb, wait)
    if back.running != "0" or back.selinux != "Enforcing":
        raise Trouble(f"boxa nu e ca înainte: {back}")
    adb("shell", f"[ ! -d {STATE} ] || rmdir {STATE}")
    print("Boxa e ca înainte de probă.")


@contextlib.contextmanager
def connected(program: Optional[Sequence[str]] = None, stop: bool = True) -> Iterator[Adb]:
    """The Echo on the cable. Afterwards adb's server stops: while it runs, any program of this PC can use the Echo through it.
    Not after a mere look: that would cut a conversation in another window, which goes through the same server."""
    adb = Adb(program or find_adb())
    try:
        yield adb.only()
    finally:
        if stop:
            with contextlib.suppress(Trouble):
                adb("kill-server")


def speak_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):                            # a file or a pipe on Windows refuses "ș" otherwise
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def main() -> int:
    p = argparse.ArgumentParser(description="The Echo on a USB cable, with nothing installed on it")
    p.add_argument("what", choices=["check", "talk", "off"])
    p.add_argument("--brain", choices=["fake", "claude"], default="fake", help="'claude' makes a paid Anthropic API call per turn")
    p.add_argument("--adb", nargs="+", help="another adb program")
    args, extra = p.parse_known_args()                                 # the rest goes to bridge/main.py
    speak_utf8()
    try:
        with connected(args.adb, stop=args.what != "check") as adb:
            if args.what == "talk":
                return talk(adb, args.brain, extra)
            if args.what == "off":
                off(adb)
                return 0
            echo = look(adb)
            for name, value in echo._asdict().items():
                print(f"  {name}: {value}")
            why = problem(echo)
            print(f"NU: {why}" if why else "DA: e boxa noastră și e gata.")
            return 1 if why else 0
    except Trouble as trouble:
        print(f"EROARE: {trouble}")
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\nOprit. EchoLocal rămâne pornit pe boxă.")
