"""Chords, key, tuning and capo."""
from __future__ import annotations
import contextlib
import io
from bisect import bisect_left
from collections import defaultdict

import numpy as np

from . import shapes
from .config import NOTE_NAMES, TUNINGS
from .fretting import group

STANDARD = TUNINGS["Standard"]


def recognise(path):
    from lv_chordia.chord_recognition import chord_recognition
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        return [{"start": c["start_time"], "end": c["end_time"], "label": c["chord"]}
                for c in chord_recognition(str(path))]


def snap(chords, bars):
    """Move changes to the nearest beat and drop anything shorter than a beat."""
    beats = np.array([b for bar in bars for b in bar["beats"]] + [bars[-1]["end"]])
    lab = []
    for a, b in zip(beats[:-1], beats[1:]):
        w = defaultdict(float)
        for c in chords:
            o = min(b, c["end"]) - max(a, c["start"])
            if o > 0:
                w[c["label"]] += o
        lab.append(max(w, key=w.get) if w else "N")
    out = []
    for a, b, l in zip(beats[:-1], beats[1:], lab):
        if out and out[-1]["label"] == l:
            out[-1]["end"] = float(b)
        else:
            out.append({"start": float(a), "end": float(b), "label": l})
    return out


def key_name(t, mode):
    """'home' is the matching major key in fifths from C. It decides between sharps and flats."""
    n, p = shapes.spell(t % 12, -5 if mode == "major" else -3)
    return {"name": f"{n} {mode}", "home": p if mode == "major" else p - 3}


def find_key(chords):
    """Best major or minor key for the chords, weighted by how long they last."""
    pc = np.zeros(12)
    tri = np.zeros((12, 2))
    for c in chords:
        p = shapes.parse(c["label"])
        if not p:
            continue
        d = c["end"] - c["start"]
        for x in shapes.tones(p[0], p[1]):
            pc[x] += d
        pc[p[0]] += d
        tri[p[0], int(3 in shapes.QUALITIES[p[1]])] += d
    if pc.sum() == 0:
        return {"tonic": 0, "mode": "major", "name": "C major", "home": 0}
    first = next((shapes.parse(c["label"]) for c in chords if shapes.parse(c["label"])), None)
    last = next((shapes.parse(c["label"]) for c in reversed(chords) if shapes.parse(c["label"])), None)
    best = None
    for t in range(12):
        for mode, scale in (("major", (0, 2, 4, 5, 7, 9, 11)), ("minor", (0, 2, 3, 5, 7, 8, 10))):
            s = sum(pc[(t + i) % 12] for i in scale) / pc.sum()
            s += 0.45 * tri[t, int(mode == "minor")] / tri.sum() + 0.12 * tri[t, int(mode == "major")] / tri.sum()
            s += 0.03 * (first and first[0] == t) + 0.05 * (last and last[0] == t)
            if best is None or s > best[0]:
                best = (s, t, mode)
    _, t, mode = best
    return {"tonic": t, "mode": mode, **key_name(t, mode)}


def tuning_cents(y, sr):
    import librosa
    return float(librosa.estimate_tuning(y=y, sr=sr, n_fft=8192, resolution=0.01)) * 100


# Fitted on GuitarSet players 00-03 as recorded, and moved up and down as if played with a capo or a lower tuning.
# Standard with no capo costs nothing, so anything else has to be earned.
SETUP = {"open": 2.4, "movable": 0.6, "lowest": 13.0, "under": 1.3, "too_low": 2.3, "capo": 0.5, "capo_fret": 0.04}
DOWN = {"Standard": 0, "Half step down": 0.45, "Whole step down": 0.66, "Drop D": 0.72,
        "Drop D, half step down": 1.1, "Drop C": 1.3, "Two whole steps down": 0.84}


def setups(chords, notes):
    """Rank tuning and capo combinations. Returns best first with a readable reason."""
    dur, count, rung = defaultdict(float), defaultdict(int), defaultdict(lambda: defaultdict(int))
    midis = np.array([n["midi"] for n in notes if n.get("conf", 1) > 0.45])
    # Bass guitar leaks in as a lone low pitch. A guitar tuned that low also plays the fifth above it.
    for m in range(24, 39):
        if (midis == m).any() and np.sum(midis == m + 7) < 0.2 * np.sum(midis == m):
            midis = midis[midis != m]
    strums = [g for g in group([n for n in notes if n.get("conf", 1) > 0.6]) if len(g) >= 3]
    at = [g[0]["t"] for g in strums]
    for c in chords:
        p = shapes.parse(c["label"])
        if p:
            dur[p[:2]] += c["end"] - c["start"]
            for g in strums[bisect_left(at, c["start"] - 0.05):bisect_left(at, c["end"] - 0.05)]:
                count[p[:2]] += 1
                for m in {n["midi"] for n in g}:
                    rung[p[:2]][m] += 1
    tot, played, w = sum(dur.values()) or 1, sum(count.values()), SETUP

    def same(k, shape, up):
        """How alike the strums of a chord are to a shape moved up by `up`: 1 is note for note."""
        want = {STANDARD[s] + up + f for s, f in enumerate(shape) if f is not None}
        both = sum(rung[k][m] for m in want) / count[k]
        return both / (sum(rung[k].values()) / count[k] + len(want) - both)

    def as_barre(k):
        """The same for the plain barre chords of that name, with the root on either low string."""
        at_fret = [((k[0] - 4 - 5 * s) % 12, t[k[1]]) for s, t in shapes.MOVABLE.items() if k[1] in t]
        return max((same(k, t, f) for f, t in at_fret if f), default=0)
    barre = {k: as_barre(k) for k in count}
    res = []
    for tn, tun in TUNINGS.items():
        for capo in range(0, 8 if tn == "Standard" else 1):
            low, sh = tun[0] + capo, capo + tun[1] - 45
            under = float(np.mean(midis < low)) if len(midis) else 0
            lowest = float(np.mean(midis == low)) if len(midis) else 0
            opened = sum(d for (r, q), d in dur.items() if ((r - sh) % 12, q) in shapes.OPEN) / tot
            # The chord name fits an open shape somewhere for any song. What counts is whether the strums ring at that
            # shape's own pitches, not at a barre chord's. E and A shapes say less: a barre sounds exactly the same.
            fit = [0.0, 0.0]
            for k, n in count.items():
                v, easy = shapes.OPEN.get(((k[0] - sh) % 12, k[1])), (k[0] - sh) % 12 in (4, 9)
                if v and (x := same(k, v, sh)) > max(0.35, (0.99 if easy else 0.8) * barre[k]):
                    fit[easy] += x * n / (played + 8)
            score = w["open"] * fit[0] + w["movable"] * fit[1] + w["lowest"] * min(lowest, 0.04)
            score -= w["under"] * under + w["too_low"] * min(1, under / 0.01) + DOWN[tn]
            score -= w["capo"] + w["capo_fret"] * capo if capo else 0
            why = f"{opened * 100:.0f}% of the song fits open chord shapes"
            if under > 0.01:
                why += f", {under * 100:.0f}% of notes are too low"
            res.append({"tuning": tn, "strings": tun, "capo": capo, "score": round(score, 3), "why": why, "low": round(under, 3)})
    if min(r["low"] for r in res) > 0.03:            # tuned lower than anything here: a capo would only make it worse
        res = [r for r in res if r["capo"] == 0]
    res.sort(key=lambda r: -r["score"])
    a, b = res[:2]
    if a["score"] - b["score"] < 0.2:                # this close, the first is right only about half the time
        a["why"] += f". A close call with {b['tuning'].lower()}" + (f", capo {b['capo']}" if b["capo"] else "")
    return res


# ---- Second opinion: the chord model's answer, the bass line and the band's notes, weighed together ----
FAMILY = ("maj", "min", "7", "min7", "maj7", "sus4", "sus2", "7sus4", "add9", "5", "dim")
COMPLEX = {"maj": 0, "min": 0, "7": .05, "min7": .045, "maj7": .05, "sus4": .03, "sus2": .045, "7sus4": .045,
           "add9": .06, "5": .13, "dim": .08}
MIX = {"chroma": 0.6, "notes": 0.7, "bass": 0.22, "model_root": 0.20, "model_quality": 0.07, "change": 0.30}


def beat_features(stems, sr, bars):
    """Per beat: how strong each of the 12 notes is, and which note the bass plays."""
    import librosa
    hop = 1024
    band = stems["guitar"] + 0.8 * stems["piano"] + 0.6 * stems["other"]
    up = np.abs(librosa.cqt(band, sr=sr, hop_length=hop, fmin=librosa.midi_to_hz(40), n_bins=48, bins_per_octave=12))
    lo = np.abs(librosa.cqt(stems["bass"], sr=sr, hop_length=hop, fmin=librosa.midi_to_hz(24), n_bins=36, bins_per_octave=12))
    glo = up[:22].copy()                              # where the bass rests, the guitar's lowest strings name the root
    glo *= np.linspace(1.0, 0.35, 22)[:, None]
    edges = [b for bar in bars for b in bar["beats"]] + [bars[-1]["end"]]
    C, B, G = [], [], []
    fold = lambda v, first: np.array([v[(np.arange(len(v)) + first) % 12 == p].sum() for p in range(12)])
    for a, z in zip(edges[:-1], edges[1:]):
        i = int(a * sr / hop)
        j = max(i + 2, int(z * sr / hop))
        u, l = up[:, i:j], lo[:, i:j]
        C.append(fold(np.sqrt(u.mean(1)), 40) if u.size else np.zeros(12))
        B.append(fold(l.mean(1), 24) if l.size else np.zeros(12))
        G.append(fold(glo[:, i:j].mean(1), 40) if u.size else np.zeros(12))
    B, G = np.array(B), np.array(G)
    rest = B.max(1) < 0.12 * (np.quantile(B.max(1), .9) + 1e-9)
    if rest.any() and G.max() > 0:
        B[rest] = G[rest] / (np.quantile(G.max(1), .9) + 1e-9) * (np.quantile(B.max(1), .9) + 1e-9)
    return {"chroma": np.round(C, 4).tolist(), "bass": np.round(B, 4).tolist()}


def share(S, V, beats, k=6, weight=0.5):
    """Songs repeat. Let each bar borrow evidence from the bars that sound most like it, so a clear second
    verse helps name the chords in a quiet first one."""
    at = {}
    for i, (b, q, _) in enumerate(beats):
        at.setdefault(b["i"], []).append(i)
    usual = int(np.bincount([len(ix) for ix in at.values()]).argmax()) if at else 0     # one odd bar must not switch this off
    full = {b: ix for b, ix in at.items() if len(ix) == usual}
    keys = list(full)
    if len(keys) < 8:
        return S
    M = np.stack([V[full[b]].ravel() for b in keys])
    M = M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-9)
    sim = M @ M.T
    np.fill_diagonal(sim, -1)
    out = S.copy()
    for r, b in enumerate(keys):
        near = [c for c in np.argsort(-sim[r])[:k] if sim[r, c] > 0.9]
        if near:
            out[full[b]] = (1 - weight) * S[full[b]] + weight * np.mean([S[full[keys[c]]] for c in near], axis=0)
    return out


def fuse(chords, feats, bars, notes=(), mix=None):
    m = {**MIX, **(mix or {})}
    beats = [(b, k, t) for b in bars for k, t in enumerate(b["beats"])]
    C, B = np.array(feats["chroma"]), np.array(feats["bass"])
    n = min(len(beats), len(C))
    if not n:
        return snap(chords, bars)
    labels = [(r, q) for r in range(12) for q in FAMILY]
    T = np.zeros((len(labels), 12))
    for i, (r, q) in enumerate(labels):
        for x in shapes.tones(r, q):
            T[i, x] = 1
        T[i, r] = 1.15
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    X = np.maximum(0, C[:n] - np.quantile(C[:n], 0.25, axis=1, keepdims=True))
    level = X.sum(1)
    X = X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-9)
    root = np.array([r for r, _ in labels])
    S = m["chroma"] * X @ T.T - np.array([COMPLEX[q] for _, q in labels])
    heard, edges = np.zeros((n, 12)), np.array([b[2] for b in beats[:n]] + [beats[n - 1][0]["end"]])
    for x in notes:                                  # the guitar notes, by how long and how surely they sound
        a, z = x["t"] + 0.03, x["t"] + min(x["d"], 1.5)
        for i in range(max(0, int(np.searchsorted(edges, a, "right")) - 1), min(n, int(np.searchsorted(edges, z)))):
            heard[i, x["midi"] % 12] += max(0.0, min(z, edges[i + 1]) - max(a, edges[i])) * x["conf"]
    heard = np.sqrt(heard)
    has = heard.max(1) > 0
    S += m["notes"] * (heard / (np.linalg.norm(heard, axis=1, keepdims=True) + 1e-9)) @ T.T * has[:, None]
    bp = B[:n] / (B[:n].max(1, keepdims=True) + 1e-9)
    loud = B[:n].max(1) > 0.12 * (np.quantile(B[:n].max(1), .9) + 1e-9)
    S += m["bass"] * bp[:, root] * loud[:, None]
    quiet = level < 0.08 * (np.quantile(level, .9) + 1e-9)
    snapped, model = snap(chords, bars), []
    for i in range(n):
        t = beats[i][2] + 0.05
        c = next((c for c in snapped if c["start"] <= t < c["end"]), None)
        model.append(shapes.parse(c["label"]) if c else None)
        if model[-1]:
            r, q, b = model[-1]
            S[i] += m["model_root"] * (root == r)
            S[i] += 0.5 * m["model_root"] * (root == b) * (b != r)
            minor = 3 in shapes.QUALITIES[q]
            S[i] += m["model_quality"] * np.array([rr == r and (3 in shapes.QUALITIES[qq]) == minor for rr, qq in labels])
    S = share(S, np.hstack([X, heard / (np.linalg.norm(heard, axis=1, keepdims=True) + 1e-9)]), beats[:n])
    cost, back = S[0].copy(), []
    for i in range(1, n):
        bar, k, _ = beats[i]
        half = len(bar["beats"]) == 4 and k == 2
        pen = m["change"] * (1.0 if k == 0 else 1.25 if half else 1.9)
        j = int(np.argmax(cost))
        stay = cost >= cost[j] - pen
        back.append(np.where(stay, np.arange(len(labels)), j))
        cost = np.where(stay, cost, cost[j] - pen) + S[i]
    k, path = int(np.argmax(cost)), []
    for b in reversed(back):
        path.append(k)
        k = int(b[k])
    path = [k] + path[::-1]
    ends = [b[2] for b in beats[1:n]] + [beats[n - 1][0]["end"] if n == len(beats) else beats[n][2]]
    out = []
    for i in range(n):
        r, q = labels[path[i]]
        lab = "N" if quiet[i] and model[i] is None else f"{NOTE_NAMES[r]}:{q}"
        if out and out[-1]["label"] == lab:
            out[-1]["end"] = ends[i]
        else:
            out.append({"start": beats[i][2], "end": ends[i], "label": lab, "i": i})
    for c in out:                                    # a steady bass note that is not the root makes a slash chord
        i = c.pop("i")
        z = i + max(1, sum(c["start"] <= b[2] < c["end"] for b in beats[:n]))
        p = shapes.parse(c["label"])
        if p and loud[i:z].mean() > 0.6:
            w = bp[i:z].mean(0)
            b = int(np.argmax(w))
            if b != p[0] and b in shapes.tones(p[0], p[1]) and w[p[0]] < 0.35 * w[b]:
                c["label"] += "/" + NOTE_NAMES[b]
    return out
