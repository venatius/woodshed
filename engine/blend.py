"""One guitar out of everything heard: the lead line and riffs first, with the strums and picked chords that fit around them.

Records often layer two or three guitars. Transcribed together they ask one hand to be in two places, so this
follows the line a listener would hum, keeps every chord the same hand can reach in time, and lets go of the rest.
Nothing is invented: every note here was heard.
"""
from __future__ import annotations
from bisect import bisect_left
from collections import Counter
from math import exp
from statistics import median

from . import fretting

REACH = 5              # frets one hand covers without moving
SHIFT = 26.0           # frets a second a player can move while keeping time


# Tuned with tests/bench_blend.py: how much a note off the chord counts, the cost of a leap, how many top notes to consider.
OUT, LEAP, TOPS = 0.4, 0.05, 3


def pos(g):
    f = [n["fret"] for n in g if n["fret"]]
    return (min(f), max(f)) if f else None


def chord_tones(at, t, tun):
    sh = at(t) if at else None
    return {o + f for o, f in zip(tun, sh) if f is not None and f >= 0} if sh else set()


def line(groups, at=None, tun=()):
    """The tune inside the part: a path through the top notes that favours loud, moving, connected notes."""
    best, back = [], []
    for i, g in enumerate(groups):
        tops = sorted(g, key=lambda n: -n["midi"])[:TOPS]
        row, prev, held = [], [], chord_tones(at, g[0]["t"], tun)
        for k, n in enumerate(tops):
            own = n["conf"] * (0.6 + n.get("vel", 80) / 200) - 0.25 * k - (0.35 if len(g) >= 4 else 0)
            own += OUT if held and n["midi"] not in held else 0       # a tune wanders off the chord, a strum does not
            b = (own, None)
            for j in range(max(0, i - 3), i):
                dt = g[0]["t"] - groups[j][0]["t"]
                if dt > 1.5:
                    continue
                for q, (s, m) in enumerate(best[j]):
                    v = s + own - LEAP * abs(m["midi"] - n["midi"]) - 0.3 * (i - j - 1)
                    if v > b[0]:
                        b = (v, (j, q))
            row.append((b[0], n))
            prev.append(b[1])
        best.append(row)
        back.append(prev)
    on, i = {}, len(groups) - 1
    while i >= 0:
        q = max(range(len(best[i])), key=lambda q: best[i][q][0])
        while True:
            on[i] = best[i][q][1]
            p = back[i][q]
            if p is None:
                i -= 1
                break
            i, q = p
    return on


def leads(groups, tops, span=1.6):
    """Is the top line a tune here, or only the top of a repeated strum? A tune moves."""
    out = []
    for i, g in enumerate(groups):
        t = g[0]["t"]
        near = [(tops[j]["midi"], len(groups[j])) for j in range(max(0, i - 14), min(len(groups), i + 15))
                if j in tops and abs(groups[j][0]["t"] - t) <= span]
        ps = [p for p, _ in near]
        moves = sum(a != b for a, b in zip(ps, ps[1:])) / max(1, len(ps) - 1)
        thin = sum(c <= 2 for _, c in near) / len(near) if near else 0
        out.append(len(ps) >= 4 and len(set(ps)) >= 3 and moves > 0.4 and thin > 0.45 and i in tops and len(g) <= 3)
    return out


def weight(g, lead):
    return sum(n["conf"] for n in g) / len(g) + 0.35 * min(3, len(g)) / 3 + (0.9 if lead else 0) + (2 if any(n.get("fixed") for n in g) else 0)


def reachable(a, b, dt):
    """Can the hand get from group a to group b in dt seconds?"""
    p, q = pos(a), pos(b)
    if not p or not q or max(p[1], q[1]) - min(p[0], q[0]) <= REACH:
        return True
    gap = min(abs(p[0] - q[0]), abs(p[1] - q[1]))
    return gap <= max(1.0, SHIFT * max(0.0, dt - 0.05))


def one_guitar(notes):
    """`notes` already have a string and fret. Returns the notes one player keeps, each with a role."""
    groups = fretting.group(notes)
    if not groups:
        return []
    tops = line(groups)
    lead = leads(groups, tops)
    # Best chain of groups one hand can follow, by total weight.
    n, score, back = len(groups), [], []
    w = [weight(g, l) for g, l in zip(groups, lead)]
    top = 0.0
    for i, g in enumerate(groups):
        b, frm = 0.0, None
        for j in range(i - 1, max(-1, i - 13), -1):
            if score[j] > b and reachable(groups[j], g, g[0]["t"] - groups[j][0]["t"]):
                b, frm = score[j], j
        if frm is None and i:                        # a hard cut: start again from here, at a price
            j = max(range(max(0, i - 13), i), key=lambda j: score[j])
            b, frm = score[j] - 3.0, j
        score.append(b + w[i])
        back.append(frm)
    keep, i = [], max(range(max(0, n - 12), n), key=lambda i: score[i])
    while i is not None:
        keep.append(i)
        i = back[i]
    keep = set(keep)
    out = []
    for i, g in enumerate(groups):
        if i not in keep and not any(m.get("fixed") for m in g):
            continue
        tune = tops.get(i) if lead[i] else None
        low = min(g, key=lambda m: (m["string"], m["fret"]))
        for m in g:
            role = "lead" if m is tune else "bass" if m is low and len(g) <= 2 and m["string"] <= 2 and lead[i] is False else "chord"
            out.append({**m, "role": role})
    return out


# How much each clue says a note belongs to a lead guitar and not to the chords behind it. Fitted on GuitarSet players
# 00 to 03, chords and solo mixed together and transcribed by this app; checked on 04 and 05 with tests/bench_blend.py.
CLUES = {"alone": 2.51, "pair": 0.57, "many": -0.43, "top": 0.22, "line": 0.91, "off": 2.14, "high": 1.11, "off_around": -1.66}
BASE = -2.4
LEAD, HOLD, ROOM = 0.25, 0.35, 0.3
SPAN, WIDE = 1.6, 8.0


def leadness(groups, at, tun):
    """For every note, 0 to 1: how likely a lead guitar plays it."""
    tops = line(groups, at, tun)
    when = [g[0]["t"] for g in groups]
    off = [[n["midi"] not in chord_tones(at, n["t"], tun) for n in g] for g in groups]
    out = []
    for i, g in enumerate(groups):
        a, b = bisect_left(when, when[i] - SPAN), bisect_left(when, when[i] + SPAN)
        around = [n["midi"] for h in groups[a:b] for n in h]
        mid, odd = median(around), [x for h in off[a:b] for x in h]
        base = (BASE + CLUES["off_around"] * sum(odd) / len(odd) + CLUES["alone"] * (len(g) == 1)
                + CLUES["pair"] * (len(g) == 2) + CLUES["many"] * (len(g) >= 4))
        high = max(n["midi"] for n in g)
        out.append([1 / (1 + exp(-(base + CLUES["top"] * (n["midi"] == high) + CLUES["line"] * (n is tops.get(i))
                                   + CLUES["off"] * o + CLUES["high"] * (n["midi"] - mid) / 12)))
                    for n, o in zip(g, off[i])])
    return out


def tune_here(groups, p):
    """For every moment, whether a lead guitar is playing around it at all. A tune moves by step. The ringing top notes
    of a strummed part keep coming back to the same one or two pitches."""
    when = [g[0]["t"] for g in groups]
    top = [max(zip(x, (n["midi"] for n in g))) for g, x in zip(groups, p)]
    out = []
    for t in when:
        hits = [m for x, m in top[bisect_left(when, t - WIDE):bisect_left(when, t + WIDE)] if x >= 0.5]
        if len(hits) < 6:
            out.append(False)
            continue
        steps = sum(1 <= abs(b - a) <= 4 for a, b in zip(hits, hits[1:])) / (len(hits) - 1)
        same = sum(c for _, c in Counter(hits).most_common(2)) / len(hits)
        out.append(0.23 + 10.9 * steps - 9.1 * same > 0)
    return out


def one_part(notes, at, fret, tun=(40, 45, 50, 55, 59, 64)):
    """The part one player would choose from everything heard. `at(t)` is the chord shape held at that time, and `fret`
    puts notes back on the neck once the choice is made. Where a lead plays over chords the lead comes first, with the
    chords let in when the line pauses or the same hand can hold them. Anywhere else, everything stays."""
    groups = fretting.group(notes)
    if not groups:
        return []
    p = leadness(groups, at, tun)
    when = [g[0]["t"] for g in groups]
    tune, here = [max(x) >= 0.5 for x in p], tune_here(groups, p)
    hits = [i for i, x in enumerate(tune) if x]
    keep = []
    for i, g in enumerate(groups):
        if not here[i]:
            keep += g
            continue
        k = bisect_left(hits, i)
        before = when[i] - when[hits[k - 1]] if k else 9.0
        k += tune[i]
        after = when[hits[k]] - when[i] if k < len(hits) else 9.0
        mine = [n for n, x in zip(g, p[i]) if x >= LEAD or n.get("fixed")]
        if not mine:
            keep += g if min(before, after) >= ROOM else []
            continue
        keep += mine
        if min(before, after) >= HOLD:                    # time to hold part of the chord under the line
            f = [n["fret"] for n in mine if n["fret"]]
            low = min(n["string"] for n in mine)
            keep += [n for n in g if n not in mine and n["string"] < low and (not n["fret"] or not f or max(abs(n["fret"] - x) for x in f) <= 3)]
    return one_guitar(fret(sorted(keep, key=lambda n: (n["t"], n["midi"]))))


def styles(strk, bars):
    """What the picking hand is doing, bar by bar, joined into runs."""
    runs = []
    for k in range(len(bars)):
        rows = [s for s in strk if s["bar"] == k]
        if not rows:
            kind = "rest"
        else:
            c = Counter(s["kind"] for s in rows)
            strum = c["strum"] / len(rows)
            kind = "strum" if strum >= 0.8 else "pick" if strum <= 0.15 else "both"
        if runs and (runs[-1]["kind"] == kind):
            runs[-1]["last"] = k
        else:
            runs.append({"kind": kind, "first": k, "last": k})
    return runs


FINGER = {0: "p", 1: "p", 2: "p", 3: "i", 4: "m", 5: "a"}


def right_hand(strk, sub):
    """Which way the pick goes on single notes, and which finger takes each string when notes are pinched together."""
    for s in strk:
        if s["kind"] == "strum":
            continue
        ss = s["strings"]
        if len(ss) == 2 and ss[1] - ss[0] > 1:        # a pinch: pick or thumb below, a finger above
            s["pinch"] = [FINGER[x] for x in ss]
    return strk
