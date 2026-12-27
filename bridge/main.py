#!/usr/bin/env python3
"""Run the Echo voice bridge (ESPHome client: wake -> STT -> brain -> TTS).

Against the simulator, with no models and no paid calls:

    .venv/bin/python bridge/main.py --host 127.0.0.1 --psk <key> --stt stub --tts beep --brain fake

Settings can also come from the environment: ECHO_HOST, ECHO_PORT, ECHO_PSK,
ECHO_WAKE_WORD, STT_MODEL, STT_LANGUAGE, STT_BACKEND, TTS_VOICE, VAD_THRESHOLD. ``--brain claude`` makes a
paid Anthropic API call per turn; its own settings (HOME_CITY, HA_URL, HA_TOKEN, APP_PORT) are in ``brain/assistant.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Callable, NamedTuple, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # allow `python bridge/main.py` from the project root

import adapters  # noqa: E402
from echo_clock import EchoClock  # noqa: E402
from echo_speaker import EchoSpeaker  # noqa: E402
from esphome_bridge import run  # noqa: E402
from get_model import model_path  # noqa: E402
from vad import Endpointer  # noqa: E402

log = logging.getLogger("echo.main")


class Mind(NamedTuple):
    """What the bridge needs from a brain."""

    reply: Callable[[str], str]
    cancel: Callable[[], None] = lambda: None
    on_turn: Callable[[bool], None] = lambda active: None


def build_brain(kind: str, speaker: Optional[EchoSpeaker] = None, clock: Optional[EchoClock] = None, host: str = "") -> Mind:
    if kind == "fake":
        return Mind(lambda text: f"Am auzit: {text}.")
    if kind == "claude":
        sys.path.insert(0, str(HERE.parent / "brain"))
        import assistant  # lazy: no SDK import unless asked

        built = assistant.build(os.environ, speaker, clock, host)
        return Mind(built.reply, built.cancel, built.on_turn)
    raise SystemExit(f"unknown brain: {kind}")


def build_stt(args: argparse.Namespace):
    if args.stt == "stub":
        return adapters.StubSTT(args.stub_text)
    if args.stt == "local":
        if not args.stt_model.exists():
            raise SystemExit(f"model not found: {args.stt_model}\nrun: python bridge/get_model.py")
        stt = adapters.LocalSTT(args.stt_model, args.stt_language, backend=args.stt_backend)
        stt.load()
        return stt
    raise SystemExit(f"unknown stt: {args.stt}")


def build_tts(args: argparse.Namespace):
    if args.tts == "beep":
        tts = adapters.beep_tts
    elif args.tts == "say":
        tts = adapters.say_tts(args.say_voice)
    elif args.tts == "piper":
        if not args.tts_voice.exists():
            raise SystemExit(f"voice not found: {args.tts_voice}\nrun: python bridge/get_model.py liana")
        tts = adapters.piper_voice(args.tts_voice)
    else:
        raise SystemExit(f"unknown tts: {args.tts}")
    if args.save_tts:
        tts = adapters.saving_tts(tts, args.save_tts)
    return tts


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Echo voice bridge (ESPHome native API client)")
    p.add_argument("--host", default=os.environ.get("ECHO_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("ECHO_PORT", "6053")))
    p.add_argument("--psk", default=os.environ.get("ECHO_PSK"),
                   help="base64 key from `echolocal key show`; a real Echo always needs one")
    p.add_argument("--wake-word", default=os.environ.get("ECHO_WAKE_WORD", "hey_liana"),
                   help="id of a wake word on the device, or '' to leave it as it is")
    p.add_argument("--stt", choices=["stub", "local"], default="stub",
                   help="'local' = speech model on this computer (bridge/get_model.py downloads it)")
    p.add_argument("--stt-model", type=Path, default=Path(os.environ.get("STT_MODEL") or model_path()),
                   help="GGUF file for transcribe.cpp")
    p.add_argument("--stt-language", default=os.environ.get("STT_LANGUAGE", "ro"),
                   help="language code, or 'auto' to let the model decide")
    p.add_argument("--stt-backend", default=os.environ.get("STT_BACKEND", "auto"),
                   help="auto, vulkan (AMD), metal, cuda or cpu")
    p.add_argument("--stub-text", default="cât e ceasul", help="what the stub STT 'hears'")
    p.add_argument("--tts", choices=["beep", "say", "piper"], default="beep",
                   help="'piper' = downloaded voice, on any computer; 'say' = macOS built-in voice (no download)")
    p.add_argument("--tts-voice", type=Path, default=Path(os.environ.get("TTS_VOICE") or model_path("liana")),
                   help="Piper voice file (.onnx, with its .onnx.json next to it)")
    p.add_argument("--say-voice", default=os.environ.get("SAY_VOICE", "Ioana"))
    p.add_argument("--save-tts", type=Path, help="also save each spoken reply as a WAV in this folder")
    p.add_argument("--brain", choices=["fake", "claude"], default="fake",
                   help="'claude' makes a paid Anthropic API call per turn")
    p.add_argument("--vad-threshold", type=float, default=float(os.environ.get("VAD_THRESHOLD", "500")),
                   help="RMS level that counts as speech")
    p.add_argument("--once", action="store_true", help="exit when the device disconnects (no reconnect)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


async def amain(args: argparse.Namespace) -> None:
    speaker, clock = EchoSpeaker(), EchoClock()
    stt, tts, mind = build_stt(args), build_tts(args), build_brain(args.brain, speaker, clock, args.host)
    while True:
        try:
            await run(args.host, port=args.port, noise_psk=args.psk, stt=stt, brain=mind.reply, tts=tts,
                      cancel_brain=mind.cancel, on_turn=mind.on_turn, parts=[speaker, clock], wake_word=args.wake_word,
                      endpointer=Endpointer(threshold=args.vad_threshold))
        except Exception as exc:
            if args.once:
                raise
            log.error("bridge stopped: %s", exc)
        if args.once:
            return
        log.info("reconnecting in 3 s")
        await asyncio.sleep(3)


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if not args.verbose:
        logging.getLogger("aioesphomeapi").setLevel(logging.WARNING)
    if args.brain == "claude":
        log.warning("brain=claude: every turn is a paid Anthropic API call")
    try:
        asyncio.run(amain(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
