"""Does "sure" mean right? Share of heard notes that are really there, by confidence. GuitarSet, cached activations."""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]
import numpy as np
from bench_fretting import load
from bench_full import SET
from engine import notes as N
from engine.config import BENCH

if __name__ == "__main__":
    rows = []
    for stem in SET:
        p = BENCH / "cache" / f"{stem}.npz"
        if not p.exists():
            continue
        est, (ref, _) = N.decode(dict(np.load(p)), onset=0.28), load(stem)
        used = set()
        for e in sorted(est, key=lambda e: -e["conf"]):
            i = next((i for i, r in enumerate(ref) if i not in used and r["midi"] == e["midi"] and abs(r["t"] - e["t"]) < .06), None)
            used.add(i)
            rows.append((e["conf"], i is not None))
    c, ok = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
    for a, z in zip(np.arange(.25, 1, .1), np.arange(.35, 1.1, .1)):
        k = (c >= a) & (c < z)
        if k.sum():
            print(f"{a:.2f}-{z:.2f}: {ok[k].mean() * 100:3.0f}% right, {k.sum()} notes")
