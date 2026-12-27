import sys, random
from pathlib import Path
import waketest as t, numpy as np
if __name__ == "__main__":
    rnd = random.Random(3)
    print(sys.argv[1], *("%6.2f" % l for l in t.LEVELS))
    def share(n, r): print(f"{n:22}", *("%5.1f%%" % (100 * np.mean([x[1][i] > 0 for x in r])) for i in range(len(t.LEVELS))), len(r), flush=True)
    if "liana" in sys.argv[1]:
        yes = sorted(Path("gen/yes").glob("*.wav"))
        for v in ("en_US", "en_GB", "it_IT", "es_ES", "pt_BR", "liana"): share("quiet " + v, t.run("wav", map(str, rnd.sample([p for p in yes if v in p.name], 150))))
        r = t.run("wav", map(str, sorted(Path("gen/no").glob("own_*.wav")))); share("own voice, names", r)
        print("  wakes at .85:", sorted({int(Path(x[2]).stem[4:]) % 216 for x in r if x[1][4]}))
        share("own voice, sentences", t.run("wav", map(str, sorted(Path("sounds/ro16_own").glob("*.wav")))))
    from mmap_ninja.ragged import RaggedMmap
    if "jarvis" in sys.argv[1]:
        for n, w in (("Romanian speech", "feat/ro_eval/testing_ambient/sound_mmap"), ("dinner party", str(next(Path("data/dinner_party_eval/testing_ambient").glob("*_mmap"))))):
            r = t.run("spec:" + w, range(len(RaggedMmap(w)))); h = sum(x[0] for x in r); print(f"{n:22}", *("%6.2f" % (sum(x[1][i] for x in r) / h) for i in range(len(t.LEVELS))), "an hour")
