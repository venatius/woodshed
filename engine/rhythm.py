"""Beats, bars and the grid the tab is written on."""
from __future__ import annotations
from bisect import bisect_right
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=1)
def _tracker():
    from beat_this.inference import Audio2Beats
    return Audio2Beats(checkpoint_path="final0", device="cpu", dbn=False)


def track(y, sr):
    a, b = _tracker()(np.asarray(y, dtype=np.float32), sr)
    beats, downs = (a, b) if len(a) >= len(b) else (b, a)
    return clean(np.asarray(beats, float), np.asarray(downs, float), len(y) / sr)


def clean(beats, downs, duration):
    """Fill gaps, extend to both ends, and number the beats into bars."""
    if len(beats) < 4:
        beats = np.arange(0, duration, 0.5)
        downs = beats[::4]
    step = float(np.median(np.diff(beats)))
    out, blank = [beats[0]], []
    for b in beats[1:]:
        gap = b - out[-1]
        if gap < 0.55 * step:
            continue
        k = int(round(gap / step))
        if gap >= 12 * step:
            blank.append((out[-1] + step, b))        # no beat was heard here, so these are only counted through
        if k > 1:
            out += [out[-1] + gap * i / k for i in range(1, k)]
        out.append(b)
    while out[0] - step > -0.25 * step:
        out.insert(0, out[0] - step)
    out[0] = max(0.0, out[0])
    while out[-1] + step < duration:
        out.append(out[-1] + step)
    out = np.array(out)
    is_down = np.zeros(len(out), bool)
    for d in downs:
        i = int(np.argmin(np.abs(out - d)))
        if abs(out[i] - d) < 0.3 * step:
            is_down[i] = True
    idx = np.flatnonzero(is_down)
    gaps = np.diff(idx)
    gaps = gaps[(gaps >= 2) & (gaps <= 7)]
    meter = int(np.bincount(gaps).argmax()) if len(gaps) else 4
    if meter == 2:
        meter = 4
    # Best phase, allowed to change only when several downbeats in a row agree.
    n = len(out)
    cost = np.full((n, meter), np.inf)
    back = np.zeros((n, meter), int)
    local = lambda i, p: (0 if (p == 0) == is_down[i] else 1.0)
    cost[0] = [local(0, p) for p in range(meter)]
    for i in range(1, n):
        for p in range(meter):
            q = (p - 1) % meter
            best, frm = cost[i - 1][q], q
            jump = cost[i - 1] + 3.5
            j = int(np.argmin(jump))
            if jump[j] < best:
                best, frm = jump[j], j
            cost[i][p] = best + local(i, p)
            back[i][p] = frm
    p = int(np.argmin(cost[-1]))
    phase = [0] * n
    for i in range(n - 1, -1, -1):
        phase[i] = p
        p = back[i][p]
    bars, cur = [], []
    for i in range(n):
        if phase[i] == 0 and cur:
            bars.append(cur)
            cur = []
        cur.append(float(out[i]))
    if cur:
        bars.append(cur)
    res = []
    for k, b in enumerate(bars):
        end = bars[k + 1][0] if k + 1 < len(bars) else min(duration, b[-1] + step)
        res.append({"i": k, "start": round(b[0], 4), "end": round(end, 4), "beats": [round(x, 4) for x in b],
                    **({"loose": True} if any(b[0] < z and end > a for a, z in blank) else {})})
    return {"bpm": round(60 / step, 1), "meter": meter, "bars": res}


def subdivision(bars, onsets):
    """4 when the part sits on sixteenths, 3 for triplets or a shuffle."""
    edges = np.array([b for bar in bars for b in bar["beats"]] + [bars[-1]["end"]])
    fr = []
    for t in onsets:
        i = np.searchsorted(edges, t, "right") - 1
        if 0 <= i < len(edges) - 1:
            fr.append((t - edges[i]) / (edges[i + 1] - edges[i]))
    fr = np.array(fr)
    off = fr[(fr > 0.12) & (fr < 0.88)]
    if len(off) < 20:
        return 4
    err = lambda g: np.mean(np.min(np.abs(off[:, None] - np.array(g)[None]), axis=1))
    return 3 if err([1 / 3, 2 / 3]) < 0.6 * err([0.25, 0.5, 0.75]) else 4


def place(bars, t, sub=4):
    """Time to (bar index, slot in bar, how far off the grid in slots)."""
    lo, hi = 0, len(bars) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if bars[mid]["start"] <= t + 1e-6:
            lo = mid
        else:
            hi = mid - 1
    b = bars[lo]
    e = b["beats"] + [b["end"]]
    k = max(0, min(len(b["beats"]) - 1, bisect_right(e, t) - 1))
    x = (k + (t - e[k]) / max(1e-3, e[k + 1] - e[k])) * sub
    s = int(round(x))
    if s >= len(b["beats"]) * sub and lo + 1 < len(bars):
        return lo + 1, 0, x - s
    return lo, max(0, min(s, len(b["beats"]) * sub - 1)), x - s


def slot_time(bar, slot, sub=4):
    e = bar["beats"] + [bar["end"]]
    k = min(slot // sub, len(bar["beats"]) - 1)
    return e[k] + (e[k + 1] - e[k]) * (slot - k * sub) / sub
