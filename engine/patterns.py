"""How the picking hand moves: strums, arpeggios, riffs."""
from __future__ import annotations
from collections import Counter, defaultdict

import numpy as np

from .rhythm import place


def strokes(notes, bars, sub, gap=0.07):
    """Group notes into single movements of the picking hand and decide the direction."""
    groups = []
    for n in sorted(notes, key=lambda n: n["t"]):
        if groups and n["t"] - groups[-1][0]["t"] <= gap and n["string"] not in {m["string"] for m in groups[-1]}:
            groups[-1].append(n)
        else:
            groups.append([n])
    out = []
    for g in groups:
        t = g[0]["t"]
        bar, slot, off = place(bars, t, sub)
        strings = sorted({n["string"] for n in g})
        kind = "strum" if len(strings) >= 3 else "double" if len(strings) == 2 else "single"
        slope = 0.0
        if len(g) >= 3:
            s = np.array([n["string"] for n in g], float)
            tt = np.array([n["t"] for n in g]) * 1000
            if tt.std() > 1.5 and s.std() > 0:
                slope = float(np.corrcoef(s, tt)[0, 1]) * min(1.0, tt.std() / 6)
        out.append({"t": round(t, 4), "bar": bar, "slot": slot, "kind": kind, "strings": strings,
                    "vel": int(np.mean([n.get("vel", 80) for n in g])), "slope": round(slope, 2),
                    "ids": [n["id"] for n in g if "id" in n]})
    busy = Counter((o["slot"] % sub) for o in out)
    odd = sum(v for k, v in busy.items() if k in ((1, 3) if sub == 4 else (1,)))
    sixteenth = sub == 4 and odd > 0.15 * max(1, len(out))
    for o in out:
        p = o["slot"] % sub
        if sub == 3:
            grid = "D" if p == 0 else "U"
        elif sixteenth:
            grid = "D" if p % 2 == 0 else "U"
        else:
            grid = "D" if p == 0 else "U"
        heard = "D" if o["slope"] > 0.45 else "U" if o["slope"] < -0.45 else None
        o["dir"] = heard if heard and abs(o["slope"]) > 0.75 else grid
        o["sure"] = heard == o["dir"]
    return out


def describe(strk, bars, first, last, sub):
    """One representative bar for a run of bars, plus a plain-words label."""
    rows = [s for s in strk if first <= s["bar"] <= last]
    nb = last - first + 1
    if not rows:
        return {"kind": "rest", "label": "Rest", "slots": [], "match": 1.0}
    kinds = Counter(s["kind"] for s in rows)
    meter = Counter(len(b["beats"]) for b in bars[first:last + 1]).most_common(1)[0][0]
    slots = defaultdict(list)
    for s in rows:
        slots[s["slot"]].append(s)
    bars_on = max(1, len({s["bar"] for s in rows}))
    pat = []
    for k in range(meter * sub):
        v = slots.get(k, [])
        share = len({s["bar"] for s in v}) / bars_on
        if share >= 0.5:
            strings = Counter(x for s in v for x in s["strings"])
            pat.append({"slot": k, "share": round(share, 2),
                        "dir": Counter(s["dir"] for s in v).most_common(1)[0][0],
                        "strings": sorted(x for x, c in strings.items() if c >= 0.5 * len(v)),
                        "bass": Counter(min(s["strings"]) for s in v).most_common(1)[0][0],
                        "accent": bool(np.mean([s["vel"] for s in v]) > 1.12 * np.mean([s["vel"] for s in rows]))})
    strum = kinds["strum"] / len(rows)
    single = kinds["single"] / len(rows)
    per_bar = len(rows) / nb
    if strum > 0.45:
        kind = "strum"
        label = "Strum"
    elif single + kinds["double"] / len(rows) > 0.6 and per_bar >= 4:
        moves = [abs(a["strings"][0] - b["strings"][0]) for a, b in zip(rows, rows[1:]) if a["bar"] == b["bar"]]
        kind = "arpeggio" if moves and np.mean(np.array(moves) > 0) > 0.6 else "riff"
        label = "Picked arpeggio" if kind == "arpeggio" else "Riff"
    else:
        kind, label = "mixed", "Chords and fills"
    ideal = sum(p["share"] for p in pat) / max(1, len(pat))
    return {"kind": kind, "label": label, "slots": pat, "match": round(float(ideal), 2), "meter": meter, "sub": sub}


def count_text(pat):
    """'1 & 2 e' style counting for a pattern."""
    sub = pat.get("sub", 4)
    names = {4: ["", "e", "&", "a"], 3: ["", "trip", "let"]}[sub]
    return " ".join((str(p["slot"] // sub + 1) if p["slot"] % sub == 0 else names[p["slot"] % sub])
                    for p in pat["slots"])
