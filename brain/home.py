"""Home control through Home Assistant's REST API.

Only the domains and actions listed here can be used. Locks and alarms are left
out on purpose. Opening a door, a gate or the garage asks first, also through a scene
or a switch; a switch is recognised as a door only by its name.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

from tools import Tool, ToolError, fetch_json, fold

ON_OFF = {"turn_on": "turn_on", "turn_off": "turn_off", "toggle": "toggle"}
# domain -> {our action: Home Assistant service}
ACTIONS: dict[str, dict[str, str]] = {
    "light": {**ON_OFF, "set_brightness": "turn_on"},
    "switch": ON_OFF,
    "fan": ON_OFF,
    "cover": {"open": "open_cover", "close": "close_cover", "stop": "stop_cover"},
    "climate": {"turn_on": "turn_on", "turn_off": "turn_off", "set_temperature": "set_temperature"},
    "media_player": {"turn_on": "turn_on", "turn_off": "turn_off", "play": "media_play", "pause": "media_pause",
                     "set_volume": "volume_set"},
    "scene": {"turn_on": "turn_on"},
}
# action -> (service field, lowest, highest, divide by)
VALUES = {
    "set_brightness": ("brightness_pct", 1, 100, 1),
    "set_temperature": ("temperature", 5, 30, 1),
    "set_volume": ("volume_level", 0, 100, 100),
}
READ_ONLY_SENSORS = ("temperature", "humidity")
WINDOW_COVERS = ("blind", "curtain", "shade", "shutter", "awning")   # any other cover may be a door
DOOR_WORDS = ("poart", "porti", "garaj", "usa", "usi", "yala", "interfon", "bariera", "gate", "garage", "door", "lock")
MAX_LISTED = 150


def home_tools(url: str, token: str, *, fetch: Callable[..., Any] = fetch_json) -> list[Tool]:
    base = url.rstrip("/") + "/api/"
    headers = {"Authorization": f"Bearer {token}"}

    def find(entity_id: str, action: str) -> dict:
        """The device's current state, after checking that the action suits it."""
        domain = entity_id.partition(".")[0]
        if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", entity_id) or domain not in ACTIONS:
            raise ToolError(f"{entity_id} cannot be controlled; use an id from home_devices")
        if action not in ACTIONS[domain]:
            raise ToolError(f"{domain} only supports: {', '.join(ACTIONS[domain])}")
        # HA accepts commands for unknown and offline devices, and does nothing.
        state = look_up(entity_id)
        if state is None:
            raise ToolError(f"{entity_id} does not exist; use an id from home_devices")
        if state.get("state") == "unavailable":
            raise ToolError(f"{_name(state)} is offline")
        return state

    def look_up(entity_id: str) -> Optional[dict]:
        try:
            return fetch(f"{base}states/{entity_id}", headers=headers)
        except ToolError as exc:
            if exc.status == 404:
                return None
            raise

    def opens_the_house(entity_id: str) -> bool:
        """Could turning this on, or opening it, let someone in?"""
        domain = entity_id.partition(".")[0]
        if domain in ("lock", "alarm_control_panel"):
            return True
        if domain not in ("cover", "switch", "scene"):
            return False
        state = look_up(entity_id) or {"entity_id": entity_id}
        attrs = state.get("attributes", {})
        if domain == "cover":
            return attrs.get("device_class") not in WINDOW_COVERS
        words = re.findall(r"[a-z0-9]+", fold(f"{entity_id} {_name(state)}"))
        members = attrs.get("entity_id", []) if domain == "scene" else []
        return any(word.startswith(DOOR_WORDS) for word in words) \
            or any(opens_the_house(member) for member in members if not member.startswith("scene."))

    def devices() -> str:
        lines = [line for state in fetch(f"{base}states", headers=headers) if (line := _describe(state))]
        if not lines:
            return "Home Assistant has no devices this assistant can use."
        more = [f"(and {len(lines) - MAX_LISTED} more)"] if len(lines) > MAX_LISTED else []
        return "\n".join(["id | name | state", *lines[:MAX_LISTED], *more])

    def control(entity_id: str, action: str, value: Optional[float] = None) -> str:
        state = find(entity_id, action)
        body: dict[str, Any] = {"entity_id": entity_id}
        if action in VALUES:
            field, low, high, divide = VALUES[action]
            if value is None or not low <= value <= high:
                raise ToolError(f"{action} needs a value between {low} and {high}")
            body[field] = value / divide if divide != 1 else value
        domain = entity_id.partition(".")[0]
        fetch(f"{base}services/{domain}/{ACTIONS[domain][action]}", headers=headers, body=body)
        return f"Home Assistant accepted {action} for {_name(state)}."

    def confirm(entity_id: str, action: str, value: Optional[float] = None) -> Optional[str]:
        if action not in ("open", "turn_on", "toggle") or not opens_the_house(entity_id):
            return None
        state = find(entity_id, action)
        return f"{'Deschid' if action == 'open' else 'Pornesc'} {_name(state)}. Confirmi?"

    actions = sorted({action for domain in ACTIONS.values() for action in domain})
    return [
        Tool("home_devices", "List the home devices with their ids and current states, including temperature and "
             "humidity sensors. Call it before home_control unless the id is already known.", {}, (), devices),
        Tool("home_control", "Control one home device through Home Assistant.",
             {"entity_id": {"type": "string", "maxLength": 200, "description": "Exact id from home_devices."},
              "action": {"type": "string", "enum": actions},
              "value": {"type": "number", "description": "Percent for set_brightness and set_volume, "
                                                         "degrees Celsius for set_temperature."}},
             ("entity_id", "action"), control, confirm),
    ]


def _name(state: dict) -> str:
    return state.get("attributes", {}).get("friendly_name") or state["entity_id"]


def _describe(state: dict) -> Optional[str]:
    entity_id, attrs = state["entity_id"], state.get("attributes", {})
    domain, value = entity_id.partition(".")[0], str(state.get("state"))
    if domain == "sensor":
        if attrs.get("device_class") not in READ_ONLY_SENSORS:
            return None
        value = f"{value} {attrs.get('unit_of_measurement', '')}".strip()
    elif domain not in ACTIONS:
        return None
    if domain == "climate":
        value += f", now {attrs.get('current_temperature')} °C, set to {attrs.get('temperature')} °C"
    return f"{entity_id} | {_name(state)} | {value}"
