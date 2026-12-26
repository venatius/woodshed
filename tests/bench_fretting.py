"""How often does the fretting engine choose the string the player really used? (GuitarSet, true pitches given)
python tests/bench_fretting.py [n_tracks] [--fit]"""
import json, random, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from engine import fretting, shapes
from engine.config import BENCH, TUNINGS

ANN = BENCH / "guitarset" / "ann"
STD = TUNINGS["Standard"]


def load(stem):
    d = json.loads((ANN / f"{stem}.jams").read_text())
    notes, chords, s = [], [], 0
    for a in d["annotations"]:
        if a["namespace"] == "note_midi":
            for o in a["data"]:
                m = int(round(o["value"]))
                notes.append({"t": o["time"], "d": o["duration"], "midi": m, "true": (s, m - STD[s])})
            s += 1
        elif a["namespace"] == "chord" and not chords:
            chords = [(o["time"], o["time"] + o["duration"], o["value"]) for o in a["data"]]
    return sorted(notes, key=lambda n: (n["t"], n["midi"])), chords


def shape_fn(chords, notes):
    sh = []
    for a, b, l in chords:
        p = shapes.parse(l)
        v = shapes.voicings(p[0], p[1], p[2], tuple(STD), 0, 24) if p else []
        sh.append((a, b, fretting.choose_shape(v, [n for n in notes if a - 0.05 <= n["t"] < b - 0.05], STD)))
    return lambda t: next((x for a, b, x in sh if a - 0.05 <= t < b), None)


def one(args):
    stem, w = args
    notes, chords = load(stem)
    out = fretting.assign(notes, STD, 0, shape_fn(chords, notes), weights=w)
    ok = sum((n["string"], n["fret"]) == n["true"] for n in out)
    near = sum(abs(n["fret"] - n["true"][1]) <= 0 or n["string"] == n["true"][0] for n in out)
    return stem, ok, len(notes), len(out)


def run(files, w, pool):
    r = list(pool.map(one, [(f, w) for f in files]))
    comp = [x for x in r if "comp" in x[0]]
    solo = [x for x in r if "solo" in x[0]]
    acc = lambda x: sum(a[1] for a in x) / max(1, sum(a[2] for a in x))
    return acc(r), acc(comp), acc(solo), sum(a[3] for a in r) / sum(a[2] for a in r)


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 40
    files = sorted(p.stem for p in ANN.glob("*.jams"))
    random.Random(1).shuffle(files)
    # Players 00-03 tune the weights, players 04-05 are held out.
    train = [f for f in files if f[:2] in ("00", "01", "02", "03")][:n]
    test = [f for f in files if f[:2] in ("04", "05")][:n]
    w = fretting.load_weights()
    t = time.time()
    with ProcessPoolExecutor(8) as pool:
        print("train all/comp/solo/kept", [round(x, 3) for x in run(train, w, pool)])
        print("test  all/comp/solo/kept", [round(x, 3) for x in run(test, w, pool)], f"{time.time() - t:.0f}s")
        if "--fit" in sys.argv:
            best = run(train, w, pool)[0]
            for step in (2.0, 1.4, 1.2):
                for k in list(w):
                    if k in ("hint", "same_string_legato"):
                        continue
                    for x in (w[k] * step, w[k] / step, w[k] + 0.1 * step, w[k] - 0.1 * step):
                        c = dict(w); c[k] = round(x, 4)
                        a = run(train, c, pool)[0]
                        if a > best + 0.0005:
                            best, w = a, c
                            print(f"  {k} -> {c[k]}: {a:.3f}", flush=True)
            print("fitted", json.dumps(w))
            print("held-out", [round(x, 3) for x in run(test, w, pool)])
