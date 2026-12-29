"""The whole app, exactly as a song goes through it: audio in, tab out. No chords, tuning or key are given.
python tests/bench_app.py            ten single-guitar recordings, the same ones as bench_full.py
python tests/bench_app.py two        two guitars at once: a player's chords and solo mixed together
python tests/bench_app.py --save "what changed"        saves the one-guitar score to the Accuracy page
Results are kept in <data>/bench/app, so a stopped run carries on.
"""
import json
import sys
import time
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]
import numpy as np
import soundfile as sf
from engine import config
config.LIBRARY = config.BENCH / "app"
from bench_full import SET
from bench_fretting import load
from bench_speed import matches
from engine import pipeline as P
P.LIBRARY = config.LIBRARY          # also when the pipeline was loaded first, or test recordings land among the real songs

PAIRS = ["04_Rock1-130-A", "05_BN2-131-B", "04_SS2-88-F", "05_Funk1-97-C"]


def no_draft(song):
    raise RuntimeError("not needed here")


def place(S):
    """Frets are counted from the capo in the app, and from the nut of a standard guitar in the answers."""
    std = config.TUNINGS["Standard"]
    for v in S["versions"].values():
        for n in v["full"]:
            n["true"] = (n["string"], n["fret"] + S["capo"] + S["tuning"]["strings"][n["string"]] - std[n["string"]])


def listen(sid, stems):
    d = P.LIBRARY / sid.replace("#", "s")
    d.mkdir(parents=True, exist_ok=True)
    if not (d / "song.wav").exists():
        ys = [sf.read(str(config.BENCH / "guitarset" / "mic" / f"{s}_mic.wav"), dtype="float32", always_2d=True) for s in stems]
        n = min(len(y) for y, _ in ys)
        y = sum(y[:n].mean(1) for y, _ in ys)
        sf.write(str(d / "song.wav"), np.stack([y, y], 1) * (0.9 / np.abs(y).max()), ys[0][1], subtype="PCM_16")
        P.jsave(d / "meta.json", {"title": "", "artist": "", "duration": n / ys[0][1]})
    if not (d / "song.json").exists():
        P.analyse(d.name)
    return P.jload(d / "song.json")


if __name__ == "__main__":
    P.draft_split = no_draft
    two = "two" in sys.argv
    tot, right = np.zeros((2, 4)), 0
    for s in PAIRS if two else SET:
        S = listen(s, [s + "_comp", s + "_solo"] if two else [s])
        # First as it comes. Then with the tuning picked in the Tuning panel, since these were all played in standard.
        for k, S in enumerate([P.build(S["id"], {}), P.build(S["id"], {"setup": {"tuning": "Standard", "capo": 0}})]):
            right += k == 0 and (S["tuning"]["name"], S["capo"]) == ("Standard", 0)
            place(S)
            est = S["versions"].get("main", {"full": []})["full"]
            if two:
                every = S["versions"].get("all", S["versions"]["main"])["full"]
                solo, comp = load(s + "_solo")[0], load(s + "_comp")[0]
                row = [len(matches(solo, every)) / len(solo), len(matches(solo, est)) / len(solo),
                       len(matches(comp, every)) / len(comp), len(matches(comp, est)) / len(comp)]
                say = "lead heard %.2f, kept %.2f; second guitar heard %.2f, kept %.2f" % tuple(row)
            else:
                ref, _ = load(s)
                p = matches(ref, est)
                row = [len(p), sum(e["true"] == r["true"] for r, e in p), len(ref) + len(est), 0]
                say = "notes %.3f  string+fret %.3f" % (2 * row[0] / row[2], 2 * row[1] / row[2])
            tot[k] += row
            print(s, ["as it comes", "tuning set "][k], S["tuning"]["name"], S["capo"], say, flush=True)
    print("Tuning and capo guessed right:", right, "of", len(PAIRS if two else SET))
    for k, name in enumerate(("as it comes", "tuning set ")):
        r = tot[k]
        print("TOTAL", name, "lead heard %.2f, kept %.2f; second guitar heard %.2f, kept %.2f" % tuple(r / len(PAIRS)) if two
              else "notes F1 %.3f, right string and fret F1 %.3f" % (2 * r[0] / r[2], 2 * r[1] / r[2]))
    if "--save" in sys.argv and not two:
        p = config.DATA / "bench.json"
        b = json.loads(p.read_text()) if p.exists() else []
        b.append({"date": time.strftime("%d %b %Y"), "note": sys.argv[sys.argv.index("--save") + 1],
                  "notes": round(2 * tot[1][0] / tot[1][2], 3), "fretting": round(2 * tot[1][1] / tot[1][2], 3)})
        p.write_text(json.dumps(b))
