"""The score that matters: audio in, right note AND right place on the neck out. GuitarSet, players 04 and 05
(not used for tuning the fretting weights).
python tests/bench_full.py --save "what changed"        saves to the app's Progress page
"""
import json, os, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
import numpy as np
from bench_fretting import STD, load, shape_fn
from engine import fretting
from engine.config import BENCH, DATA

SET = ["04_BN1-129-Eb_comp", "04_Rock2-85-F_comp", "04_SS1-68-E_comp", "05_Rock1-90-C#_comp", "05_Funk1-97-C_comp",
       "04_Rock1-130-A_solo", "04_SS2-88-F_solo", "05_BN2-131-B_solo", "05_Rock3-117-Bb_solo", "05_SS3-84-Bb_solo"]


def one(stem):
    import librosa, torch
    from engine import notes as N
    torch.set_num_threads(4)
    p = BENCH / "cache" / f"{stem}.npz"
    if p.exists():
        act = dict(np.load(p))
    else:
        y, _ = librosa.load(BENCH / "guitarset" / "mic" / f"{stem}_mic.wav", sr=16000)
        act = {k: v for k, v in N.activations(y, "guitar-fl").items() if hasattr(v, "shape")}
        p.parent.mkdir(exist_ok=True)
        np.savez_compressed(p, **act)
    ref, chords = load(stem)
    res = {}
    for on in (0.3, 0.4, 0.5):
        est = N.decode(act, onset=on)
        out = fretting.steady(est, STD, 0, shape_fn(chords, est), float(os.environ.get('PULL', .7)))
        used, tp, pos = set(), 0, 0
        for r in ref:
            c = [(abs(e["t"] - r["t"]), i) for i, e in enumerate(out) if i not in used and e["midi"] == r["midi"] and abs(e["t"] - r["t"]) <= .05]
            if c:
                i = min(c)[1]; used.add(i); tp += 1
                pos += (out[i]["string"], out[i]["fret"]) == r["true"]
        res[on] = (tp, pos, len(ref), len(out))
    return stem, res


if __name__ == "__main__":
    have = {p.stem.replace("_mic", "") for p in (BENCH / "guitarset" / "mic").glob("*.wav")}
    files = [f for f in SET if f in have]
    print("tracks", len(files), "of", len(SET))
    with ProcessPoolExecutor(3) as ex:
        rows = list(ex.map(one, files))
    f1 = lambda k, x: 2 * sum(r[k] for r in x) / max(1, sum(r[2] + r[3] for r in x))
    for on in rows[0][1]:
        for kind in ("comp", "solo", ""):
            x = [r[on] for s, r in rows if kind in s]
            print(on, kind or "all", "right notes F1 %.3f" % f1(0, x), "right string+fret F1 %.3f" % f1(1, x))
    if "--save" in sys.argv:
        x = [r[0.4] for _, r in rows]
        p = DATA / "bench.json"
        b = json.loads(p.read_text()) if p.exists() else []
        b.append({"date": time.strftime("%d %b %Y"), "note": sys.argv[sys.argv.index("--save") + 1], "notes": round(f1(0, x), 3), "fretting": round(f1(1, x), 3)})
        p.write_text(json.dumps(b))
