"""Builds the archive for the PC: the code and its tests, never a secret, a model or anything built here.

    python windows/make_package.py [where.zip]
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = "echo-dot-assist"
FILES = ("INSTALEAZA.cmd", "CONECTEAZA-YOUTUBE.cmd", "requirements.txt", "README.md", "LICENSE", "THIRD_PARTY.md", "docs/*.md",       # nothing else: PORNESTE.cmd agrees to paid questions, for this PC only
         "app/*", "brain/*.py", "bridge/*.py", "windows/*.py",
         "bridge/fixtures/*.wav", "bridge/fixtures/stt/*.wav", "bridge/fixtures/stt/phrases.tsv")


def build(path: Path) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for pattern in FILES:
            found = sorted(ROOT.glob(pattern))
            if not found:
                raise SystemExit(f"nothing matches {pattern}")
            for file in found:
                archive.write(file, f"{FOLDER}/{file.relative_to(ROOT).as_posix()}")
    return path


if __name__ == "__main__":
    made = build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / f"{FOLDER}-pc.zip")
    print(f"{made}: {made.stat().st_size / 1e6:.1f} MB")
