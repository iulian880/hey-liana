"""Claude Code on this computer: read its sessions, continue one, or give it any task.

The voice assistant itself runs no shell commands. It hands the task to Claude Code,
which works with the user's own login in "auto" mode: a classifier reviews each action
and blocks the dangerous ones. The task is read back to the user, word for word, and
starts only after a spoken yes.

``ClaudeCode`` is the only part that uses the Agent SDK; tests replace it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from tools import Tool, ToolError, fold

log = logging.getLogger("echo.claude_pc")

QUICK_WAIT_S = 25.0          # the Echo gives up on an answer after 90 s
SEARCHED, LISTED = 300, 12   # sessions looked at, sessions shown
READ_MESSAGES, READ_CHARS, MESSAGE_CHARS = 12, 6000, 1000
RESULT_CHARS = 4000
COMMAND_LIMIT_MS = 30 * 60_000
MAX_TASK_CHARS = 400         # it has to be read back aloud

PLAN = "claude.ai"           # the sign-in that uses the subscription; the others are billed per use

SPOKEN = ("(This request was spoken to the home voice assistant; nobody is at the keyboard. Finish all the work "
          "before you answer: whatever still runs in the background is stopped when you do. When you are done, end with "
          "a summary of at most three short sentences in the language of the request: it is read aloud.)")


@dataclass(frozen=True)
class Session:
    id: str
    title: str
    folder: str
    modified: float          # seconds since the epoch


@dataclass(frozen=True)
class Outcome:
    text: str
    ok: bool
    blocked: int = 0         # actions refused by Claude Code's permission check
    session: Optional[str] = None                        # the session that holds this work


class Claude(Protocol):
    def sessions(self, limit: int) -> list[Session]: ...
    def transcript(self, session_id: str) -> list[tuple[str, str]]: ...
    def run(self, prompt: str, *, resume: Optional[str], fork: bool, cwd: str, stop: threading.Event) -> Outcome: ...


def bundled_claude() -> Path:
    import claude_agent_sdk

    return Path(claude_agent_sdk.__file__).parent / "_bundled" / ("claude.exe" if sys.platform == "win32" else "claude")


def login_method() -> str:
    """How Claude Code would sign in for a task: ``PLAN``, "none", "api_key"... Sends no request."""
    with tempfile.TemporaryDirectory(prefix="echo-", ignore_cleanup_errors=True) as empty:
        answer = subprocess.run([str(bundled_claude()), "auth", "status", "--json"], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                                env={**os.environ, "ANTHROPIC_CONFIG_DIR": empty}).stdout
    try:
        return str(json.loads(answer)["authMethod"])
    except (ValueError, KeyError, TypeError):
        return "unknown"


class ClaudeCode:
    """The real thing, through the Claude Agent SDK (which brings its own Claude Code)."""

    def __init__(self, login: Callable[[], str] = login_method) -> None:
        self._login = login

    def sessions(self, limit: int) -> list[Session]:
        from claude_agent_sdk import list_sessions

        return [Session(s.session_id, s.custom_title or s.summary, s.cwd or "", s.last_modified / 1000)
                for s in list_sessions(limit=limit)]

    def transcript(self, session_id: str) -> list[tuple[str, str]]:
        from claude_agent_sdk import get_session_messages

        return [(m.type, text) for m in get_session_messages(session_id) if (text := message_text(m.message))]

    def run(self, prompt: str, *, resume: Optional[str], fork: bool, cwd: str, stop: threading.Event) -> Outcome:
        if (method := self._login()) != PLAN:
            return Outcome(f"Nothing was started: Claude Code on this PC is not signed in with the user's claude.ai "
                           f"plan ({method}), and anything else could cost money. They have to sign in at the PC.", ok=False)
        with tempfile.TemporaryDirectory(prefix="echo-", ignore_cleanup_errors=True) as empty:
            return asyncio.run(self._run(prompt, resume, fork, cwd, stop, empty))

    async def _run(self, prompt: str, resume: Optional[str], fork: bool, cwd: str, stop: threading.Event,
                   empty: str) -> Outcome:
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

        options = ClaudeAgentOptions(
            cwd=cwd, resume=resume, fork_session=fork, permission_mode="auto",
            system_prompt={"type": "preset", "preset": "claude_code"},
            # Closing the client kills background work, so nothing may be left there. A command
            # that runs out of time is then stopped, hence the long limit (an install, a backup).
            wait_for_background_agents=True,
            max_buffer_size=64 * 1024 * 1024,           # the default breaks on a PDF of 400 KB
            env={"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "BASH_DEFAULT_TIMEOUT_MS": str(COMMAND_LIMIT_MS),
                 # The voice brain's ``ant auth login`` lives here. Without a claude.ai login Claude
                 # Code would use it and bill the API; now it says that it is not logged in.
                 "ANTHROPIC_CONFIG_DIR": empty})
        result = None
        async with ClaudeSDKClient(options=options) as client:
            if stop.is_set():                           # starting takes seconds
                return Outcome("Stopped before it started.", ok=False)
            await client.query(prompt)
            stopper = asyncio.create_task(_interrupt_on(stop, client))
            try:
                async for message in client.receive_response():
                    if isinstance(message, ResultMessage):
                        result = message
            finally:
                stopper.cancel()
        if result is None:
            return Outcome("Claude Code ended without an answer.", ok=False)
        return Outcome(result.result or "; ".join(result.errors or []) or result.subtype,
                       ok=not result.is_error and result.subtype == "success",
                       blocked=len(result.permission_denials or []), session=result.session_id)


async def _interrupt_on(stop: threading.Event, client: Any) -> None:
    while not stop.is_set():
        await asyncio.sleep(0.2)
    await client.interrupt()


def message_text(message: Any) -> str:
    """The words of a transcript message, without tool calls, results or thinking."""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    return "\n".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text").strip()


class _Runner:
    """Runs one task at a time in the background, so that long ones outlive the question."""

    def __init__(self, quick_wait_s: float) -> None:
        self._quick_wait_s = quick_wait_s
        self._lock = threading.Lock()
        self._done, self._stop = threading.Event(), threading.Event()
        self._task: Optional[str] = None
        self._outcome: Optional[Outcome] = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._done.is_set()

    def start(self, task: str, work: Callable[[threading.Event], Outcome]) -> str:
        """``work`` gets an event that asks it to stop."""
        with self._lock:
            if self.running:
                raise ToolError(f"still working on another task: {self._task}")
            self._task, self._outcome = task, None
            self._done.clear()
            self._stop = threading.Event()              # a late stop must not hit the next task
        threading.Thread(target=self._work, args=(work, self._stop), daemon=True).start()
        self._done.wait(self._quick_wait_s)
        return self.status()

    def _work(self, work: Callable[[threading.Event], Outcome], stop: threading.Event) -> None:
        try:
            self._outcome = work(stop)
        except Exception as exc:
            log.exception("Claude Code task failed")
            self._outcome = Outcome(f"{type(exc).__name__}: {exc}", ok=False)
        finally:
            self._done.set()

    def status(self) -> str:
        if self._task is None:
            return "No task was given to Claude Code since the assistant started."
        outcome = self._outcome
        if self.running or outcome is None:
            return f"STILL RUNNING: {self._task}\nTell the user they can ask later whether it is done."
        ended = "FINISHED" if outcome.ok else "STOPPED by the user" if self._stop.is_set() else "FAILED"
        lines = [f"{ended}: {self._task}", outcome.text[-RESULT_CHARS:]]
        if outcome.blocked:
            lines.append(f"{outcome.blocked} actions were blocked as too risky.")
        if outcome.session:
            lines.append(f"To continue this work, use session {outcome.session[:8]}.")
        return "\n".join(lines)

    def stop(self) -> str:
        if not self.running:
            raise ToolError("no task is running")
        self._stop.set()
        return f"Asked Claude Code to stop: {self._task}"


def claude_tools(claude: Claude, folder: str, *, quick_wait_s: float = QUICK_WAIT_S) -> list[Tool]:
    runner = _Runner(quick_wait_s)
    # session id -> (its state when we worked on it, the session that holds our work)
    worked: dict[str, tuple[float, str]] = {}

    def find(session: str) -> Session:
        matches = [s for s in claude.sessions(SEARCHED) if session and s.id.startswith(session)]
        if len(matches) != 1:
            raise ToolError(f"no single session has the id {session!r}; use one from claude_sessions")
        return matches[0]

    def latest(session: str) -> tuple[Session, bool]:
        """Where to go on with a session, and whether only this assistant writes there.

        Any session may be open in a window, and two programs writing to one session lose
        messages. So the assistant works in a copy, and later goes on in that copy, unless the
        user has talked in the original since. Closing a window changes the file too, so for the
        original only its messages count. For our own copy any change means that someone opened it.
        """
        chosen = find(session)
        listed = {s.id: s for s in claude.sessions(SEARCHED)}
        while note := worked.get(chosen.id):
            state, holder = note
            if holder == chosen.id:
                return chosen, state == chosen.modified
            if holder not in listed or state != len(claude.transcript(chosen.id)):
                break
            chosen = listed[holder]
        return chosen, False

    def note_work(holder: str) -> None:
        try:
            worked.update({s.id: (s.modified, s.id) for s in claude.sessions(SEARCHED) if s.id == holder})
        except Exception:                                # the task itself is done: only the next one gets a new copy
            log.exception("cannot look up session %s", holder)

    def sessions(search: str = "") -> str:
        words = fold(search).split()
        found = [s for s in claude.sessions(SEARCHED) if all(w in fold(f"{s.title} {s.folder}") for w in words)]
        if not found:
            return "No session matches."
        lines = [f"{s.id[:8]} | {s.title[:100]} | {s.folder} | {datetime.fromtimestamp(s.modified):%Y-%m-%d %H:%M}"
                 for s in found[:LISTED]]
        return "\n".join([f"{len(found)} sessions, newest first", "id | title | folder | last used", *lines])

    def read(session: str) -> str:
        chosen, _ = latest(session)
        recent = claude.transcript(chosen.id)[-READ_MESSAGES:]
        text = "\n\n".join(f"{role}: {said[-MESSAGE_CHARS:]}" for role, said in recent)
        return f"End of the session {chosen.title!r}:\n{text[-READ_CHARS:]}"

    def task_question(task: str, session: str = "") -> str:
        where = f"În sesiunea {find(session).title}" if session else "Pe calculator"
        return f"{where}: {task.strip().rstrip('.')}. Confirmi?"

    def run_task(task: str, session: str = "") -> str:
        chosen, ours = latest(session) if session else (None, False)
        fork = chosen is not None and not ours
        messages = len(claude.transcript(chosen.id)) if chosen and fork else 0
        cwd = chosen.folder if chosen and os.path.isdir(chosen.folder) else folder

        def work(stop: threading.Event) -> Outcome:
            outcome = claude.run(f"{task}\n\n{SPOKEN}", resume=chosen.id if chosen else None,
                                 fork=fork, cwd=cwd, stop=stop)
            if outcome.session:
                if chosen and fork:
                    worked[chosen.id] = (messages, outcome.session)
                note_work(outcome.session)
            return outcome

        status = runner.start(task, work)
        if fork:
            status += "\nThe work is in a copy of the session; a window that shows the original does not show it."
        return status

    session_id = {"type": "string", "maxLength": 40, "description": "Id from claude_sessions."}
    return [
        Tool("claude_sessions", "List the user's Claude Code sessions on this computer (chats about their projects).",
             {"search": {"type": "string", "maxLength": 80, "description": "Words from the title or folder."}},
             (), sessions),
        Tool("claude_session_read", "Read the last messages of a Claude Code session, to say where it stands.",
             {"session": session_id}, ("session",), read),
        Tool("claude_task", "Have Claude Code do something on this computer: files, programs, settings, code, "
             "documents, anything the pc_ tools cannot do. Give a session id to continue that session's work. "
             "The user hears the task and must agree before it starts.",
             {"task": {"type": "string", "maxLength": MAX_TASK_CHARS,
                       "description": "One or two complete sentences in the user's language; they are read back "
                                      "to the user and are all Claude Code gets."},
              "session": session_id},
             ("task",), run_task, task_question),
        Tool("claude_task_status", "Check whether the last claude_task is done and what it answered.",
             {}, (), runner.status),
        Tool("claude_task_stop", "Stop the running claude_task.", {}, (), runner.stop),
    ]
