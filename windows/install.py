"""Installs the assistant on a Windows PC and checks every part of it.

INSTALEAZA.cmd starts it with any Python 3.11-3.14; it needs no package. Every step is a
process of its own, so a crash inside a native library ends up in RAPORT.txt instead of
ending the installation. Starting it again keeps what is already there.

It never starts the paid brain and never talks to the Echo.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
REPORT = ROOT / "RAPORT.txt"
WINDOWS = sys.platform == "win32"
sys.path.insert(0, str(ROOT / "bridge"))

from get_model import model_path  # noqa: E402

FREE_BYTES = 4 * 10**9                       # 0.9 GB of models, the packages, and room to unpack them
MAX_FOLDER = 90                              # Windows stops at 260 characters, and packages nest deeply
TODO = "DE FĂCUT: "
RUNTIME = (14, 44)                           # what the speech library was built with
RUNTIME_ID, RUNTIME_URL = "Microsoft.VCRedist.2015+.x64", "https://aka.ms/vs/17/release/vc_redist.x64.exe"

OK, FAILED, SKIPPED = "OK", "EROARE", "SĂRIT"
HIDDEN = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HA_TOKEN", "ECHO_PSK",       # no check needs a secret
          "PYTHONPATH", "PYTHONHOME", "TRANSCRIBE_BACKEND")
TELLING = re.compile(r"(device|word errors|auzit|primul sunet|conectat|sesiuni găsite|vremea|browser|muzica|cont YouTube|ora boxei|rețeaua|paravan|"
                     r"DE FĂCUT): |Ran \d+ tests")


@dataclass(frozen=True)
class Step:
    name: str
    title: str
    command: list[str]
    needs: tuple[str, ...] = ()
    instead_of: Optional[str] = None         # runs only if that step failed
    question: Optional[str] = None           # what only the person at the PC can tell
    sound: bool = False                      # the question is about a sound: it can be played again
    makes: Optional[Path] = None             # what has to exist if this step is left out
    timeout_s: int = 600


@dataclass(frozen=True)
class Outcome:
    title: str
    status: str
    seconds: float = 0.0
    output: str = ""
    note: str = ""


def steps(python: str) -> list[Step]:
    ready = ("packages",)
    return [
        Step("packages", "Pachetele Python (circa 270 MB)",
             [python, "-m", "pip", "install", "--only-binary", ":all:", "-r", "requirements.txt"], timeout_s=3600),
        Step("speech-model", "Modelul care înțelege vorba (828 MB)", [python, "bridge/get_model.py"], ready,
             makes=model_path(), timeout_s=7200),
        Step("voice-model", "Vocea Liana (114 MB)", [python, "bridge/get_model.py", "liana"], ready,
             makes=model_path("liana"), timeout_s=1800),
        Step("tests-brain", "Testele creierului", [python, "-m", "unittest", "discover", "-s", "brain"], ready),
        Step("tests-bridge", "Testele podului", [python, "-m", "unittest", "discover", "-s", "bridge"], ready),
        Step("speech", "Înțelegerea vorbirii, pe placa video",
             [python, "bridge/stt_check.py", "--backend", "vulkan"], (*ready, "speech-model")),
        Step("speech-cpu", "Înțelegerea vorbirii, pe procesor (rezerva)",
             [python, "bridge/stt_check.py", "--backend", "cpu"], (*ready, "speech-model"), instead_of="speech"),
        Step("voice", "Vocea Liana", [python, "windows/checks.py", "voice"], (*ready, "voice-model"),
             question="Ai auzit vocea?", sound=True),
        Step("chain", "De la întrebare la răspuns, fără boxă", [python, "windows/checks.py", "chain"],
             (*ready, "speech-model", "voice-model")),
        Step("windows", "Comenzile Windows: volumul coboară și urcă la loc, apoi se deschide Calculatorul",
             [python, "windows/checks.py", "windows"], ready, question="S-a deschis Calculatorul?"),
        Step("account", "Contul YouTube: te conectezi tu, în fereastra care se deschide",
             [python, "windows/checks.py", "account"], ready, timeout_s=900),
        Step("music", "Muzica: se deschide o fereastră mică YouTube Music, fără sunet pe PC",
             [python, "windows/checks.py", "music"], ready, timeout_s=900),                # two questions for the person
        Step("clock", "Ora pe care o va primi boxa", [python, "windows/checks.py", "clock"], ready),
        Step("weather", "Vremea", [python, "windows/checks.py", "weather"], ready),
        Step("claude", "Claude Code", [python, "windows/checks.py", "claude"], ready),
    ]


def child_env(env: Mapping[str, str]) -> dict[str, str]:
    kept = {name: value for name, value in env.items() if name.upper() not in HIDDEN}
    return {**kept, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}


def run(command: list[str], *, timeout_s: int, env: Mapping[str, str],
        say: Callable[[str], Any] = print) -> tuple[int, str]:
    """Run one step; show its output as it comes and return (exit code, output)."""
    try:
        process = subprocess.Popen(command, cwd=ROOT, env=dict(env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        return 127, f"{command[0]}: {exc}"
    late = threading.Event()
    timer = threading.Timer(timeout_s, lambda: (late.set(), process.kill()))
    timer.start()
    lines = []
    try:
        for line in process.stdout or ():
            lines.append(line.rstrip())
            say(f"    {lines[-1]}")
        code = process.wait()
    finally:
        timer.cancel()
        process.kill()
    if late.is_set():
        return code or 1, "\n".join([*lines, f"oprit după {timeout_s} s"])
    return code, "\n".join(lines)


def ask(question: str, sound: bool = False) -> Any:
    """True, False or None (nobody to ask); about a sound also "again" or "no speakers"."""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    answers: dict[str, Any] = {"d": True, "n": False}
    options = "d (da) sau n (nu)"
    if sound:
        answers.update(r="again", f="no speakers")
        options = "d (da), n (nu), r (redă din nou) sau f (PC-ul e fără boxe)"
    while True:
        try:
            answer = input(f"\n>>> {question} Scrie {options}, apoi Enter: ").strip().lower()
        except EOFError:
            return None
        if answer[:1] in answers:
            return answers[answer[0]]


def redact(text: str, home: str = str(Path.home())) -> str:
    """The report may be sent to someone: leave out the user's name, which every path carries."""
    if home:
        text = re.sub(re.escape(home).replace(r"\\", r"\\+"), "~", text, flags=re.IGNORECASE)
    return re.sub(r"(?i)(?:[a-z]:)?[\\/]+users[\\/]+[^\\/\s\"']+", "~", text)


class Installer:
    def __init__(self, steps: Iterable[Step], *, report: Path = REPORT, run: Callable[..., tuple[int, str]] = run,
                 ask: Any = ask, say: Callable[[str], Any] = print, about: str = "",
                 warnings: Iterable[str] = ()) -> None:
        self._steps, self._report = list(steps), report
        self._about = [about, *(f"ATENȚIE: {warning}" for warning in warnings)]
        self._run, self._ask, self._say = run, ask, say
        self._env = child_env(os.environ)
        self.results: list[Outcome] = []

    def install(self, skip: Iterable[str] = ()) -> int:
        """Run every step that can run; returns how many failed."""
        skipped, failed, blocked = set(skip), set(), set()
        for number, step in enumerate(self._steps, 1):
            if step.instead_of and step.instead_of not in failed:
                continue
            if step.name in skipped:
                outcome = Outcome(step.title, SKIPPED, note="la cerere")
                if step.makes and not step.makes.exists():
                    blocked.add(step.name)
            elif missing := [self._title(name) for name in step.needs if name in failed | blocked]:
                blocked.add(step.name)
                outcome = Outcome(step.title, SKIPPED, note=f"depinde de: {', '.join(missing)}")
            else:
                self._say(f"\n[{number}/{len(self._steps)}] {step.title}")
                outcome = self._do(step)
                if outcome.status == FAILED:
                    failed.add(step.name)
            self._say(f"  {outcome.status}  {step.title}" + (f" ({outcome.note})" if outcome.note else ""))
            self.results.append(outcome)
            self._write()
        return len(failed)

    def _do(self, step: Step) -> Outcome:
        started = time.monotonic()
        code, output = self._run(step.command, timeout_s=step.timeout_s, env=self._env)
        seconds = time.monotonic() - started
        if code:
            shown = code if 0 < code < 256 else hex(code & 0xFFFFFFFF)            # Windows crash codes read in hex
            return Outcome(step.title, FAILED, seconds, output, f"cod {shown}")
        if not step.question:
            return Outcome(step.title, OK, seconds, output)
        while (answer := self._ask(step.question, step.sound)) == "again":
            self._run(step.command, timeout_s=step.timeout_s, env=self._env)
        note = f"{step.question} {({True: 'DA', False: 'NU', 'no speakers': 'PC FĂRĂ BOXE'}).get(answer, 'fără răspuns')}"
        return Outcome(step.title, FAILED if answer is False else OK, seconds, output, note)

    def left_to_do(self) -> list[str]:
        return [line[len(TODO):] for result in self.results for line in result.output.splitlines() if line.startswith(TODO)]

    def _title(self, name: str) -> str:
        return next(step.title for step in self._steps if step.name == name)

    def _write(self) -> None:
        summary, details = [], []
        for result in self.results:
            note = f"   [{result.note}]" if result.note else ""
            summary.append(f"{result.status:7} {result.title} ({result.seconds:.0f} s){note}")
            lines = [line.strip() for line in result.output.splitlines() if line.strip()]
            telling = [line for line in lines if TELLING.match(line)]
            if result.status == FAILED and lines[-1:] != telling[-1:]:
                telling += lines[-1:]                                                    # an error's last line says why
            summary += [f"            {line}" for line in telling]
            details.append(f"\n=== {result.title} ===\n{result.output}")
        text = "\n".join(["Asistentul pentru Echo Dot: raportul instalării", *self._about, "", *summary, "", "DETALII", *details])
        self._report.write_text(redact(text) + "\n", encoding="utf-8-sig")               # Notepad reads it right


def room_needed(venv: Path = VENV, model: Path = model_path()) -> int:
    """What is already here from an earlier start needs no room again."""
    return FREE_BYTES - (2 * 10**9 if venv.exists() else 0) - (10**9 if model.exists() else 0)


def folder_problem(folder: str, free_bytes: int, needed: int = FREE_BYTES) -> Optional[str]:
    move = ".\nMută folderul direct în C:\\ și pornește din nou."
    if not folder.isascii():
        return "calea folderului conține diacritice, iar vocea nu își poate citi fișierele de acolo" + move
    if "onedrive" in folder.lower():
        return "folderul e în OneDrive, care ar încerca să urce în cloud peste 2 GB" + move
    if len(folder) > MAX_FOLDER:
        return "calea folderului e prea lungă pentru Windows" + move
    if free_bytes < needed:
        return (f"pe disc sunt liberi doar {free_bytes / 1e9:.1f} GB, iar instalarea mai cere {needed / 1e9:.0f} GB.\n"
                "Eliberează spațiu și pornește din nou.")
    return None


def _registry(path: str, *names: str, half: str = "KEY_WOW64_64KEY") -> Optional[tuple[int, ...]]:
    """Read some numbers Microsoft documents; None if they are not there. Nothing is ever written."""
    import winreg                                                                        # Windows only

    registry: Any = winreg
    try:
        with registry.OpenKey(registry.HKEY_LOCAL_MACHINE, path, 0, registry.KEY_READ | getattr(registry, half)) as key:
            return tuple(registry.QueryValueEx(key, name)[0] for name in names)
    except OSError:
        return None


def runtime_version() -> Optional[tuple[int, ...]]:
    """The newest one named in either half of the registry: some PCs have it only in the 32-bit half."""
    found = [_registry(r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64", "Major", "Minor", half=half)
             for half in ("KEY_WOW64_64KEY", "KEY_WOW64_32KEY")]
    return max(filter(None, found), default=None)


def smart_app_control() -> Optional[int]:
    """0 off, 1 on, 2 only evaluating."""
    state = _registry(r"SYSTEM\CurrentControlSet\Control\CI\Policy", "VerifiedAndReputablePolicyState")
    return state[0] if state else None


def blocking_warning(state: Optional[int]) -> Optional[str]:
    if state != 1:
        return None
    return ("Smart App Control e pornit. Windows va bloca probabil biblioteca de înțelegere a vorbirii, fiindcă nu e "
            "semnată. Nu schimba setarea; trimite-i lui Claude raportul.")


def runtime_ok(version: Optional[tuple[int, ...]]) -> bool:
    return version is not None and version >= RUNTIME


def ensure_runtime(version: Callable[[], Optional[tuple[int, ...]]] = runtime_version,
                   winget: Callable[[list[str]], Any] = subprocess.run) -> tuple[str, Optional[str]]:
    """Python does not bring this Microsoft library, and speech recognition cannot start without it.

    Returns what is installed, and a warning if that is not enough.
    """
    if not runtime_ok(version()):
        print("\nLipsește Microsoft Visual C++ Runtime sau e prea vechi. Îl iau de la Microsoft, prin winget (circa 25 MB).")
        print("Windows îți va cere permisiunea.")
        try:                                                      # the console stays the person's, to answer winget
            winget(["winget", "install", "--id", RUNTIME_ID, "--exact", "--source", "winget"])
        except OSError:
            print("Nu găsesc winget.")
    found = version()
    about = "Visual C++ Runtime " + (".".join(map(str, found)) if found else "LIPSEȘTE")
    if runtime_ok(found):
        return about, None
    return about, (f"Microsoft Visual C++ Runtime lipsește sau e prea vechi, deci înțelegerea vorbirii probabil nu va "
                   f"porni. Ia-l de la {RUNTIME_URL}, apoi pornește din nou INSTALEAZA.cmd.")


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def make_venv(run: Callable[..., tuple[int, str]] = run) -> bool:
    """A private place for the packages. One that works is kept."""
    env = child_env(os.environ)
    probe = "import sys, pip; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))"
    if run([str(venv_python()), "-c", probe], timeout_s=60, env=env)[0] == 0:
        return True
    return run([sys.executable, "-m", "venv", "--clear", str(VENV)], timeout_s=300, env=env)[0] == 0


def main() -> int:
    p = argparse.ArgumentParser(description="Install the assistant on this PC and check it")
    p.add_argument("--skip", nargs="*", default=[], choices=[step.name for step in steps("")], help="steps to leave out")
    args = p.parse_args()

    print("Asistentul pentru Echo Dot: instalare și verificare")
    print("Descarcă circa 1,2 GB. Nu atinge boxa și nu face nicio cerere plătită.")
    if problem := folder_problem(str(ROOT), shutil.disk_usage(ROOT).free, room_needed()):
        print(f"\nNu pot instala aici: {problem}")
        return 2
    about, warnings = f"{platform.platform()}, Python {platform.python_version()}", []
    if WINDOWS:
        runtime, runtime_warning = ensure_runtime()
        about = f"{about}, {runtime}"
        warnings = [warning for warning in (runtime_warning, blocking_warning(smart_app_control())) if warning]
    print(about, *(f"\nATENȚIE: {warning}" for warning in warnings))
    if not make_venv():
        print("\nNu am putut pregăti folderul .venv. Trimite-i lui Claude ce scrie mai sus.")
        return 2

    installer = Installer(steps(str(venv_python())), about=about, warnings=warnings)
    failures = installer.install(args.skip)
    print("\n" + ("Totul merge." if not failures else f"{failures} pași nu au mers.") + f" Raportul: {REPORT.name}")
    for warning in warnings:                                       # the first time has long scrolled away
        print(f"ATENȚIE: {warning}")
    for left in installer.left_to_do():
        print(f"\nMai ai de făcut: {left}")
    if WINDOWS:
        getattr(os, "startfile")(REPORT)
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\nOprit. Când pornești din nou, pașii terminați rămân, iar o descărcare întreruptă o ia de la capăt.")
