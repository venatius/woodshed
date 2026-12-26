"""Score note models on GuitarSet: python tests/bench_notes.py [n_tracks] [onset] [frame]"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
import librosa, mir_eval, numpy as np
from engine import notes as N
from engine.config import BENCH

GS = BENCH / "guitarset"


def truth(stem):
    d = json.loads((GS / "ann" / f"{stem}.jams").read_text())
    out, s = [], 0
    for a in d["annotations"]:
        if a["namespace"] == "note_midi":
            for o in a["data"]:
                out.append({"t": o["time"], "d": o["duration"], "midi": int(round(o["value"])), "string": s})
            s += 1
    return sorted(out, key=lambda n: n["t"])


def prf(ref, est, tol=0.05):
    f = lambda x: (np.array([[n["t"], n["t"] + max(n["d"], .02)] for n in x]).reshape(-1, 2),
                   np.array([440 * 2 ** ((n["midi"] - 69) / 12) for n in x]))
    if not est:
        return 0, 0, 0
    a, b = f(ref); c, d = f(est)
    return mir_eval.transcription.precision_recall_f1_overlap(a, b, c, d, onset_tolerance=tol, offset_ratio=None)[:3]


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    files = sorted((GS / "mic").glob("*.wav"))
    files = files[:: max(1, len(files) // n)][:n]
    combos = {"gaps": ("guitar-gaps",), "fl": ("guitar-fl",), "both": ("guitar-gaps", "guitar-fl")}
    res = {}
    for f in files:
        y, _ = librosa.load(f, sr=16000)
        ref = truth(f.stem.replace("_mic", ""))
        t = time.time()
        acts = {m: N.activations(y, m) for m in ("guitar-gaps", "guitar-fl")}
        el = (time.time() - t) / 2 / (len(y) / 16000)
        for k, ms in combos.items():
            mean = {x: np.mean([acts[m][x] for m in ms], axis=0) for x in acts[ms[0]]}
            for on in (0.2, 0.3, 0.4):
                res.setdefault((k, on), []).append(prf(ref, N.decode(mean, onset=on)))
        print(f.stem, "x realtime per model", round(el, 2), flush=True)
    for k, v in res.items():
        print(k, "P %.3f R %.3f F1 %.3f" % tuple(np.mean(v, axis=0)))
