"""Offline tests for the brain: no real call, no cost, no network.

Run:  python3 test_brain.py            (from brain/)
"""
from __future__ import annotations

import logging
import unittest
from types import SimpleNamespace as Block

from brain import Brain
from tools import Tool, Toolbox

logging.getLogger("echo").setLevel(logging.ERROR)     # expected warnings are not test output
OFFLINE = (OSError("offline"),) * 2       # the first failure is tried once more
START = 1_798_358_700.0          # 2026-12-27, in the morning in Romania


def text(words):
    return Block(type="text", text=words)


def tool_use(name, args, id="t1"):
    return Block(type="tool_use", id=id, name=name, input=args)


class HTTPError(Exception):
    def __init__(self, status_code):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def message(*content, stop="end_turn", tokens=100):
    usage = Block(input_tokens=tokens, output_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return Block(content=list(content), stop_reason=stop, usage=usage)


class FakeClient:
    """Answers with the scripted messages, in order, and records every request."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.beta = Block(messages=Block(create=self._create))

    def _create(self, **request):
        self.calls.append(request)
        step = self.script.pop(0)
        if callable(step):
            step = step()
        if isinstance(step, Exception):
            raise step
        return step


class BrainTestCase(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.ran: list[tuple] = []

        def run(tool):
            return lambda **args: self.ran.append((tool, args)) or f"{tool} done"

        action = {"action": {"type": "string"}}
        self.toolbox = Toolbox([
            Tool("lamp", "Lamp.", action, (), run("lamp")),
            Tool("power", "Power.", action, (), run("power"), confirm=lambda **args: "Închid calculatorul. Confirmi?"),
        ])

    def brain(self, *script):
        self.client = FakeClient(*script)
        return Brain(self.client, toolbox=self.toolbox, clock=lambda: self.now, pause=lambda seconds: None)

    def sent(self, call=-1):
        return self.client.calls[call]["messages"]


class ReplyTests(BrainTestCase):
    def test_request_shape(self):
        self.assertEqual(self.brain(message(text("Bună."))).reply("Salut"), "Bună.")
        request = self.client.calls[0]
        self.assertEqual(request["model"], "claude-opus-5-6")
        self.assertEqual(request["output_config"], {"effort": "low"})
        self.assertTrue(request["system"].startswith("Ești asistentul vocal"))
        self.assertEqual((request["fallbacks"], request["betas"]), ("default", ["server-side-fallback-2026-07-01"]))
        self.assertEqual([t["name"] for t in request["tools"]], ["web_search", "lamp", "power"])

    def test_time_travels_with_the_question_not_in_the_system_prompt(self):
        brain = self.brain(message(text("a")), message(text("b")))
        brain.reply("Cât e ceasul?")
        self.now += 600
        brain.reply("Dar acum?")
        first, second = (self.sent()[i]["content"] for i in (0, 2))
        self.assertIn("duminică, 27 decembrie 2026", first[0]["text"])
        self.assertNotEqual(first[0]["text"], second[0]["text"])
        self.assertEqual(self.client.calls[0]["system"], self.client.calls[1]["system"])

    def test_claude_is_told_when_the_words_are_typed(self):
        self.client = FakeClient(message(text("a")))
        Brain(self.client, clock=lambda: self.now, note="scris").reply("Salut")
        self.assertRegex(self.sent()[0]["content"][0]["text"], r"^\[duminică, .*, ora \d\d:\d\d; scris\]$")

    def test_every_request_tells_what_it_cost(self):
        spent = []
        answer = message(tool_use("lamp", {}), stop="tool_use")
        answer.usage = Block(input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=1_000_000,
                             cache_creation_input_tokens=1_000_000, server_tool_use=Block(web_search_requests=3))
        self.client = FakeClient(answer, message(text("gata"), tokens=500_000))
        Brain(self.client, toolbox=self.toolbox, clock=lambda: self.now, on_cost=spent.append).reply("Aprinde")
        self.assertEqual([round(dollars, 4) for dollars in spent], [11.23, 2.0002])

    def test_history_keeps_whole_answers_and_only_grows(self):
        thinking = Block(type="thinking", thinking="", signature="s")
        brain = self.brain(message(thinking, text("unu")), message(text("doi")))
        brain.reply("1")
        brain.reply("2")
        self.assertEqual(self.sent(1)[:1], self.sent(0))
        self.assertIs(self.sent(1)[1]["content"][0], thinking)
        self.assertEqual([m["role"] for m in self.sent(1)], ["user", "assistant", "user"])

    def test_new_conversation_after_half_an_hour(self):
        brain = self.brain(message(text("a")), message(text("b")))
        brain.reply("1")
        self.now += 31 * 60
        brain.reply("2")
        self.assertEqual(len(self.sent()), 1)

    def test_long_conversation_ends_sooner_because_it_costs_more(self):
        brain = self.brain(*(message(text("a"), tokens=15_000) for _ in range(3)))
        brain.reply("1")
        self.now += 60
        brain.reply("2")
        self.assertEqual(len(self.sent()), 3)      # still talking: keep the thread
        self.now += 6 * 60
        brain.reply("3")
        self.assertEqual(len(self.sent()), 1)

    def test_refused_or_cut_answers_are_spoken_but_not_remembered(self):
        for stop in ("refusal", "max_tokens", "schema_enforcement_failed"):
            brain = self.brain(message(tool_use("lamp", {}), stop=stop), message(text("ok")))
            self.assertTrue(brain.reply("ceva"))
            brain.reply("altceva")
            self.assertEqual(len(self.sent()), 1, stop)
        self.assertEqual(self.ran, [])

    def test_empty_answer_has_a_spoken_fallback(self):
        self.assertTrue(self.brain(message()).reply("ceva"))

    def test_network_failure_leaves_the_conversation_intact(self):
        brain = self.brain(message(text("a")), *OFFLINE, message(text("c")))
        brain.reply("1")
        with self.assertRaises(OSError):
            brain.reply("2")
        brain.reply("3")
        self.assertEqual(len(self.sent()), 3)

    def test_a_refused_tool_result_does_not_block_later_questions(self):
        # The API keeps refusing as long as the refused text is sent again.
        brain = self.brain(message(tool_use("lamp", {}), stop="tool_use"), message(stop="refusal"), message(text("ok")))
        self.assertTrue(brain.reply("Citește sesiunea"))
        self.assertEqual(brain.reply("Cât e ceasul?"), "ok")
        self.assertEqual(len(self.sent()), 1)

    def test_one_question_never_outlasts_the_echo(self):
        # The Echo gives up after 90 s. Every first try runs out of time here.
        def silent():
            self.now += self.client.calls[-1]["timeout"]
            raise TimeoutError

        def slow():
            self.now += self.client.calls[-1]["timeout"]
            return message(tool_use("lamp", {}), stop="tool_use")

        brain = self.brain(*[silent, slow] * 10)
        self.assertTrue(brain.reply("Știri"))
        self.assertLessEqual(self.now - START, 80)

    def test_devices_that_hang_do_not_outlast_the_echo(self):
        def hang(**_):
            self.now += 10
            return "?"

        self.toolbox = Toolbox([Tool("lamp", "Lamp.", {}, (), hang)])
        lamps = message(*(tool_use("lamp", {}, f"t{i}") for i in range(12)), stop="tool_use")
        brain = self.brain(lamps, message(text("ok")))
        self.assertTrue(brain.reply("Stinge toate luminile"))
        self.assertLessEqual(self.now - START, 80)
        brain.reply("Ce s-a întâmplat?")
        results = [b["content"] for b in self.sent()[-1]["content"] if b["type"] == "tool_result"]
        self.assertEqual(len(results), 12)
        self.assertEqual(results[0], "?")
        self.assertIn("NOT DONE", results[-1])

    def test_a_short_outage_is_tried_once_more(self):
        for failure in (OSError("reset"), HTTPError(529)):
            brain = self.brain(failure, message(text("Bună.")))
            self.assertEqual(brain.reply("Salut"), "Bună.")

    def test_rate_limit_and_bad_requests_are_not_retried(self):
        # The wait asked for by a 429 can be longer than the Echo's patience.
        for status in (429, 400, 401):
            with self.assertRaises(HTTPError):
                self.brain(HTTPError(status), message(text("nu"))).reply("Salut")
            self.assertEqual(len(self.client.calls), 1)

    def test_a_cancelled_question_is_not_retried(self):
        def cancel_and_fail():
            brain.cancel()
            raise OSError("reset")

        brain = self.brain(cancel_and_fail, message(text("nu")))
        with self.assertRaises(OSError):
            brain.reply("Salut")
        self.assertEqual(len(self.client.calls), 1)

    def test_a_quick_question_leaves_time_for_a_slow_search(self):
        self.brain(message(text("a"))).reply("Știri")
        self.assertGreater(self.client.calls[0]["timeout"], 30)

    def test_keeps_listening_only_after_a_question(self):
        brain = self.brain(message(text("În ce oraș?")), message(text("Plouă.")))
        self.assertTrue(brain.reply("Cum e vremea?").listen)
        self.assertFalse(brain.reply("Cluj").listen)


class ToolLoopTests(BrainTestCase):
    def test_runs_the_tool_and_answers_with_its_result(self):
        asked = message(text("Aprind."), tool_use("lamp", {"action": "on"}), stop="tool_use")
        brain = self.brain(asked, message(text("Am aprins lumina.")))
        self.assertEqual(brain.reply("Aprinde lumina"), "Am aprins lumina.")
        self.assertEqual(self.ran, [("lamp", {"action": "on"})])
        self.assertEqual(self.sent()[-1], {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "lamp done", "is_error": False}]})

    def test_tool_failure_is_marked_as_an_error(self):
        brain = self.brain(message(tool_use("nope", {}), stop="tool_use"), message(text("Nu merge.")))
        brain.reply("ceva")
        self.assertTrue(self.sent()[-1]["content"][0]["is_error"])

    def test_news_answer_is_only_the_text_after_the_search(self):
        found = [text("Caut."), Block(type="server_tool_use", id="s1", name="web_search", input={}),
                 Block(type="web_search_tool_result", tool_use_id="s1", content=[]),
                 text("Potrivit Digi24, "), text("a nins la munte"), text(".")]
        self.assertEqual(self.brain(message(*found)).reply("Ce știri sunt?"), "Potrivit Digi24, a nins la munte.")

    def test_paused_search_is_resumed(self):
        pause = message(Block(type="server_tool_use", id="s1", name="web_search", input={}), stop="pause_turn")
        self.assertEqual(self.brain(pause, message(text("Gata."))).reply("Știri"), "Gata.")
        self.assertEqual([m["role"] for m in self.sent()], ["user", "assistant"])

    def test_endless_tool_use_is_cut_off(self):
        brain = self.brain(*(message(tool_use("lamp", {}), stop="tool_use") for _ in range(50)))
        self.assertTrue(brain.reply("buclă"))
        self.assertLess(len(self.client.calls), 10)


class ConfirmationTests(BrainTestCase):
    ASK = message(tool_use("power", {"action": "off"}), stop="tool_use")

    def results(self):
        return [b for b in self.sent()[-1]["content"] if b["type"] == "tool_result"]

    def test_the_program_asks_and_keeps_listening(self):
        reply = self.brain(self.ASK).reply("Oprește PC-ul")
        self.assertEqual(reply, "Închid calculatorul. Confirmi?")
        self.assertTrue(reply.listen)
        self.assertEqual(self.ran, [])
        self.assertEqual(len(self.client.calls), 1)          # the question costs no second call

    def test_yes_runs_exactly_the_action_that_was_asked(self):
        brain = self.brain(self.ASK, message(text("Se închide.")))
        brain.reply("Oprește PC-ul")
        self.now += 10
        self.assertEqual(brain.reply("Da."), "Se închide.")
        self.assertEqual(self.ran, [("power", {"action": "off"})])
        self.assertIn("power done", self.results()[0]["content"])
        self.assertEqual([m["role"] for m in self.sent()], ["user", "assistant", "user"])

    def test_no_or_anything_else_runs_nothing(self):
        for answer in ("Nu.", "Da, dar mai târziu", "Cât e ceasul?"):
            brain = self.brain(self.ASK, message(text("Bine.")), message(text("Bine.")))
            brain.reply("Oprește PC-ul")
            brain.reply(answer)
            self.assertIn("NOT DONE", self.results()[0]["content"])
            brain.reply("Da.")                               # too late: the offer is gone
            self.assertEqual(self.ran, [], answer)

    def test_late_yes_does_not_count(self):
        brain = self.brain(self.ASK, message(text("Bine.")))
        brain.reply("Oprește PC-ul")
        self.now += 5 * 60
        brain.reply("Da.")
        self.assertEqual(self.ran, [])

    def test_claude_asking_again_does_not_count_as_a_yes(self):
        brain = self.brain(message(tool_use("lamp", {}), stop="tool_use"), self.ASK)
        self.assertEqual(brain.reply("Lumina"), "Închid calculatorul. Confirmi?")
        self.assertEqual([name for name, _ in self.ran], ["lamp"])

    def test_actions_after_the_question_wait(self):
        both = message(tool_use("power", {}, "a"), tool_use("lamp", {}, "b"), stop="tool_use")
        brain = self.brain(both, message(text("ok")))
        brain.reply("Oprește tot")
        self.assertEqual(self.ran, [])
        brain.reply("Da")
        self.assertEqual([r["tool_use_id"] for r in self.results()], ["a", "b"])
        self.assertEqual([name for name, _ in self.ran], ["power"])

    def test_confirmed_action_is_not_repeated_when_the_network_fails(self):
        brain = self.brain(self.ASK, *OFFLINE, message(text("S-a făcut.")))
        brain.reply("Oprește PC-ul")
        with self.assertRaises(OSError):
            brain.reply("Da")
        brain.reply("Da")
        self.assertEqual(len(self.ran), 1)
        self.assertIn("power done", self.results()[0]["content"])

    def test_risky_tool_next_to_a_running_search_is_sent_back(self):
        search = Block(type="server_tool_use", id="s1", name="web_search", input={})
        brain = self.brain(message(search, tool_use("power", {}), stop="tool_use"), message(text("Bine.")))
        self.assertEqual(brain.reply("ceva"), "Bine.")
        self.assertTrue(self.results()[0]["is_error"])


class InterruptedTests(BrainTestCase):
    """What was really done must not be forgotten when the spoken answer never came."""

    def told(self):
        """What the last request says about earlier tool calls."""
        return [b["content"] for b in self.sent()[-1]["content"] if b["type"] == "tool_result"]

    def test_finished_action_is_remembered_after_an_interruption(self):
        def cancel_then_answer():
            brain.cancel()
            return message(text("Am aprins."))

        brain = self.brain(message(tool_use("lamp", {}), stop="tool_use"), cancel_then_answer, message(text("ok")))
        self.assertEqual(brain.reply("Aprinde lumina"), "")
        brain.reply("Stinge-o")
        self.assertEqual(self.told(), ["lamp done"])
        self.assertEqual([m["role"] for m in self.sent()], ["user", "assistant", "user"])

    def test_finished_action_is_remembered_after_a_network_failure(self):
        brain = self.brain(message(tool_use("lamp", {}), stop="tool_use"), *OFFLINE, message(text("ok")))
        with self.assertRaises(OSError):
            brain.reply("Aprinde lumina")
        brain.reply("Aprinde lumina")
        self.assertEqual(self.told(), ["lamp done"])

    def test_interruption_while_a_tool_runs(self):
        def run(**_):
            brain.cancel()
            return "aprinsă"

        self.toolbox = Toolbox([Tool("lamp", "Lamp.", {}, (), run)])
        both = message(tool_use("lamp", {}, "a"), tool_use("lamp", {}, "b"), stop="tool_use")
        brain = self.brain(both, message(text("ok")))
        self.assertEqual(brain.reply("Aprinde"), "")
        brain.reply("altceva")
        done, skipped = self.told()
        self.assertEqual(done, "aprinsă")
        self.assertIn("NOT DONE", skipped)

    def test_interruption_while_a_confirmed_action_runs(self):
        def run(**_):
            brain.cancel()
            return "oprit"

        self.toolbox = Toolbox([Tool("power", "Power.", {}, (), run, confirm=lambda: "Confirmi?")])
        brain = self.brain(message(tool_use("power", {}), stop="tool_use"), message(text("ok")))
        brain.reply("Oprește")
        self.assertEqual(brain.reply("Da"), "")
        brain.reply("altceva")
        self.assertEqual(self.told(), ["oprit"])

    def test_nothing_is_kept_while_a_search_is_still_open(self):
        # The API allows no user words between a search and its result.
        search = Block(type="server_tool_use", id="s1", name="web_search", input={})
        brain = self.brain(message(search, tool_use("lamp", {}), stop="tool_use"), *OFFLINE,
                           message(text("ok")))
        with self.assertRaises(OSError):
            brain.reply("ceva")
        brain.reply("altceva")
        self.assertEqual(len(self.sent()), 1)


class CancelTests(BrainTestCase):
    def test_cancelled_turn_runs_no_tool_and_is_forgotten(self):
        def cancel_then_ask():
            brain.cancel()
            return message(tool_use("lamp", {}), stop="tool_use")

        brain = self.brain(cancel_then_ask, message(text("ok")))
        self.assertEqual(brain.reply("Aprinde"), "")
        self.assertEqual(self.ran, [])
        brain.reply("altceva")
        self.assertEqual(len(self.sent()), 1)

    def test_stop_during_the_question_withdraws_it(self):
        brain = self.brain(ConfirmationTests.ASK, message(text("Bine.")))
        brain.reply("Oprește PC-ul")
        brain.cancel()
        brain.reply("Da")
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
