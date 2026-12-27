"""Offline tests for the Claude Code tools: no session is read, no task is run.

Run:  python3 test_claude_pc.py            (from brain/)
"""
from __future__ import annotations

import os
import sys
import threading
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from claude_pc import ClaudeCode, Outcome, Session, claude_tools
from tools import Toolbox

NOW = 1_800_000_000.0
HOUR = 3600.0


class FakeClaude:
    """Stands in for Claude Code: canned sessions, tasks that finish when told, transcripts that change."""

    def __init__(self, folder: str):
        self.listed = [
            Session("aaaaaaaa-1111", "claude-dot", folder, NOW - 5 * HOUR),
            Session("bbbbbbbb-2222", "Factură lunară", "C:\\gone", NOW - 9 * HOUR),
        ]
        self.now = NOW
        self.said: dict[str, int] = {}
        self.runs: list[dict] = []
        self.release = threading.Event()
        self.release.set()
        self.outcome = Outcome("Am redenumit pozele.", ok=True)

    def sessions(self, limit):
        return self.listed[:limit]

    def transcript(self, session_id):
        return [("user", "vechi " * 50)] * (40 + self.said.get(session_id, 0)) \
            + [("user", "Cum stăm?"), ("assistant", f"Capătul lui {session_id}.")]

    def say(self, session_id):
        """Someone talks in the session."""
        self.said[session_id] = self.said.get(session_id, 0) + 1
        self.touch(session_id)

    def touch(self, session_id):
        """The transcript file changes; opening or closing a window is enough."""
        self.now += 1
        self.listed = [replace(s, modified=self.now) if s.id == session_id else s for s in self.listed]

    def run(self, prompt, *, resume, fork, cwd, stop):
        self.runs.append({"prompt": prompt, "resume": resume, "fork": fork, "cwd": cwd})
        while not self.release.wait(0.01):
            if stop.is_set():
                return Outcome("", ok=False)
        written = resume
        if fork or resume is None:
            written = f"copy{len(self.runs)}-9999"
            self.listed = [Session(written, "Copie", cwd, 0.0), *self.listed]
        self.say(written)
        return replace(self.outcome, session=written)


class ClaudeToolsTests(unittest.TestCase):
    def setUp(self):
        self.claude = FakeClaude(folder="/")
        self.box = Toolbox(claude_tools(self.claude, "/home", quick_wait_s=0.05))
        self.addCleanup(self.claude.release.set)

    def call(self, name, **args):
        return self.box.call(name, args)

    def start(self, **args):
        self.assertIsNotNone(self.box.call("claude_task", args).question)
        return self.box.call("claude_task", args, confirmed=True)

    def finished(self):
        text = ""
        for _ in range(100):
            text = self.call("claude_task_status").content
            if "STILL RUNNING" not in text:
                break
            threading.Event().wait(0.02)
        return text

    def test_lists_sessions_and_searches_without_diacritics(self):
        text = self.call("claude_sessions").content
        self.assertIn("aaaaaaaa", text)
        self.assertIn("claude-dot", text)
        found = self.call("claude_sessions", search="factura").content
        self.assertIn("bbbbbbbb", found)
        self.assertNotIn("claude-dot", found)
        self.assertIn("No session", self.call("claude_sessions", search="xyz").content)

    def test_reads_the_end_of_a_session_within_a_size_limit(self):
        text = self.call("claude_session_read", session="aaaaaaaa").content
        self.assertIn("Capătul lui aaaaaaaa-1111.", text)
        self.assertLess(len(text), 7000)

    def test_unknown_session_is_an_error(self):
        self.assertTrue(self.call("claude_session_read", session="zzzz").is_error)
        self.assertTrue(self.call("claude_task", task="ceva", session="zzzz").is_error)
        self.assertEqual(self.claude.runs, [])

    def test_task_is_read_back_word_for_word_before_it_runs(self):
        asked = self.call("claude_task", task="Redenumește pozele din vacanță")
        self.assertIn("Redenumește pozele din vacanță", asked.question or "")
        self.assertEqual(self.claude.runs, [])

    def test_task_too_long_to_read_back_is_refused(self):
        self.assertTrue(self.call("claude_task", task="a" * 401).is_error)

    def test_quick_task_returns_its_result(self):
        result = self.start(task="Redenumește pozele")
        self.assertIn("Am redenumit pozele.", result.content)
        run = self.claude.runs[0]
        self.assertTrue(run["prompt"].startswith("Redenumește pozele"))
        self.assertEqual((run["resume"], run["fork"], run["cwd"]), (None, False, "/home"))

    def test_task_can_continue_a_session_in_its_own_folder(self):
        asked = self.call("claude_task", task="Continuă", session="aaaaaaaa")
        self.assertIn("claude-dot", asked.question or "")
        result = self.start(task="Continuă", session="aaaaaaaa")
        run = self.claude.runs[0]
        self.assertEqual((run["resume"], run["cwd"]), ("aaaaaaaa-1111", "/"))
        self.assertTrue(run["fork"])          # it may be open in a window: two writers would lose messages
        self.assertIn("copy", result.content)

    def continued(self, session):
        """Which transcript a follow-up task resumes, and whether it makes a new copy."""
        self.start(task="Pasul următor", session=session)
        return self.claude.runs[-1]["resume"], self.claude.runs[-1]["fork"]

    def test_follow_up_continues_the_assistants_own_copy(self):
        self.start(task="Pasul 1", session="aaaaaaaa")
        self.assertEqual(self.continued("aaaaaaaa"), ("copy1-9999", False))
        self.assertEqual(self.continued("copy1"), ("copy1-9999", False))
        self.assertIn("Capătul lui copy1-9999", self.call("claude_session_read", session="aaaaaaaa").content)

    def test_work_in_the_original_window_is_picked_up(self):
        self.start(task="Pasul 1", session="aaaaaaaa")
        self.claude.say("aaaaaaaa-1111")
        self.assertEqual(self.continued("aaaaaaaa"), ("aaaaaaaa-1111", True))

    def test_closing_the_original_window_does_not_lose_the_voice_work(self):
        self.start(task="Pasul 1", session="aaaaaaaa")
        self.claude.touch("aaaaaaaa-1111")
        self.assertEqual(self.continued("aaaaaaaa"), ("copy1-9999", False))

    def test_a_copy_the_user_opened_is_not_written_to(self):
        self.start(task="Pasul 1", session="aaaaaaaa")
        self.claude.touch("copy1-9999")
        self.assertEqual(self.continued("aaaaaaaa"), ("copy1-9999", True))
        self.assertEqual(self.continued("aaaaaaaa"), ("copy2-9999", False))

    def test_a_deleted_copy_does_not_block_the_original(self):
        self.start(task="Pasul 1", session="aaaaaaaa")
        self.claude.listed = [s for s in self.claude.listed if s.id != "copy1-9999"]
        self.assertEqual(self.continued("aaaaaaaa"), ("aaaaaaaa-1111", True))

    def test_finished_work_is_not_called_failed_when_the_session_list_breaks(self):
        self.claude.sessions = mock.Mock(side_effect=OSError("locked"))
        with self.assertLogs("echo.claude_pc", "ERROR"):
            self.assertIn("FINISHED", self.start(task="Redenumește pozele").content)

    def test_a_new_task_can_be_continued_by_its_session_id(self):
        self.assertIn("copy1-99", self.start(task="Fă ceva nou").content)
        self.assertEqual(self.continued("copy1-99"), ("copy1-9999", False))

    def test_missing_session_folder_falls_back_to_the_default(self):
        self.start(task="Continuă", session="bbbbbbbb")
        self.assertEqual(self.claude.runs[0]["cwd"], "/home")

    def test_long_task_keeps_running_and_can_be_checked_later(self):
        self.claude.release.clear()
        self.assertIn("STILL RUNNING", self.start(task="Fă curat").content)
        self.assertIn("STILL RUNNING", self.call("claude_task_status").content)
        busy = self.box.call("claude_task", {"task": "Alta"}, confirmed=True)
        self.assertTrue(busy.is_error)                        # one at a time
        self.claude.release.set()
        self.assertIn("Am redenumit pozele.", self.finished())
        self.assertEqual(len(self.claude.runs), 1)

    def test_stop_interrupts_the_running_task(self):
        self.assertTrue(self.call("claude_task_stop").is_error)     # nothing to stop
        self.claude.release.clear()
        self.start(task="Fă curat")
        self.assertFalse(self.call("claude_task_stop").is_error)
        self.assertIn("STOPPED", self.finished())
        self.claude.release.set()
        self.assertIn("FINISHED", self.start(task="Alta").content)     # the stop was only for that task

    def test_failed_task_and_blocked_actions_are_reported(self):
        self.claude.outcome = Outcome("Nu sunt autentificat.", ok=False)
        self.assertIn("FAILED", self.start(task="Fă").content)
        self.claude.outcome = Outcome("Am făcut o parte.", ok=True, blocked=2)
        self.assertIn("2 actions were blocked", self.start(task="Fă iar").content)

    def test_a_crash_in_claude_code_is_a_failure_not_silence(self):
        def boom(*_, **__):
            raise RuntimeError("claude.exe not found")

        self.claude.run = boom
        with self.assertLogs("echo.claude_pc", "ERROR"):
            self.assertIn("FAILED", self.start(task="Fă").content)
        self.assertIn("No task", Toolbox(claude_tools(self.claude, "/home")).call("claude_task_status", {}).content)


class ResultMessage(SimpleNamespace):
    pass


class FakeSDK:
    """The parts of ``claude_agent_sdk`` that ClaudeCode uses, following its documented behaviour."""

    ResultMessage = ResultMessage

    def __init__(self, **result):
        self.log: list[str] = []
        self.options: dict = {}
        self.on_connect = lambda: None
        self.result = ResultMessage(**{"subtype": "success", "is_error": False, "result": "Gata.", "errors": None,
                                       "permission_denials": [], "session_id": "s1", **result})
        sdk = self

        class Client:
            def __init__(self, options):
                self.interrupted = False

            async def __aenter__(self):
                sdk.on_connect()
                return self

            async def __aexit__(self, *exc):
                sdk.log.append("closed")

            async def query(self, prompt):
                sdk.log.append(f"asked: {prompt}")

            async def interrupt(self):
                sdk.log.append("interrupted")
                self.interrupted = True

            async def receive_response(self):
                import asyncio

                while sdk.hold and not self.interrupted:
                    await asyncio.sleep(0.01)
                yield SimpleNamespace(text="on it")
                yield sdk.result

        self.hold = False
        self.ClaudeSDKClient = Client

    def ClaudeAgentOptions(self, **options):
        self.options = options


class ClaudeCodeTests(unittest.TestCase):
    """The adapter itself, with the SDK replaced."""

    def run_with(self, sdk, stop=None, login="claude.ai"):
        with mock.patch.dict(sys.modules, claude_agent_sdk=sdk):
            return ClaudeCode(login=lambda: login).run("Fă curat", resume="s0", fork=True, cwd="/",
                                                       stop=stop or threading.Event())

    def test_answer_blocked_actions_and_session(self):
        sdk = FakeSDK(permission_denials=[1, 2])
        self.assertEqual(self.run_with(sdk), Outcome("Gata.", ok=True, blocked=2, session="s1"))
        self.assertEqual(sdk.log, ["asked: Fă curat", "closed"])
        self.assertEqual({k: sdk.options[k] for k in ("cwd", "resume", "fork_session", "permission_mode")},
                         {"cwd": "/", "resume": "s0", "fork_session": True, "permission_mode": "auto"})

    def test_unfinished_background_work_is_never_left_behind(self):
        # Closing the client kills background work, so none may start; a long install must not time out either.
        sdk = FakeSDK()
        self.run_with(sdk)
        self.assertEqual(sdk.options["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"], "1")
        self.assertGreaterEqual(int(sdk.options["env"]["BASH_DEFAULT_TIMEOUT_MS"]), 30 * 60_000)
        self.assertTrue(sdk.options["wait_for_background_agents"])

    def test_large_files_fit_through(self):
        # A PDF of 400 KB already breaks the SDK's default limit of 1 MiB per message.
        sdk = FakeSDK()
        self.run_with(sdk)
        self.assertGreaterEqual(sdk.options["max_buffer_size"], 64 * 1024 * 1024)

    def test_only_the_claude_ai_plan_pays_for_a_task(self):
        for login in ("none", "api_key", "third_party", "unknown"):       # a Console account would be billed
            sdk = FakeSDK()
            outcome = self.run_with(sdk, login=login)
            self.assertFalse(outcome.ok)
            self.assertIn("plan", outcome.text)
            self.assertEqual(sdk.log, [])

    def test_the_paid_api_sign_in_is_out_of_reach(self):
        # Without a claude.ai login Claude Code would bill the ``ant auth login`` profile.
        sdk = FakeSDK()
        found = []
        sdk.on_connect = lambda: found.append(os.listdir(sdk.options["env"]["ANTHROPIC_CONFIG_DIR"]))
        self.run_with(sdk)
        self.assertEqual(found, [[]])

    def test_errors_keep_their_reason(self):
        for fields, reason in (({"errors": ["disk plin"]}, "disk plin"), ({}, "error_during_execution")):
            sdk = FakeSDK(subtype="error_during_execution", is_error=True, result=None, **fields)
            outcome = self.run_with(sdk)
            self.assertEqual((outcome.ok, outcome.text), (False, reason))

    def test_stop_during_start_up_means_the_task_never_starts(self):
        sdk, stop = FakeSDK(), threading.Event()
        sdk.on_connect = stop.set
        self.assertFalse(self.run_with(sdk, stop).ok)
        self.assertEqual(sdk.log, ["closed"])

    def test_stop_interrupts_a_running_task(self):
        sdk, stop = FakeSDK(subtype="error_during_execution", is_error=True, result=None), threading.Event()
        sdk.hold = True
        threading.Timer(0.1, stop.set).start()
        self.assertFalse(self.run_with(sdk, stop).ok)
        self.assertEqual(sdk.log, ["asked: Fă curat", "interrupted", "closed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
