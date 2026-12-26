"""Did making it faster change what it hears?
python tests/bench_speed.py                    GuitarSet through the current note network (bench_full.py reads saved results)
python tests/bench_speed.py <old song folder> <new song folder>     separated stems and guitar notes, old against new
"""
import sys, time
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]
import numpy as np


def matches(ref, est, near=0.05):
    used = set()
    pairs = []
    for r in ref:
        c = [(abs(e["t"] - r["t"]), i) for i, e in enumerate(est) if i not in used and e["midi"] == r["midi"] and abs(e["t"] - r["t"]) <= near]
        if c:
            used.add(min(c)[1])
            pairs.append((r, est[min(c)[1]]))
    return pairs


def guitarset():
    import librosa
    from bench_full import SET
    from bench_fretting import STD, load, shape_fn
    from engine import fretting, notes as N
    from engine.config import BENCH
    tp = pos = n = 0
    t = time.time()
    for f in SET:
        y, _ = librosa.load(BENCH / "guitarset" / "mic" / f"{f}_mic.wav", sr=16000)
        ref, chords = load(f)
        est = N.decode(N.activations(y, "guitar-fl"), onset=0.4)
        out = fretting.steady(est, STD, 0, shape_fn(chords, est), 0.7)
        p = matches(ref, out)
        tp += len(p)
        pos += sum((e["string"], e["fret"]) == r["true"] for r, e in p)
        n += len(ref) + len(out)
    print("right notes F1 %.3f  right string+fret F1 %.3f  in %.0fs" % (2 * tp / n, 2 * pos / n, time.time() - t))


def compare(old, new):
    import json
    import soundfile as sf
    for s in ("guitar", "vocals", "bass", "drums"):
        a, b = [sf.read(str(d / "stems" / f"{s}.wav"), dtype="float32")[0] for d in (old, new)]
        k = float((a * b).sum() / (a * a).sum())
        print(s, "SI-SDR %.1f dB" % (10 * np.log10(((k * a) ** 2).sum() / (((b - k * a) ** 2).sum() + 1e-12))))
    A, B = [json.loads((d / "cache" / "notes.json").read_text("utf8"))["parts"] for d in (old, new)]
    for a, b in zip(A, B):
        print(a["id"], len(a["notes"]), len(b["notes"]), "note F1 %.3f" % (2 * len(matches(a["notes"], b["notes"])) / (len(a["notes"]) + len(b["notes"]))))


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:3])) if len(sys.argv) > 2 else guitarset()
