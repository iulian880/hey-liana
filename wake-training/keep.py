"""Throws away the examples that do not sound like the phrase, judged by the speech recognition of the assistant."""
import re, shutil, sys, unicodedata, wave
from pathlib import Path
sys.path.insert(0, "../bridge")
import adapters
from get_model import model_path
hear = adapters.LocalSTT(model_path(), "ro", backend="auto"); hear.load()
RIGHT = re.compile(r"^(h|k|r|f)?[aei][aeiy]*.{0,2}l[eiy]+[aeiouy]*n")
bad = Path("gen/bad"); bad.mkdir(exist_ok=True, parents=True); kept = lost = 0; heard = {}
for i, f in enumerate(sorted(x for x in Path("gen/yes").glob("*.wav") if ("liana" in x.name) == (sys.argv[3] == "liana"))):
    if i % int(sys.argv[2]) != int(sys.argv[1]): continue
    with wave.open(str(f)) as w: pcm = w.readframes(10**6)
    hear.reset(); hear.feed(b"\0" * 12800 + pcm + b"\0" * 12800)
    said = re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", hear.finish().lower()).encode("ascii", "ignore").decode())
    if RIGHT.match(said) and len(said) < 14: kept += 1
    else: lost += 1; heard[said] = heard.get(said, 0) + 1; shutil.move(f, bad / f.name)
print("kept", kept, "dropped", lost, sorted(heard.items(), key=lambda x: -x[1])[:25])
