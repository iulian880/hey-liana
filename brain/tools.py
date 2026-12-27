"""What every assistant tool shares: definition, argument checks, spoken confirmation.

A risky tool never runs on Claude's word alone. Its ``confirm`` returns a sentence
that the *program* speaks to the user, and only the brain, after hearing a plain
yes, calls it again with ``confirmed=True``. Text from a web page or a misheard
sentence can therefore ask for a shutdown, but cannot perform one.
"""
from __future__ import annotations

import json
import logging
import re
import ssl
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

log = logging.getLogger("echo.tools")

_YES = frozenset("da sigur desigur confirm confirma ok okay exact corect yes yeah".split())
_POLITE = frozenset("te rog multumesc mersi liana jarvis hey hei please thanks".split())


def fold(text: str) -> str:
    """Lower case without diacritics, for comparing spoken or typed text."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def is_yes(text: str) -> bool:
    """True only for a plain yes. Any other word ("da, dar mai târziu") is not one."""
    words = set(re.findall(r"\w+", fold(text)))
    return bool(words & _YES) and words <= _YES | _POLITE


class ToolError(Exception):
    """A tool could not do its job; the message is shown to Claude."""

    def __init__(self, message: str, *, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: dict[str, dict]                              # JSON Schema properties
    required: tuple[str, ...]
    run: Callable[..., str]
    confirm: Optional[Callable[..., Optional[str]]] = None  # question to speak, or None if safe


@dataclass(frozen=True)
class Result:
    content: str
    is_error: bool = False
    question: Optional[str] = None                       # set when the user must agree first


class Toolbox:
    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools = {tool.name: tool for tool in tools}

    @property
    def specs(self) -> list[dict]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": {
                    "type": "object",
                    "properties": tool.params,
                    "required": list(tool.required),
                    "additionalProperties": False,
                },
            }
            for tool in self._tools.values()
        ]

    def call(self, name: str, args: Any, *, confirmed: bool = False) -> Result:
        try:
            tool = self._tools.get(name)
            if tool is None:
                raise ToolError(f"unknown tool: {name}")
            _check(tool, args)
            question = None if confirmed or tool.confirm is None else tool.confirm(**args)
            if question:
                log.info("%s waits for a yes", name)
                return Result(f"NOT DONE. The user is now being asked aloud: {question}", question=question)
            log.info("%s runs", name)
            return Result(tool.run(**args))
        except ToolError as exc:
            log.info("%s refused: %s", name, exc)
            return Result(f"Error: {exc}", is_error=True)
        except Exception as exc:                         # a bug in a tool must not end the turn
            log.exception("%s failed", name)
            return Result(f"Error: {name} failed ({type(exc).__name__})", is_error=True)


_TYPES: dict[str, tuple[type, ...]] = {"string": (str,), "integer": (int,), "number": (int, float)}


def _check(tool: Tool, args: Any) -> None:
    """Validate against the subset of JSON Schema our tools use."""
    if not isinstance(args, dict):
        raise ToolError("arguments must be an object")
    if missing := [key for key in tool.required if key not in args]:
        raise ToolError(f"missing: {', '.join(missing)}")
    for key, value in args.items():
        rule = tool.params.get(key)
        if rule is None:
            raise ToolError(f"unknown argument: {key}")
        if isinstance(value, bool) or not isinstance(value, _TYPES[rule["type"]]):
            raise ToolError(f"{key} must be a {rule['type']}")
        if "enum" in rule and value not in rule["enum"]:
            raise ToolError(f"{key} must be one of: {', '.join(rule['enum'])}")
        if "maxLength" in rule and len(value) > rule["maxLength"]:
            raise ToolError(f"{key} is longer than {rule['maxLength']} characters")
        if not rule.get("minimum", value) <= value <= rule.get("maximum", value):
            raise ToolError(f"{key} must be between {rule['minimum']} and {rule['maximum']}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would repeat our Authorization header to wherever a redirect points."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def system_tls() -> Any:
    """Python on Windows knows only the root certificates Windows has already needed; Windows can fetch the rest."""
    try:
        import truststore
    except ImportError:
        return None                                      # Python's own check
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


_opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=system_tls()))


def fetch_json(url: str, *, headers: Optional[dict] = None, body: Any = None, timeout: float = 10) -> Any:
    """GET, or POST when ``body`` is given, and decode the JSON answer."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with _opener.open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise ToolError(f"the service answered HTTP {exc.code}", status=exc.code) from exc
    except (OSError, ValueError) as exc:                 # no network, timeout, not JSON
        raise ToolError(f"the service cannot be reached ({type(exc).__name__})") from exc
