"""How hard is each version to play? Lower is easier, except "kept".
python tests/bench_easy.py            the four demo recordings and the songs in the library
high: share of notes above fret 7. jumps: times a minute the hand must move more than 4 frets in under 0.4 s.
shifts: times a minute it moves more than 3 frets within a second and a half.
moves: times a second something is struck. barre: share of struck groups that need more than three fretting fingers or a barre.
kept: share of the full version's beats with something on them that still have something.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parents[1])]
import numpy as np
from engine import config, pipeline as P
from engine.fretting import group


def hard(ns, full=None, bars=None):
    if not ns:
        return None
    gs = group(ns)
    span = max(gs[-1][0]["t"] - gs[0][0]["t"], 1)
    jumps, shifts, last = 0, 0, None
    for g in gs:
        fr = [n["fret"] for n in g if n["fret"]]
        if not fr:
            continue
        lo, hi, t = min(fr), max(fr), g[0]["t"]
        if last and t - last[2] < 0.4 and (lo - last[1] > 4 or last[0] - hi > 4):
            jumps += 1
        if last and t - last[2] < 1.5 and (lo - last[1] > 3 or last[0] - hi > 3):
            shifts += 1
        last = (lo, hi, t)
    fing = lambda g: len({(n["fret"], n["string"]) for n in g if n["fret"]})
    out = {"notes": len(ns), "high": np.mean([n["fret"] > 7 for n in ns]), "jumps": jumps * 60 / span, "shifts": shifts * 60 / span,
           "moves": len(gs) / span, "barre": np.mean([fing(g) > 3 or (fing(g) > 1 and max(sum(n["fret"] == f for n in g) for f in {n["fret"] for n in g if n["fret"]}) > 2) for g in gs])}
    if full:
        at = lambda x: {(n["bar"], int(4 * (n["t"] - bars[n["bar"]]["start"]) / (bars[n["bar"]]["end"] - bars[n["bar"]]["start"]))) for n in x}
        out["kept"] = len(at(ns) & at(full)) / max(1, len(at(full)))
    return out


def main():
    rows = {}
    for lib in (config.BENCH / "demo" / "library", config.LIBRARY):
        P.LIBRARY = lib
        for d in sorted(lib.iterdir()):
            if (d / "cache" / "form.json").exists():
                S = P.build(d.name, P.jload(d / "fixes.json", {}) if lib != config.BENCH / "demo" / "library" else {"setup": {"tuning": "Standard", "capo": 0}})
                for v in ("main", "finger"):
                    if v in S["versions"]:
                        f = S["versions"][v]["full"]
                        for lv in ("full", "easy"):
                            r = hard(S["versions"][v][lv], f, S["bars"])
                            if r:
                                rows.setdefault((v, lv), []).append(r)
    for k, rs in rows.items():
        print(f"{k[0]:7}{k[1]:5}", "  ".join(f"{x} {np.mean([r[x] for r in rs]):.2f}" for x in rs[0]), " shifts each:", [round(r["shifts"], 1) for r in rs])


if __name__ == "__main__":
    main()
