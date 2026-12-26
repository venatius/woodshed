"""Two guitars in, one playable part out. GuitarSet has each player's chords and solo over the same backing, so mixing
the two recordings gives a two-guitar song where the lead is known.
python tests/bench_blend.py            players 04 and 05, kept back while the rules were being tuned
python tests/bench_blend.py tune       players 00 to 03
The first run transcribes the mixes, which takes a few minutes, and keeps the result in <data>/bench/cache/mixes.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]
from bench_fretting import ANN, BENCH, STD, load, shape_fn
from bench_speed import matches
from engine import blend, fretting

MIXES = BENCH / "cache" / "mixes"


def hear(stem, parts=("comp", "solo")):
    """The notes heard in a mix of both recordings, or in one of them."""
    f = MIXES / ("_".join([stem.replace("#", "s"), *(parts if len(parts) == 1 else [])]) + ".json")
    if not f.exists():
        import librosa
        import numpy as np
        from engine import notes as N
        ys = [librosa.load(BENCH / "guitarset" / "mic" / f"{stem}_{k}_mic.wav", sr=16000)[0] for k in parts]
        y = sum(y[:min(map(len, ys))] for y in ys)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"stem": stem, "notes": N.decode(N.activations(y * .9 / np.abs(y).max(), "guitar-fl"), onset=0.4)}, default=float))
    return json.loads(f.read_text())["notes"]


def fret(ns, at):
    return fretting.steady(ns, STD, 0, at, 0.7)


def ready(stem, parts=("comp", "solo")):
    solo = load(stem + "_solo")[0] if "solo" in parts else []
    comp, chords = load(stem + "_comp")
    ns = hear(stem, parts)
    at = shape_fn(chords, ns)
    full = fret(ns, at)
    who = {id(e): "s" for _, e in matches(solo, full)}
    for _, e in matches(comp, full):
        who[id(e)] = "b" if id(e) in who else "c"                 # some notes are played by both
    return [{**n, "who": who.get(id(n), "?")} for n in full], at


def score(full, at, final=False):
    out = blend.one_part(full, at, (lambda x: fret(x, at)) if final else (lambda x: x))
    c = lambda x, w: sum(n["who"] == w for n in x)
    return [c(out, "s"), c(full, "s"), c(out, "c"), c(full, "c"), c(out, "?"), c(full, "?")]


def one(stem):
    alone = score(*ready(stem, ("comp",)), final=True)
    return score(*ready(stem), final=True) + [alone[2], alone[3]]


def stems(tune):
    st = sorted(p.stem[:-5] for p in ANN.glob("*_solo.jams"))
    return [s for s in st if s[:2] in ("00", "01", "02", "03")][2::5][:22] if tune else [s for s in st if s[:2] in ("04", "05")][1::5][:12]


if __name__ == "__main__":
    st = stems("tune" in sys.argv)
    for s in st:
        hear(s, ("comp",))
        hear(s)                                                   # the graphics chip takes one at a time
    with ProcessPoolExecutor(6) as ex:
        r = [sum(x) for x in zip(*ex.map(one, st))]
    print(len(st), "mixes. Of the notes heard: lead kept %.2f, second guitar kept %.2f, wrong notes kept %.2f. Chords with no lead over them: kept %.2f"
          % (r[0] / r[1], r[2] / r[3], r[4] / r[5], r[6] / r[7]))
