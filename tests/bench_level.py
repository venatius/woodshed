"""Does evening out the loudness first help or hurt note finding? python tests/bench_level.py <track> ..."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
import librosa, numpy as np
from bench_fretting import load
from engine import notes as N
from engine.config import BENCH
from engine.pipeline import level


def f1(ref, est):
    used, tp = set(), 0
    for r in ref:
        c = [(abs(e["t"] - r["t"]), i) for i, e in enumerate(est) if i not in used and e["midi"] == r["midi"] and abs(e["t"] - r["t"]) <= .05]
        if c:
            used.add(min(c)[1]); tp += 1
    return round(2 * tp / (len(ref) + len(est)), 3)


for stem in sys.argv[1:]:
    ref, _ = load(stem)
    old = N.decode(dict(np.load(BENCH / "cache" / f"{stem}.npz")), onset=.4)
    y, _ = librosa.load(BENCH / "guitarset" / "mic" / f"{stem}_mic.wav", sr=16000)
    y = y / (np.percentile(np.abs(y), 99.9) + 1e-6) * 0.7
    new, _ = N.transcribe(level(y, 16000), onset=.4)
    # The case it is for: the first third played 16 dB softer.
    k = len(y) // 3
    soft = y.copy(); soft[:k] *= 10 ** (-16 / 20)
    a, _ = N.transcribe(soft, onset=.4)
    b, _ = N.transcribe(level(soft, 16000), onset=.4)
    print(stem, "as recorded", f1(ref, old), "levelled", f1(ref, new), "| soft start", f1(ref, a), "levelled", f1(ref, b), flush=True)
