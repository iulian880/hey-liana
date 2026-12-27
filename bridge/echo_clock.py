"""The Echo's own alarms and timers, for code on any thread. The bridge attaches it to each new connection.

The alarms are services of the device: we call ``alarm_set``, it answers with the alarm. The timers are
events of the voice protocol: we tell what runs, and the Echo shows it and rings at the end.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
from typing import Any, Callable, NamedTuple, Optional, Sequence

log = logging.getLogger("echo.clock.link")

ANSWER_WITHIN_S = 8


class _Link(NamedTuple):
    client: Any
    loop: asyncio.AbstractEventLoop
    services: dict[str, Any]


class EchoClock:
    def __init__(self) -> None:
        self.on_back: Callable[[], None] = lambda: None          # connected again; called in the bridge's event loop
        self.on_gone: Callable[[], None] = lambda: None          # the connection was lost; the same
        self._link: Optional[_Link] = None

    # --- the bridge, in its event loop -------------------------------------
    def attach(self, client: Any, entities: Sequence[Any], services: Sequence[Any]) -> None:
        self._link = _Link(client, asyncio.get_running_loop(), {service.name: service for service in services})
        if "alarm_set" not in self._link.services:
            log.warning("the device has no alarms")
        self._tell(self.on_back)

    def detach(self) -> None:
        if self._link:
            self._link = None
            self._tell(self.on_gone)

    @staticmethod
    def _tell(listener: Callable[[], None]) -> None:
        try:
            listener()
        except Exception:
            log.exception("the timers did not follow the connection")

    @property
    def connected(self) -> bool:
        return self._link is not None

    # --- any other thread ---------------------------------------------------
    def alarm(self, service: str, **args: Any) -> dict:
        """Call a service of the device and wait for its answer. Never from the event loop."""
        from aioesphomeapi import APIConnectionError  # lazy

        link = self._linked()
        if service not in link.services:
            raise ConnectionError(f"this Echo has no {service}")
        asked = asyncio.run_coroutine_threadsafe(
            link.client.execute_service(link.services[service], args, return_response=True, timeout=ANSWER_WITHIN_S), link.loop)
        try:
            answer = asked.result(ANSWER_WITHIN_S + 2)
        except (APIConnectionError, asyncio.TimeoutError, concurrent.futures.TimeoutError) as exc:
            raise ConnectionError("the Echo does not answer") from exc
        if not answer.success:
            raise ConnectionError(answer.error_message or "the Echo refused")
        return json.loads(answer.response_data) if answer.response_data else {}

    def timer(self, event: str, id: str, name: str, total: int, left: int) -> None:
        """``event`` is started, cancelled or finished. Waits for nothing."""
        from aioesphomeapi import VoiceAssistantTimerEventType  # lazy

        link = self._linked()
        kind = VoiceAssistantTimerEventType[f"VOICE_ASSISTANT_TIMER_{event.upper()}"]
        link.loop.call_soon_threadsafe(
            link.client.send_voice_assistant_timer_event, kind, id, name, total, left, event == "started")

    def _linked(self) -> _Link:
        if not self._link:
            raise ConnectionError("the Echo is not connected")
        return self._link
