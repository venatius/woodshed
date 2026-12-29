"""Pick a string and fret for every note so a real hand can play the part.

Beam search over groups of notes that start together. Costs are in rough "effort" units: hand travel and
stretch in millimetres (frets get closer together up the neck), plus preferences for the current chord shape.
Weights are tuned on GuitarSet by tests/bench_fretting.py --fit and by the user's own corrections.
"""
from __future__ import annotations
import itertools
import json
import math
from dataclasses import dataclass, field

from .config import DATA, MAX_FRET

WEIGHTS = {
    "travel": 2.4, "stretch": 6.72, "height": 0.05, "open_high": 1.2, "open_low": 0.19, "shape": 0.9,
    "string_jump": 0.3, "same_string_legato": 2.5, "cut_ring": 1.4, "barre": 0.44, "hint": 3.0, "inner_gap": 0.5,
    "home": 0.14, "low_string": 0.34, "seen": 1.2,
}


# Single-note lines are played differently from chords: less tied to a chord shape, and the hand stays put for longer.
# Fitted on the solos of GuitarSet players 00-03. On players 04 and 05: 0.672 of the places right before, 0.695 with these.
LINE = {"travel": 3.36, "open_low": 0.38, "shape": 0.6, "string_jump": 0.42, "cut_ring": 2.8, "barre": 0.23}
# The easy version stays near the nut and off barres. Fingerstyle keeps the hand still, because the thumb and the tune share it.
EASY = {"height": 0.34, "barre": 1.3, "stretch": 10.0, "open_high": 0.5, "open_low": 0.0, "travel": 3.6, "home": 0.0}
SOLO = {"height": 0.09, "travel": 5.0, "open_high": 0.3, "open_low": 0.0}


def load_weights():
    p = DATA / "fretting_weights.json"
    w = dict(WEIGHTS)
    if p.exists():
        w.update(json.loads(p.read_text()))
    return w


MARGIN = 8.0             # a way of playing this much worse than the best so far never wins it back
MM = [648.0 * (1 - 2 ** (-f / 12)) for f in range(49)]


def mm(fret):
    """Distance from the nut to a fret on a 648 mm guitar."""
    return MM[int(fret)]


@dataclass
class State:
    cost: float
    pos: float                      # index finger fret
    last: dict                      # string -> (fret, end time)
    prev: "State | None" = None
    pick: tuple = ()
    mean_string: float = 2.5
    time: float = 0.0


def group(notes, gap=0.045):
    """Notes that start within `gap` seconds of the first one form one group."""
    out = []
    for n in sorted(notes, key=lambda n: (n["t"], n["midi"])):
        if out and n["t"] - out[-1][0]["t"] <= gap and len(out[-1]) < 6:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def options(midi, tuning, capo, max_fret=MAX_FRET):
    return [(s, midi - t - capo) for s, t in enumerate(tuning) if 0 <= midi - t - capo <= max_fret - capo]


def assignments(grp, tuning, capo, shape, w, limit=40):
    """Ways to play one group: distinct strings, reachable stretch, four fingers."""
    notes = sorted(grp, key=lambda n: n["midi"])
    opts = [[tuple(n["lock"])] if n.get("lock") else options(n["midi"], tuning, capo) for n in notes]
    keep = [i for i, o in enumerate(opts) if o]
    res = []

    def rec(k, used, acc):
        if len(res) > 1500:
            return
        if k == len(keep):
            res.append(tuple(acc))
            return
        i = keep[k]
        for s, f in opts[i]:
            if s in used:
                continue
            if f:
                fr = [x[2] for x in acc if x[2]]
                if fr and not notes[i].get("lock") and max(max(fr), f) - min(min(fr), f) > 5:
                    continue
            rec(k + 1, used | {s}, acc + [(i, s, f)])

    rec(0, frozenset(), [])
    scored = []
    for a in res:
        fr = [f for _, _, f in a if f]
        lo, hi = (min(fr), max(fr)) if fr else (0, 0)
        width = mm(hi + capo) - mm(lo + capo)
        c = w["stretch"] * max(0.0, width - 85) / 25
        at_low = sum(1 for f in fr if f == lo)
        need = len(fr) - at_low + 1 if fr else 0
        if need > 4:
            c += 6
        if at_low > 1:
            c += w["barre"]
        # A lower note should be on a lower string. Crossing is possible but rare.
        ss = [s for _, s, _ in a]
        c += 1.5 * sum(1 for x, y in zip(ss, ss[1:]) if y < x)
        if len(ss) > 1:
            c += w["inner_gap"] * ((max(ss) - min(ss) + 1) - len(ss))
        for i, s, f in a:
            c += w["height"] * f + w["low_string"] * s
            c += w["home"] * abs(f - 6) if f else 0
            if f == 0:
                c += w["open_low"]
            if shape is not None:
                c -= w["shape"] if shape[s] == f else 0
            hint = notes[i].get("hint")
            if hint:
                c += 0 if tuple(hint[:2]) == (s, f) else w["hint"] * (hint[2] if len(hint) > 2 else 1)
            seen = notes[i].get("seen")           # where a video showed the hand, counted from the nut
            if seen and not f:
                c += 0.8 * w["seen"] * (seen[0] - capo > 5)
            elif seen:
                c += w["seen"] * min(4.0, max(0.0, seen[0] - 1 - f - capo, f + capo - max(seen[1], seen[0] + 2.5) - 1))
            if notes[i].get("lock"):
                c += 0 if tuple(notes[i]["lock"]) == (s, f) else 1000
        scored.append((c, [(notes[i], s, f) for i, s, f in a], lo, hi))
    scored.sort(key=lambda x: x[0])
    return scored[:limit]


def assign(notes, tuning, capo=0, shape_at=None, beam=48, weights=None):
    """Return the notes with 'string' (0 = low E) and 'fret' (counted from the capo) filled in."""
    w = weights or load_weights()
    groups = group(notes)
    first = groups[0][0].get("seen") if groups else None
    states = [State(0.0, max(1.0, first[0] - capo) if first else 2.0, {})]
    unplayable = []
    for g in groups:
        t = g[0]["t"]
        shape = shape_at(t) if shape_at else None
        cand = assignments(g, tuning, capo, shape, w)
        while not cand and len(g) > 1:         # too many notes for one hand: drop the weakest
            weak = min(g, key=lambda n: (bool(n.get("lock")), n.get("conf", 0.5)))
            unplayable.append(weak)
            g = [n for n in g if n is not weak]
            cand = assignments(g, tuning, capo, shape, w)
        if not cand or not cand[0][1]:
            unplayable += g
            continue
        cand = [(c, pick, lo, hi, sum(s for _, s, _ in pick) / len(pick), tuple((id(n), s, f) for n, s, f in pick),
                 any(f == 0 for _, _, f in pick)) for c, pick, lo, hi in cand]
        # Everything added below is a penalty, so state plus choice is the least a pair can cost. Taking pairs in that
        # order, the search can stop as soon as enough states are cheaper than anything still to come.
        pairs = sorted(((st.cost + c[0], a, b) for a, st in enumerate(states) for b, c in enumerate(cand)))
        best, low = {}, float("inf")
        for k, (least, a, b) in enumerate(pairs):
            if least > low + MARGIN or (k % 32 == 0 and len(best) >= beam and sorted(v[0] for v in best.values())[beam - 1] < least):
                break
            st = states[a]
            c, pick, lo, hi, ms, ids, opened = cand[b]
            hurry = min(3.0, max(0.4, 0.25 / max(0.05, t - st.time)))
            pos = st.pos
            if lo:
                if lo < pos:
                    pos = lo
                elif hi > pos + 3:
                    pos = min(lo, hi - 3)
            cost = st.cost + c
            if pos != st.pos:
                cost += w["travel"] * hurry * abs(mm(pos + capo) - mm(st.pos + capo)) / 35
            if len(pick) == 1:
                cost += w["string_jump"] * hurry * abs(ms - st.mean_string)
            if opened and pos > 5:
                cost += w["open_high"] * sum(f == 0 for _, _, f in pick)
            for n, s, f in pick:
                pf = st.last.get(s)
                if pf and pf[1] > n["t"] + 0.08 and pf[0] != f:
                    cost += w["cut_ring"]
                if n.get("tech") in ("slide", "hammer", "pull", "bend"):
                    if not pf or abs(pf[0] - f) > 7 or pf[0] == f:
                        cost += w["same_string_legato"]
            key = (round(pos), ids)
            if key not in best or cost < best[key][0]:
                best[key] = (cost, a, b, pos)
                low = min(low, cost)
        states = [State(cost, pos, {**states[a].last, **{s: (f, n["t"] + n["d"]) for n, s, f in cand[b][1]}}, states[a], cand[b][5], cand[b][4], t)
                  for cost, a, b, pos in sorted(best.values(), key=lambda x: x[:3])[:beam]]
    out = {}
    s = states[0]
    while s:
        for i, st, fr in s.pick:
            out[i] = (st, fr)
        s = s.prev
    done = []
    for n in notes:
        if id(n) in out:
            m = dict(n)
            m["string"], m["fret"] = out[id(n)]
            done.append(m)
    return done


_done: dict = {}


def assign_song(notes, tuning, capo, shape_at, bars=8, extra=None):
    """assign() in stretches of a few bars, remembering each one, so a single fix does not redo the whole song."""
    chunks, cur, edge = [], [], None
    for g in group(notes):
        t = g[0]["t"]
        if edge is None or (t >= edge and t - max(n["t"] for n in cur[-1]) > 0.06):
            cur = []
            chunks.append(cur)
            edge = (t // (2 * bars) + 1) * 2 * bars
        cur.append(g)
    sig = lambda n: (n["t"], n["d"], n["midi"], n.get("conf"), n.get("tech"), n.get("lock"), n.get("hint"), n.get("seen"))
    base = load_weights()
    w, line = {**base, **(extra or {})}, {**base, **LINE}
    out, before = [], []
    for k, ch in enumerate(chunks):
        ns = [n for g in ch for n in g]
        # The hand comes from somewhere and goes somewhere: keep what was just played, and look a little ahead.
        after = [n for g in (chunks[k + 1][:14] if k + 1 < len(chunks) else []) for n in g]
        every = [*before, *ns, *after]
        single = not extra and sum(len(g) > 2 for g in ch) <= 0.05 * len(ch)
        key = (tuple(tuning), capo, single, tuple(sorted(extra.items())) if extra else None, len(before), len(ns), tuple(map(sig, every)),
               tuple(shape_at(n["t"]) for n in every) if shape_at else None)
        got = _done.get(key)
        if got is None:
            res = {(n["t"], n["midi"], n["d"]): (n["string"], n["fret"]) for n in assign(every, tuning, capo, shape_at, weights=line if single else w)}
            got = [res.get((n["t"], n["midi"], n["d"])) for n in ns]
            if len(_done) > 6000:
                _done.clear()
            _done[key] = got
        mine = [{**n, "string": g[0], "fret": g[1]} for n, g in zip(ns, got) if g]
        out += mine
        before = [{**n, "lock": (n["string"], n["fret"])} for g in group(mine)[-10:] for n in g]
    return out


def steady(notes, tuning, capo, shape_at, pull=0.7, extra=None):
    """Two passes. A riff that comes back should be played the same way, so the second pass leans each note
    towards the place it was put most often between the same neighbours."""
    first = assign_song(notes, tuning, capo, shape_at, extra=extra)
    if pull <= 0 or len(first) < 40:
        return first
    gs = group(first)
    sigs = [tuple(n["midi"] for n in g) for g in gs]
    votes, where = {}, {}
    for i, g in enumerate(gs):
        k = (sigs[i - 1] if i else None, sigs[i], sigs[i + 1] if i + 1 < len(gs) else None)
        for n in g:
            row = votes.setdefault((k, n["midi"]), {})
            row[(n["string"], n["fret"])] = row.get((n["string"], n["fret"]), 0) + 1
            where[(n["t"], n["midi"], n["d"])] = row
    again = []
    for n in notes:
        row = where.get((n["t"], n["midi"], n["d"]), {})
        tot = sum(row.values())
        if tot >= 3 and not n.get("lock"):
            spot, c = max(row.items(), key=lambda x: x[1])
            again.append({**n, "hint": (*spot, round(pull * c / tot, 2))})
        else:
            again.append(n)
    out = assign_song(again, tuning, capo, shape_at, extra=extra)
    for n in out:
        n.pop("hint", None)
    return out


def choose_shape(cands, notes, tuning, capo=0, near=None):
    """The voicing that best explains the notes heard while the chord lasts."""
    if not cands:
        return None
    if not notes:
        return cands[0]
    heard = {}
    for n in notes:
        heard[n["midi"]] = heard.get(n["midi"], 0) + n.get("conf", 1) * min(1.0, n["d"] + 0.1)
    tot = sum(heard.values())
    best = None
    for k, v in enumerate(cands):
        ps = {tuning[s] + capo + f for s, f in enumerate(v) if f is not None}
        s = sum(w for m, w in heard.items() if m in ps) / tot - 0.25 * len(ps - set(heard)) / len(ps) - 0.02 * k + 0.1 * (k == 0)
        if near is not None:
            pr = [f for f in v if f]
            s -= 0.012 * abs((min(pr) if pr else 0) - near)
        if best is None or s > best[0]:
            best = (s, v)
    return best[1]
