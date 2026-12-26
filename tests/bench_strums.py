"""Does tidying strums into the chord shape help or hurt? Same recordings as bench_full.
Compares: no tidying, tidying that ignores how clearly a note was heard, and the version the app uses."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
import numpy as np
from bench_full import SET
from bench_fretting import STD, load, shape_fn
from engine import fretting, notes as N, pipeline
from engine.config import BENCH

real, tot = pipeline.holdable, {}
for stem in [s for s in SET if "comp" in s]:
    act = dict(np.load(BENCH / "cache" / f"{stem}.npz"))
    ref, chords = load(stem)
    est = N.decode(act, onset=0.4)
    at = shape_fn(chords, est)
    for name in ("none", "strict", "app"):
        pipeline.holdable = real if name == "app" else (lambda *a: False)
        ns = est if name == "none" else pipeline.settle(est, at, STD, 0)
        out, used, tp, pos = fretting.assign_song(ns, STD, 0, at), set(), 0, 0
        for r in ref:
            c = [(abs(e["t"] - r["t"]), i) for i, e in enumerate(out) if i not in used and e["midi"] == r["midi"] and abs(e["t"] - r["t"]) <= .05]
            if c:
                i = min(c)[1]; used.add(i); tp += 1
                pos += (out[i]["string"], out[i]["fret"]) == r["true"]
        t = tot.setdefault(name, [0, 0, 0]); t[0] += tp; t[1] += pos; t[2] += len(ref) + len(out)
for k, (tp, pos, n) in tot.items():
    print(f"{k:7} right notes {2 * tp / n:.3f}  right string and fret {2 * pos / n:.3f}")
