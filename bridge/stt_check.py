#!/usr/bin/env python3
"""Check the local speech-to-text model on this computer: device, speed, accuracy.

    python bridge/stt_check.py                    # best device (GPU if usable)
    python bridge/stt_check.py --backend vulkan   # insist on the GPU (AMD / Windows)
    python bridge/stt_check.py --backend cpu      # to compare

The phrases are spoken by a synthetic voice, so this proves the installation
works; it does not measure accuracy on real speech across a room.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from get_model import model_path  # noqa: E402

PHRASES = HERE / "fixtures" / "stt" / "phrases.tsv"
MAX_WORD_ERROR_RATE = 0.20


def words(text: str) -> list[str]:
    """Lower-case words; punctuation dropped, old cedilla letters unified."""
    text = unicodedata.normalize("NFC", text).lower().translate(str.maketrans("şţ", "șț"))
    return re.findall(r"\w+", text)


def word_errors(expected: str, heard: str) -> int:
    """Word-level edit distance (substitutions + insertions + deletions)."""
    want, got = words(expected), words(heard)
    row = list(range(len(got) + 1))
    for i, w in enumerate(want, 1):
        previous, row[0] = row[0], i
        for j, g in enumerate(got, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (w != g))
    return row[-1]


def read_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise SystemExit(f"{path}: expected 16 kHz mono 16-bit")
        return w.readframes(w.getnframes())


def main() -> int:
    p = argparse.ArgumentParser(description="Check the local STT model on this computer")
    p.add_argument("--model", type=Path, default=model_path())
    p.add_argument("--backend", default="auto", help="auto, vulkan, metal, cuda or cpu")
    p.add_argument("--language", default="ro")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page

    from adapters import LocalSTT

    stt = LocalSTT(args.model, args.language, backend=args.backend)
    started = time.perf_counter()
    stt.load()
    print(f"device: {stt.device}   (loaded and warmed up in {time.perf_counter() - started:.1f} s)")

    errors = total = 0
    latencies = []
    for line in PHRASES.read_text(encoding="utf-8").splitlines():
        name, expected = line.split("\t")
        pcm = read_wav(PHRASES.parent / name)
        stt.reset()
        stt.feed(pcm)
        started = time.perf_counter()
        heard = stt.finish()
        latencies.append(time.perf_counter() - started)
        wrong = word_errors(expected, heard)
        errors, total = errors + wrong, total + len(words(expected))
        print(f"{'ok  ' if not wrong else f'{wrong} err'} {len(pcm) / 32000:4.1f} s audio "
              f"in {latencies[-1] * 1000:5.0f} ms   {heard}" + (f"   [expected: {expected}]" if wrong else ""))

    latencies.sort()
    rate = errors / total
    print(f"word errors: {errors}/{total} ({rate:.0%})   "
          f"median {latencies[len(latencies) // 2] * 1000:.0f} ms, slowest {latencies[-1] * 1000:.0f} ms")
    passed = rate <= MAX_WORD_ERROR_RATE
    print("PASS" if passed else f"FAIL: more than {MAX_WORD_ERROR_RATE:.0%} of the words are wrong")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
