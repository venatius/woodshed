"""How often does the fretting engine choose the string the player really used? (GuitarSet, true pitches given)
python tests/bench_fretting.py [n_tracks] [--fit]
python tests/bench_fretting.py setup        how often is the tuning and capo guess right, as recorded and moved to another setup?"""
import json, random, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from engine import fretting, harmony, shapes
from engine.config import BENCH, NOTE_NAMES, TUNINGS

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


def moved(notes, chords, up):
    """The same playing with a capo on, or with every string tuned lower."""
    ch = []
    for a, b, l in chords:
        p = shapes.parse(l)
        ch.append({"start": a, "end": b, "label": f"{NOTE_NAMES[(p[0] + up) % 12]}:{p[1]}" if p else "N"})
    return ch, [{**n, "midi": n["midi"] + up} for n in notes]


def guesses(files):
    """Without open strings nobody could tell a capo by ear, so parts that ring them often are counted apart."""
    row = {}
    for f in files:
        notes, chords = load(f)
        rings = "open strings" if sum(n["true"][1] == 0 for n in notes) > 0.25 * len(notes) else "few or none "
        for tn, capo in [("Standard", c) for c in range(8)] + [("Half step down", 0), ("Whole step down", 0), ("Two whole steps down", 0)]:
            best = harmony.setups(*moved(notes, chords, capo + TUNINGS[tn][1] - 45))[0]
            r = row.setdefault((rings, f"capo {'1 to 4' if capo < 5 else '5 to 7'}" if capo else tn), [0, 0, 0])
            r[0] += (best["tuning"], best["capo"]) == (tn, capo)
            r[1] += (best["tuning"], best["capo"]) == ("Standard", 0)
            r[2] += 1
    for (rings, name), (ok, std, n) in sorted(row.items()):
        print(f"  {rings}  {name:21} right {ok:3} of {n:3}, called standard {std}")


if __name__ == "__main__":
    if "setup" in sys.argv:
        for name, who in (("players 00-03, used for tuning", "0123"), ("players 04-05, held out", "45")):
            print(name)
            guesses(sorted(p.stem for p in ANN.glob("*.jams") if p.stem[1] in who))
        sys.exit()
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
