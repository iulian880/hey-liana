"""Makes many people say a phrase:  say.py OUT COUNT SEED yes|no"""
import json, random, re, sys, wave
from pathlib import Path
import numpy as np, onnxruntime as ort
from piper import PiperVoice, SynthesisConfig

out, count, seed, wanted = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] == "yes"
out.mkdir(parents=True, exist_ok=True); rnd = random.Random(seed); np.random.seed(seed)
HEY = ["hˈeɪ", "hˈeɪ", "heɪ", "hˈɛɪ", "hˈej"]
YES = [f"{h}{gap}{l}" for h in HEY for gap in (" ", " ", ", ") for l in ("liˈɑːnə", "liˈɑːnə", "liˈanɐ", "liˈɑːnɐ", "liˈɑːnɑː", "liˈana", "liˈaːna")]
NATIVE = {"liana": ["Hei, Liana", "Hei, Liana", "Hei Liana", "Hey Liana", "Hei, Liana, te rog"[:10]]}
H = "hˈeɪ"
NO = [f"{H} ˈana", f"{H} diˈana", f"{H} lˈia", f"{H} lˈina", f"{H} ioˈana", f"{H} mariˈana", f"{H} iliˈan", f"{H} iuliˈana", f"{H} ileˈana", f"{H} dʒˈarvis",
      f"{H} luˈana", f"{H} liliˈana", f"{H} leˈo", f"{H} lˈa mˈasa", f"{H} tˈu", H, "liˈana", "liˈana", "liˈana vˈine", "kˈu liˈana", "lˈa liˈana", "e liˈana", "iliˈana", "diˈana",
      "ileˈana", "iuliˈana", "liliˈana", "mariˈana", "banˈana", "hˈai lˈa ˈana", "hˈai liˈana", "ˈe lˈina", f"{H} sˈiri", f"{H} mˈama", f"{H} banˈana", f"{H} aliˈna", f"{H} adriˈana", f"{H} leˈa"]
paths = sorted(Path("voices").glob("*.onnx")); weight = {"libritts": 9, "vctk": 3, "liana": 3}
W = [next((w for k, w in weight.items() if k in p.name), 1) for p in paths]
made = 0
for p, w in zip(paths, W):
    v = PiperVoice.load(p); o = ort.SessionOptions(); o.intra_op_num_threads = 2; o.inter_op_num_threads = 1
    v.session = ort.InferenceSession(str(p), o, providers=["CPUExecutionProvider"])
    known = set(v.config.phoneme_id_map); fits = [x for x in (YES if wanted else NO) if set(x) <= known]
    if "en_" in p.name and wanted: fits = [x for x in fits if "liˈana" not in x and "liˈaːna" not in x]
    if not fits: print("no sounds for", p.name); continue
    for i in range(round(count * w / sum(W))):
        c = SynthesisConfig(speaker_id=rnd.randrange(v.config.num_speakers) if v.config.num_speakers > 1 else None,
                            length_scale=rnd.uniform(.7, 1.35), noise_scale=rnd.uniform(.4, .85), noise_w_scale=rnd.uniform(.4, .95), volume=.8)
        s = np.concatenate([a.audio_float_array for a in v.synthesize((rnd.choice(NATIVE["liana"]) + rnd.choice([".", "!", "!", "?"])) if wanted and "liana" in p.name else f"[[{rnd.choice(fits)}{rnd.choice(['.', '.', '!', '?'])}]]", c)]); r = v.config.sample_rate
        n = round(len(s) * 16000 / r); X = np.fft.rfft(s); Y = np.zeros(n // 2 + 1, complex); k = min(len(X), len(Y)); Y[:k] = X[:k]; s = np.fft.irfft(Y, n) * n / len(s)
        loud = np.flatnonzero(np.abs(s) > .008 * np.abs(s).max())
        if not len(loud) or not .3 < (loud[-1] - loud[0]) / 16000 < 2.2: continue
        s = s[max(loud[0] - 800, 0):loud[-1] + 800]
        with wave.open(str(out / f"{seed}_{p.stem}_{i}.wav"), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes((np.clip(s, -1, 1) * 32767).astype("<i2").tobytes())
        made += 1
    print(p.stem, made, flush=True)
