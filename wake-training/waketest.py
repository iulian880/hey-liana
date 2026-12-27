"""test.py MODEL  - how often it wakes when called, and when it should not, as the Echo decides it (mean of 5 steps)"""
import sys, wave, random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
MODEL = sys.argv[1] if len(sys.argv) > 1 else ""
LEVELS = (.5, .6, .7, .8, .85, .9, .95, .97)

def score(job):
    kind, items = job
    from microwakeword.inference import Model
    from microwakeword.audio.audio_utils import generate_features_for_clip
    out = []
    if kind.startswith("spec:"):
        from mmap_ninja.ragged import RaggedMmap
        data = RaggedMmap(kind[5:])
    for it in items:
        if kind.startswith("spec:"): s = np.array(data[it]); hours = len(s) * .01 / 3600
        else:
            with wave.open(it) as w: x = np.frombuffer(w.readframes(10**9), "<i2")
            x = np.concatenate([np.random.randint(-8, 8, 16000), x, np.random.randint(-8, 8, 8000)]).astype("<i2"); s = generate_features_for_clip(x, 10); hours = len(x) / 16000 / 3600
        p = np.array(Model(MODEL).predict_spectrogram(s)); m = np.convolve(p, np.ones(5) / 5, "valid") if len(p) >= 5 else np.zeros(1)
        times = []
        for l in LEVELS:
            up = m > l; n = 0; i = 0
            while i < len(m):
                if up[i]: n += 1; i += 33          # after a wake it rests about a second
                else: i += 1
            times.append(n)
        out.append((hours, times, it))
    return out

def run(kind, items):
    items = list(items); jobs = [(kind, items[i::12]) for i in range(12) if items[i::12]]
    with ProcessPoolExecutor(6) as pool: return [r for part in pool.map(score, jobs) for r in part]

if __name__ == "__main__":
    from mmap_ninja.ragged import RaggedMmap
    rnd = random.Random(1); print("level           ", *("%6.2f" % l for l in LEVELS))
    def share(name, res): print(f"{name:16}", *("%5.1f%%" % (100 * np.mean([t[i] > 0 for _, t, _ in res])) for i in range(len(LEVELS))), len(res), flush=True)
    share("called, noisy", run("spec:feat/yes/testing/sound_mmap", rnd.sample(range(len(RaggedMmap("feat/yes/testing/sound_mmap"))), 700)))
    share("lookalike,noisy", run("spec:feat/no/testing/sound_mmap", range(min(500, len(RaggedMmap("feat/no/testing/sound_mmap"))))))
    for name, where in (("Romanian speech", "feat/ro_eval/testing_ambient/sound_mmap"), ("dinner party", str(next(Path("data/dinner_party_eval/testing_ambient").glob("*_mmap"))))):
        n = len(RaggedMmap(where)); res = run("spec:" + where, range(n)); h = sum(r[0] for r in res)
        print(f"{name:16}", *("%6.2f" % (sum(t[i] for _, t, _ in res) / h) for i in range(len(LEVELS))), "wakes an hour, %.1f hours" % h, flush=True)
