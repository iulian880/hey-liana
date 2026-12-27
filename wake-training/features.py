"""Turns the sounds into what the network hears:  features.py KIND"""
import random, sys, wave, os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
ROOT = Path(__file__).parent

def load(path):
    with wave.open(str(path)) as w: return np.frombuffer(w.readframes(10**9), "<i2").astype(np.float32) / 32768

def work(job):
    paths, seed, slide, repeat, augment = job
    from microwakeword.audio.audio_utils import generate_features_for_clip
    from microwakeword.audio.augmentation import Augmentation
    random.seed(seed); np.random.seed(seed)
    make = Augmentation(augmentation_duration_s=3.2, min_jitter_s=.195, max_jitter_s=.205, min_gain_db=-35, background_min_snr_db=-3, background_max_snr_db=18,
        augmentation_probabilities={"SevenBandParametricEQ": .3, "TanhDistortion": .1, "PitchShift": .15, "BandStopFilter": .1, "AddColorNoise": .2, "AddBackgroundNoise": .65, "Gain": 1.0, "RIR": .6},
        impulse_paths=["sounds/rir"], background_paths=["sounds/fma16", "sounds/babble"]) if augment else None
    out = []
    for path in paths:
        for _ in range(repeat):
            sound = load(path)
            if make is not None: sound = make.augment_clip(sound)
            f = generate_features_for_clip(sound, 10)
            out.append(f)
    return out

def few(pool, jobs, ahead=24):
    """The results in order, with only a few waiting in memory."""
    from collections import deque
    waiting = deque(); jobs = iter(jobs)
    while True:
        while len(waiting) < ahead and (job := next(jobs, None)) is not None: waiting.append(pool.submit(work, job))
        if not waiting: return
        yield waiting.popleft().result()

def save(where, paths, slide, repeat, augment=True):
    from mmap_ninja.ragged import RaggedMmap
    Path(where).parent.mkdir(parents=True, exist_ok=True)
    jobs = [(paths[i:i + 40], hash((where, i)) % 2**31, slide, repeat, augment) for i in range(0, len(paths), 40)]
    with ProcessPoolExecutor(10) as pool:
        RaggedMmap.from_generator(out_dir=str(where), sample_generator=(np.array(f[i:len(f) - slide + 1 + i]) for part in few(pool, jobs) for f in part for i in range(slide)), batch_size=500, verbose=False)
    print(where, len(paths), "sounds", flush=True)

if __name__ == "__main__":
    os.chdir(ROOT); rnd = random.Random(5); kind = sys.argv[1]
    if kind in ("yes", "no"):
        import shutil; shutil.rmtree(f"feat/{kind}", ignore_errors=True)
        import time; paths = sorted(p for p in Path(f"gen/{kind}").glob("*.wav") if time.time() - p.stat().st_mtime > 20); rnd.shuffle(paths); tenth = len(paths) // 12
        for split, part, slide, repeat in (("validation", paths[:tenth], 10, 1), ("testing", paths[tenth:2 * tenth], 1, 1), ("training", paths[2 * tenth:], 10, 2)):
            save(f"feat/{kind}/{split}/sound_mmap", part, slide, repeat)
    if kind == "ro":
        import shutil; shutil.rmtree("feat/ro", ignore_errors=True)
        save("feat/ro/training/sound_mmap", sorted(Path("sounds/ro16_train").glob("*.wav")) + sorted(Path("sounds/ro16_dev").glob("*.wav")) + sorted(Path("sounds/ro16_own").glob("*.wav")) * 2, 1, 1)
    if kind == "ro_eval":
        for n, part in enumerate(("validation", "testing")):
            save(f"feat/ro_eval/{part}_ambient/sound_mmap", sorted(Path("sounds/ro16_test").glob("*.wav"))[n::2], 1, 1, False)
