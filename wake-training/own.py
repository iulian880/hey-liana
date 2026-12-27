"""Ordinary sentences and other names in the voice of the assistant: own.py PART OF"""
import json, random, re, sys, wave
from pathlib import Path
import numpy as np
sys.path.insert(0, "../bridge")
import adapters
from piper_tts import SynthesisConfig
part, of = int(sys.argv[1]), int(sys.argv[2]); rnd = random.Random(9)
text = " ".join(Path(p).read_text(encoding="utf-8") for p in ("../docs/MANUAL.ro.md", "../bridge/fixtures/stt/phrases.tsv", "../app/index.html"))
long = [s.strip(" -*#>|") for s in re.split(r"[.!?\n|:]", re.sub(r"<[^>]+>|`[^`]*`|\*|https?\S+|\[|\]", " ", text))]
long = [s for s in dict.fromkeys(long) if 20 < len(s) < 110 and re.search(r"[ăâîșț]", s)]; rnd.shuffle(long)
names = "Ana Diana Ioana Iuliana Mariana Ileana Adriana Lia Lina Elena Oana Bianca Luana Liliana Eliana Andreea Maria Cristiana Tatiana Daniela".split()
short = [f"{a}{b}" for a in ("Hei, ", "Bună, ", "Hai, ", "") for n in names for b in (n + "!", n + ".")] + ["Hei!", "Hei, ce faci?", "Hei, la masă!", "Bună dimineața!", "Hei, mama!", "Hei, tu!", "Liana.", "Sunt Liana.", "Liana a venit acasă.", "Vorbește cu Liana.", "I-am spus Lianei.", "O liană verde.", "Banana.", "Hei, lasă-mă!", "Hei, ia uite!", "Hei, vino aici!"] * 6
jobs = [(s, "gen/no") for s in short + short] + [(s + ".", "sounds/ro16_own") for s in long[:900]]
v = adapters.load_piper("voices/ro_RO-liana-high.onnx"); Path("sounds/ro16_own").mkdir(exist_ok=True)
for i, (s, where) in enumerate(jobs):
    if i % of != part: continue
    x = np.concatenate([c.audio_float_array for c in v.synthesize(s, SynthesisConfig(length_scale=rnd.uniform(.8, 1.25), noise_scale=rnd.uniform(.5, .85), noise_w_scale=rnd.uniform(.5, .95)))])
    if where == "gen/no": x = x[: int(2.6 * 22050)]
    with wave.open(f"{where}/own_{i}.wav", "wb") as f: f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes((np.clip(adapters.resample(x * .7, 22050), -1, 1) * 32767).astype("<i2").tobytes())
print(part, len(short) * 2, len(long[:900]))
