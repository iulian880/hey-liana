"""Offline tests for the assistant's tools: no network, no real PC or home action.

Run:  python3 test_tools.py            (from brain/)
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from home import home_tools
from pc import DEFAULT_APPS, load_apps, pc_tools
from tools import Tool, Toolbox, ToolError, is_yes, system_tls
from weather import weather_tool


class CertificateTests(unittest.TestCase):
    def test_the_system_checks_certificates_when_it_can(self):
        context = object()
        with mock.patch.dict(sys.modules, truststore=SimpleNamespace(SSLContext=lambda protocol: context)):
            self.assertIs(system_tls(), context)
        with mock.patch.dict(sys.modules, truststore=None):           # not installed
            self.assertIsNone(system_tls())


class YesTests(unittest.TestCase):
    def test_spoken_agreement(self):
        for text in ("Da.", "da, te rog", "Sigur!", "Confirm.", "ok", "Yes", "Da, confirm, mulțumesc."):
            self.assertTrue(is_yes(text), text)

    def test_anything_else_is_not_agreement(self):
        for text in ("Nu.", "nu, lasă", "stop", "", "Cât e ceasul?", "da, de fapt nu", "Anulează, da",
                     "Da, oprește-l.", "da, dar peste zece minute",
                     "da spune-mi te rog cum va fi vremea mâine la mare și la munte"):
            self.assertFalse(is_yes(text), text)


class ToolboxTests(unittest.TestCase):
    def setUp(self):
        self.ran: list[dict] = []

        def run(**args):
            self.ran.append(args)
            return "done"

        self.box = Toolbox([
            Tool("lamp", "Lamp.", {"action": {"type": "string", "enum": ["on", "off"]}}, ("action",), run),
            Tool("power", "Power.", {"action": {"type": "string", "enum": ["off"]}}, ("action",), run,
                 confirm=lambda **args: "The PC will shut down."),
            Tool("broken", "Broken.", {}, (), lambda: 1 / 0),
            Tool("refuses", "Refuses.", {}, (), self.refuse),
        ])

    @staticmethod
    def refuse():
        raise ToolError("lamp is unplugged")

    def test_specs_are_valid_tool_definitions(self):
        spec = self.box.specs[0]
        self.assertEqual(spec["name"], "lamp")
        self.assertEqual(spec["input_schema"]["required"], ["action"])
        self.assertFalse(spec["input_schema"]["additionalProperties"])

    def test_runs_a_harmless_tool_at_once(self):
        result = self.box.call("lamp", {"action": "on"})
        self.assertEqual((result.content, result.is_error, result.question), ("done", False, None))
        self.assertEqual(self.ran, [{"action": "on"}])

    def test_rejects_arguments_outside_the_schema(self):
        for args in ({"action": "explode"}, {}, {"action": "on", "extra": 1}, None, "on"):
            result = self.box.call("lamp", args)
            self.assertTrue(result.is_error, args)
        self.assertTrue(self.box.call("rm", {}).is_error)
        self.assertEqual(self.ran, [])

    def test_risky_tool_only_asks_until_confirmed(self):
        asked = self.box.call("power", {"action": "off"})
        self.assertIn("NOT DONE", asked.content)
        self.assertEqual(asked.question, "The PC will shut down.")
        self.assertEqual(self.ran, [])

        done = self.box.call("power", {"action": "off"}, confirmed=True)
        self.assertEqual((done.content, done.question), ("done", None))

    def test_failures_are_reported_to_claude_not_raised(self):
        with self.assertLogs("echo.tools", "ERROR"):
            self.assertTrue(self.box.call("broken", {}).is_error)
        refused = self.box.call("refuses", {})
        self.assertTrue(refused.is_error)
        self.assertIn("unplugged", refused.content)


BUCHAREST = {"results": [{"name": "București", "country": "România", "latitude": 44.43, "longitude": 26.1}]}
FORECAST = {
    "current": {"time": "2026-12-27T09:30", "temperature_2m": 4.1, "apparent_temperature": 1.4,
                "precipitation": 0.08, "weather_code": 61, "wind_speed_10m": 6.8},
    "daily": {"time": ["2026-12-27", "2026-12-28"], "weather_code": [61, 3],
              "temperature_2m_max": [5.6, 5.2], "temperature_2m_min": [3.4, 2.8],
              "precipitation_probability_max": [98, 18], "precipitation_sum": [3.9, 0.4],
              "wind_speed_10m_max": [7.8, 9.2]},
}


class WeatherTests(unittest.TestCase):
    def make(self, city=None, places=BUCHAREST):
        self.urls: list[str] = []

        def fetch(url, **_):
            self.urls.append(url)
            return places if "geocoding" in url else FORECAST

        return Toolbox([weather_tool(city, fetch=fetch)])

    def test_reports_now_and_the_next_days(self):
        result = self.make().call("weather", {"city": "București"})
        self.assertFalse(result.is_error, result.content)
        data = json.loads(result.content)
        self.assertEqual(data["place"], "București, România")
        self.assertEqual(data["now"]["temperature_c"], 4.1)
        self.assertEqual(data["now"]["sky"], "slight rain")
        self.assertEqual(data["days"][1], {"date": "2026-12-28", "sky": "overcast", "min_c": 2.8, "max_c": 5.2,
                                           "rain_chance_percent": 18, "precipitation_mm": 0.4, "wind_max_kmh": 9.2})
        self.assertIn("name=Bucure%C8%99ti", self.urls[0])

    def test_uses_the_home_city_by_default(self):
        self.assertFalse(self.make("Cluj-Napoca").call("weather", {}).is_error)
        self.assertIn("name=Cluj-Napoca", self.urls[0])

    def test_asks_for_a_city_when_none_is_known(self):
        result = self.make().call("weather", {})
        self.assertTrue(result.is_error)
        self.assertEqual(self.urls, [])

    def test_unknown_city(self):
        result = self.make(places={"generationtime_ms": 0.1}).call("weather", {"city": "Xqzzyw"})
        self.assertTrue(result.is_error)
        self.assertIn("Xqzzyw", result.content)


class FakePC:
    def __init__(self):
        self.log: list[tuple] = []

    def press(self, key, times=1):
        self.log.append(("press", key, times))

    def open(self, target):
        self.log.append(("open", target))

    def lock(self):
        self.log.append(("lock",))

    def sleep(self):
        self.log.append(("sleep",))

    def shutdown(self, *flags):
        self.log.append(("shutdown", *flags))


class FakeTimer:
    made: list["FakeTimer"] = []

    def __init__(self, delay, fn):
        self.delay, self.fn, self.state = delay, fn, "new"
        FakeTimer.made.append(self)

    def start(self):
        self.state = "started"

    def cancel(self):
        self.state = "cancelled"


class PCTests(unittest.TestCase):
    def setUp(self):
        FakeTimer.made = []
        self.pc = FakePC()
        self.box = Toolbox(pc_tools(self.pc, DEFAULT_APPS, timer=FakeTimer))

    def call(self, tool, /, **args):
        return self.box.call(tool, args)

    def confirmed(self, tool, /, **args):
        self.pc.log.clear()
        self.assertIsNotNone(self.box.call(tool, args).question, "expected a confirmation request")
        self.assertEqual(self.pc.log, [])
        return self.box.call(tool, args, confirmed=True)

    def test_media_keys(self):
        self.call("pc_media", action="play_pause")
        self.call("pc_media", action="next")
        self.assertEqual(self.pc.log, [("press", 0xB3, 1), ("press", 0xB0, 1)])

    def test_volume_steps_and_mute(self):
        self.call("pc_volume", action="up")
        self.call("pc_volume", action="mute")
        self.assertEqual(self.pc.log, [("press", 0xAF, 5), ("press", 0xAD, 1)])

    def test_volume_level_goes_to_zero_then_up(self):
        self.call("pc_volume", action="set", level=30)     # Windows moves 2% per key press
        self.assertEqual(self.pc.log, [("press", 0xAE, 50), ("press", 0xAF, 15)])

    def test_volume_level_is_checked(self):
        for level in (None, -1, 101, "loud", True):
            args = {} if level is None else {"level": level}
            self.assertTrue(self.call("pc_volume", action="set", **args).is_error, level)
        self.assertEqual(self.pc.log, [])

    def test_opens_only_listed_apps(self):
        self.assertFalse(self.call("pc_open", name="Spotify").is_error)
        self.assertTrue(self.call("pc_open", name="C:\\evil.exe").is_error)
        self.assertEqual(self.pc.log, [("open", "spotify:")])

    def test_search_text_cannot_leave_the_query(self):
        self.call("pc_search", site="youtube", query="Queen & Bowie #1")
        self.assertEqual(self.pc.log,
                         [("open", "https://www.youtube.com/results?search_query=Queen+%26+Bowie+%231")])

    def test_lock_is_immediate(self):
        self.call("pc_power", action="lock")
        self.assertEqual(self.pc.log, [("lock",)])

    def test_shutdown_and_restart_need_a_yes_and_leave_time_to_cancel(self):
        self.assertFalse(self.confirmed("pc_power", action="shutdown").is_error)
        self.assertEqual(self.pc.log, [("shutdown", "/s", "/t", "60")])
        self.confirmed("pc_power", action="restart")
        self.assertEqual(self.pc.log, [("shutdown", "/r", "/t", "60")])

    def test_power_off_question_warns_about_unsaved_work(self):
        # shutdown.exe closes programs by force whenever it is given a delay.
        for action in ("shutdown", "restart"):
            self.assertIn("nesalvat", self.call("pc_power", action=action).question or "", action)

    def test_sleep_needs_a_yes_and_waits_for_the_spoken_reply(self):
        self.confirmed("pc_power", action="sleep")
        self.assertEqual(self.pc.log, [])                  # still awake: the answer is being spoken
        timer = FakeTimer.made[0]
        self.assertEqual(timer.state, "started")
        timer.fn()
        self.assertEqual(self.pc.log, [("sleep",)])

    def test_cancel_stops_a_planned_sleep_or_shutdown(self):
        self.confirmed("pc_power", action="sleep")
        self.assertFalse(self.call("pc_power", action="cancel").is_error)
        self.assertEqual(FakeTimer.made[0].state, "cancelled")
        self.assertEqual(self.pc.log, [])                  # no shutdown was pending in Windows
        self.confirmed("pc_power", action="shutdown")
        self.call("pc_power", action="cancel")
        self.assertEqual(self.pc.log[-1], ("shutdown", "/a"))

    def test_sleep_asked_twice_is_cancelled_whole(self):
        self.confirmed("pc_power", action="sleep")
        self.confirmed("pc_power", action="sleep")
        self.call("pc_power", action="cancel")
        self.assertEqual([timer.state for timer in FakeTimer.made], ["cancelled", "cancelled"])

    def test_a_running_timer_is_mentioned_before_the_pc_goes_off(self):
        running = []
        self.box = Toolbox(pc_tools(self.pc, DEFAULT_APPS, timer=FakeTimer, timers=lambda: running))
        for action in ("sleep", "shutdown", "restart"):
            self.assertNotIn("ronometr", self.call("pc_power", action=action).question)
        running.append("paste")
        for action in ("sleep", "shutdown", "restart"):
            self.assertRegex(self.call("pc_power", action=action).question, r"Cronometrele .* Confirmi\?$")
        self.assertIsNone(self.call("pc_power", action="lock").question)

    def test_extra_apps_come_from_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "pc_apps.json")
            self.assertEqual(load_apps(path), DEFAULT_APPS)
            path.write_text(json.dumps({"Fotografii": "ms-photos:"}), encoding="utf-8")
            self.assertEqual(load_apps(path)["Fotografii"], "ms-photos:")
            self.assertIn("Spotify", load_apps(path))
            for bad in ("{", "[]", '{"x": 3}'):
                path.write_text(bad, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_apps(path)


STATES = [
    {"entity_id": "light.living", "state": "off", "attributes": {"friendly_name": "Lumina living"}},
    {"entity_id": "cover.garaj", "state": "closed",
     "attributes": {"friendly_name": "Garaj", "device_class": "garage"}},
    {"entity_id": "cover.jaluzele", "state": "open",
     "attributes": {"friendly_name": "Jaluzele", "device_class": "blind"}},
    {"entity_id": "climate.dormitor", "state": "heat",
     "attributes": {"friendly_name": "Dormitor", "current_temperature": 20.5, "temperature": 21}},
    {"entity_id": "sensor.temp", "state": "21.3",
     "attributes": {"friendly_name": "Temperatură hol", "device_class": "temperature", "unit_of_measurement": "°C"}},
    {"entity_id": "sensor.uptime", "state": "123", "attributes": {"friendly_name": "Uptime"}},
    {"entity_id": "lock.usa", "state": "locked", "attributes": {"friendly_name": "Ușa"}},
    {"entity_id": "scene.film", "state": "unknown",
     "attributes": {"friendly_name": "Film", "entity_id": ["light.living", "cover.jaluzele", "switch.priza"]}},
    {"entity_id": "scene.acasa", "state": "unknown",
     "attributes": {"friendly_name": "Am ajuns", "entity_id": ["light.living", "lock.usa"]}},
    {"entity_id": "scene.masina", "state": "unknown",
     "attributes": {"friendly_name": "Mașina", "entity_id": ["cover.garaj"]}},
    {"entity_id": "switch.priza", "state": "off", "attributes": {"friendly_name": "Priză ceas clock"}},
    {"entity_id": "switch.releu_1", "state": "off", "attributes": {"friendly_name": "Poarta mare"}},
    {"entity_id": "switch.releu_2", "state": "off", "attributes": {"friendly_name": "Releu porții"}},
    {"entity_id": "scene.plec", "state": "unknown",
     "attributes": {"friendly_name": "Plec", "entity_id": ["switch.releu_2"]}},
    {"entity_id": "light.dormitor", "state": "unavailable", "attributes": {"friendly_name": "Lumina dormitor"}},
]


class HomeTests(unittest.TestCase):
    def setUp(self):
        self.posts: list[tuple] = []

        def fetch(url, *, headers=None, body=None):
            assert headers == {"Authorization": "Bearer secret"}
            path = url.removeprefix("http://ha.local:8123/api/")
            if body is not None:
                self.posts.append((path, body))
                return []
            if path == "states":
                return STATES
            for state in STATES:
                if path == f"states/{state['entity_id']}":
                    return state
            raise ToolError("not found", status=404)

        self.box = Toolbox(home_tools("http://ha.local:8123/", "secret", fetch=fetch))

    def call(self, tool, /, **args):
        return self.box.call(tool, args)

    def test_lists_what_can_be_controlled_or_read(self):
        text = self.call("home_devices").content
        for part in ("light.living", "Lumina living", "off", "21.3 °C", "20.5"):
            self.assertIn(part, text)
        self.assertNotIn("sensor.uptime", text)
        self.assertNotIn("lock.usa", text)
        self.assertNotIn("secret", text)

    def test_turns_a_light_on_and_dims_it(self):
        self.call("home_control", entity_id="light.living", action="turn_on")
        self.call("home_control", entity_id="light.living", action="set_brightness", value=40)
        self.assertEqual(self.posts, [
            ("services/light/turn_on", {"entity_id": "light.living"}),
            ("services/light/turn_on", {"entity_id": "light.living", "brightness_pct": 40}),
        ])

    def test_thermostat_scene_and_blinds(self):
        self.call("home_control", entity_id="climate.dormitor", action="set_temperature", value=22.5)
        self.call("home_control", entity_id="scene.film", action="turn_on")
        self.call("home_control", entity_id="cover.jaluzele", action="open")
        self.assertEqual([p for p, _ in self.posts],
                         ["services/climate/set_temperature", "services/scene/turn_on", "services/cover/open_cover"])
        self.assertEqual(self.posts[0][1]["temperature"], 22.5)

    def test_opening_the_garage_needs_a_yes(self):
        asked = self.call("home_control", entity_id="cover.garaj", action="open")
        self.assertEqual(self.posts, [])
        self.assertIn("Garaj", asked.question or "")
        self.box.call("home_control", {"entity_id": "cover.garaj", "action": "open"}, confirmed=True)
        self.assertEqual(self.posts, [("services/cover/open_cover", {"entity_id": "cover.garaj"})])

    def test_gates_and_scenes_that_open_the_house_need_a_yes(self):
        for entity, name in (("switch.releu_1", "Poarta mare"), ("switch.releu_2", "Releu porții"),
                             ("scene.acasa", "Am ajuns"), ("scene.masina", "Mașina"), ("scene.plec", "Plec")):
            asked = self.call("home_control", entity_id=entity, action="turn_on")
            self.assertIn(name, asked.question or "", entity)
        self.assertIsNotNone(self.call("home_control", entity_id="switch.releu_1", action="toggle").question)
        self.assertEqual(self.posts, [])

    def test_ordinary_switches_and_scenes_do_not_ask(self):
        self.call("home_control", entity_id="switch.priza", action="turn_on")
        self.call("home_control", entity_id="switch.releu_1", action="turn_off")
        self.call("home_control", entity_id="scene.film", action="turn_on")
        self.assertEqual(len(self.posts), 3)

    def test_offline_device_is_an_error(self):
        # Home Assistant answers 200 and does nothing.
        result = self.call("home_control", entity_id="light.dormitor", action="turn_on")
        self.assertTrue(result.is_error)
        self.assertIn("offline", result.content)
        self.assertEqual(self.posts, [])

    def test_refuses_locks_unknown_devices_and_odd_ids(self):
        for entity in ("lock.usa", "light.nu_exista", "light.x/../../services", "shell_command.boom"):
            self.assertTrue(self.call("home_control", entity_id=entity, action="turn_on").is_error, entity)
        self.assertEqual(self.posts, [])

    def test_refuses_actions_and_values_that_do_not_fit(self):
        for args in (
            {"entity_id": "light.living", "action": "open"},
            {"entity_id": "light.living", "action": "set_brightness"},
            {"entity_id": "light.living", "action": "set_brightness", "value": 400},
            {"entity_id": "climate.dormitor", "action": "set_temperature", "value": 60},
        ):
            self.assertTrue(self.box.call("home_control", args).is_error, args)
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
