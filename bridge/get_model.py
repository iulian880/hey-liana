#!/usr/bin/env python3
"""Download a speech model, pinned to one revision and SHA-256.

    python bridge/get_model.py             # speech to text, the default model (828 MB)
    python bridge/get_model.py liana       # the Romanian voice for Piper (114 MB; free for personal use only)
    python bridge/get_model.py mihai       # the voice before it (63 MB)
    python bridge/get_model.py canary      # speech to text, the runner-up, to compare (1.1 GB)

Romanian word error rate on FLEURS, all measured by transcribe.cpp with the
same harness (Q8_0): GigaAM Multilingual v2 4.2 %, Canary 1B v2 6.9 %,
Whisper large-v3 9.2 %, Whisper large-v3-turbo 10.9 %.
"""

from __future__ import annotations

import argparse
import hashlib
import ssl
import urllib.request
from pathlib import Path
from typing import Any, NamedTuple

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
CHUNK = 1 << 20


class Model(NamedTuple):
    filename: str
    url: str
    sha256: str
    size: int


def _hf(repo: str, revision: str, path: str, sha256: str, size: int) -> Model:
    return Model(path.rpartition("/")[2], f"https://huggingface.co/{repo}/resolve/{revision}/{path}", sha256, size)


_PIPER = ("rhasspy/piper-voices", "6992629d6fdfcf57cbf19cae34e747a532a390f6")

_LIANA = ("eduardem/piper-liana-romanian", "acfc14ae87bb4c124947f0cb7ee0023ffceb0005")    # CC BY-NC 4.0


# name -> its files, the model itself first
MODELS: dict[str, tuple[Model, ...]] = {
    "gigaam": (_hf(
        "handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf",
        "900498822f139362454a97a487a9e9778ca57b01",
        "gigaam-multilingual-v2-e2e-rnnt-Q8_0.gguf",
        "7918692c4479aef98a73df426df7d0487919676880f5ce667d8c484413cfaf03",
        827_548_800,
    ),),
    "canary": (_hf(
        "handy-computer/canary-1b-v2-gguf",
        "692af661b140183b60e44f55ad03c59e1e77d078",
        "canary-1b-v2-Q8_0.gguf",
        "224f83d1bc487b3303b495a7d6874912fdece93de19d1a04b550829c30a5d289",
        1_144_290_016,
    ),),
    "liana": (
        _hf(*_LIANA, "voices/liana-high/ro_RO-liana-high.onnx",
            "d8837c0920785d883b584af5af64abac5f528a9914b02f549698786355eada26", 114_204_023),
        _hf(*_LIANA, "voices/liana-high/ro_RO-liana-high.onnx.json",
            "bb70ba2e0181a3d98050020ea3531a279f96afd72cc86d571cf5de0920383f46", 4_855),
    ),
    "mihai": (
        _hf(*_PIPER, "ro/ro_RO/mihai/medium/ro_RO-mihai-medium.onnx",
            "ac9e1be65c059279c53500f11e8c276657c7e48a2d33b733add35dbe75748e29", 63_221_984),
        _hf(*_PIPER, "ro/ro_RO/mihai/medium/ro_RO-mihai-medium.onnx.json",
            "676076b40563fd494fca394265b0a90f9a984f2949b89ed3c83447917b3e8f3a", 6_164),
    ),
}
DEFAULT = "gigaam"


def model_path(name: str = DEFAULT, directory: Path = MODELS_DIR) -> Path:
    return directory / MODELS[name][0].filename


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _system_tls() -> Any:
    """Python on Windows knows only the root certificates Windows has already needed; Windows can fetch the rest."""
    try:
        import truststore
    except ImportError:
        return None                                      # Python's own check
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def fetch(model: Model, directory: Path = MODELS_DIR) -> Path:
    """Return the verified model file, downloading it if needed."""
    path = directory / model.filename
    if path.exists() and path.stat().st_size == model.size and _sha256(path) == model.sha256:
        print(f"already here: {path}")
        return path

    directory.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    digest, done, shown = hashlib.sha256(), 0, -1
    try:
        with urllib.request.urlopen(model.url, timeout=60, context=_system_tls()) as response, part.open("wb") as out:
            while block := response.read(CHUNK):
                out.write(block)
                digest.update(block)
                done += len(block)
                percent = done * 100 // model.size
                if percent // 10 != shown:
                    shown = percent // 10
                    print(f"{percent:3d} %  {done / 1e6:.0f} / {model.size / 1e6:.0f} MB", flush=True)
        if done < model.size:
            raise ConnectionError(f"the connection closed after {done} of {model.size} bytes; start again")
        if digest.hexdigest() != model.sha256:
            raise ValueError(f"checksum mismatch for {model.filename}: the file was not kept")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    print(f"saved: {path}")
    return path


def main() -> None:
    p = argparse.ArgumentParser(description="Download a speech model")
    p.add_argument("name", nargs="?", choices=sorted(MODELS), default=DEFAULT)
    for model in MODELS[p.parse_args().name]:
        fetch(model)


if __name__ == "__main__":
    main()
