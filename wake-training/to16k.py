"""to16k.py FROM TO [seconds]  - every sound as 16 kHz mono wav, cut in pieces"""
import sys, wave
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

def one(job):
    path, out, piece = job
    import librosa, numpy as np
    try: x, _ = librosa.load(path, sr=16000, mono=True)
    except Exception as e: return f"skipped {path.name}: {type(e).__name__}"
    if not len(x) or abs(x).max() < 1e-4: return None
    x = x / max(abs(x).max(), .3) * .8; n = int(piece * 16000) or len(x)
    for i in range(0, max(len(x) - 8000, 1), n):
        with wave.open(str(out / f"{path.stem}_{i // n}.wav"), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes((x[i:i + n] * 32767).astype("<i2").tobytes())

if __name__ == "__main__":
    out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    files = [p for p in Path(sys.argv[1]).rglob("*") if p.suffix.lower() in (".wav", ".mp3", ".flac")]
    with ProcessPoolExecutor(6) as pool:
        bad = [r for r in pool.map(one, [(p, out, float(sys.argv[3]) if len(sys.argv) > 3 else 0) for p in files], chunksize=8) if r]
    print(out, len(files), "files", len(list(out.glob("*.wav"))), "pieces", bad[:3])
