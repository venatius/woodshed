"""Find the sections of a song and give them names a player would use."""
from __future__ import annotations
import re
from collections import Counter

import numpy as np

from . import shapes


DEBUG = False


def _norm(s):
    return re.sub(r"[^\w ]", "", s.lower()).strip()


def bar_features(stems, sr, bars):
    import librosa
    band = stems["guitar"] + stems["other"] + stems["piano"] + stems["bass"]
    hop = 2048
    ch = librosa.feature.chroma_cqt(y=band, sr=sr, hop_length=hop)
    mf = librosa.feature.mfcc(y=band + stems["drums"], sr=sr, hop_length=hop, n_mfcc=10)[1:]
    ft = lambda t: max(0, int(t * sr / hop))
    C, M, E = [], [], []
    for b in bars:
        a, z = ft(b["start"]), max(ft(b["start"]) + 1, ft(b["end"]))
        C.append(ch[:, a:z].mean(1) if a < ch.shape[1] else np.zeros(12))
        M.append(mf[:, a:z].mean(1) if a < mf.shape[1] else np.zeros(9))
        i = max(0, int(b["start"] * sr))
        j = max(i + 1, int(b["end"] * sr))
        E.append([np.sqrt(np.mean(stems[s][i:j] ** 2) + 1e-10) if i < len(stems[s]) else 1e-5
                  for s in ("vocals", "drums", "guitar", "bass")])
    C, M, E = np.array(C), np.array(M), np.array(E)
    E = E / (np.percentile(E, 95, axis=0) + 1e-9)
    z = lambda X: (X - X.mean(0)) / (X.std(0) + 1e-6)
    C = C / (np.linalg.norm(C, axis=1, keepdims=True) + 1e-9)
    return C, z(M), np.clip(E, 0, 1.3)


def chord_rows(chords, bars):
    """24 numbers per bar: the chord notes in its first and second half."""
    out = np.zeros((len(bars), 24))
    for k, b in enumerate(bars):
        mid = (b["start"] + b["end"]) / 2
        for h, (a, z) in enumerate(((b["start"], mid), (mid, b["end"]))):
            for c in chords:
                o = min(z, c["end"]) - max(a, c["start"])
                p = shapes.parse(c["label"]) if o > 0.05 else None
                if p:
                    for x in shapes.tones(p[0], p[1]):
                        out[k, 12 * h + x] += o
                    out[k, 12 * h + p[0]] += 0.6 * o
    return out / (np.linalg.norm(out, axis=1, keepdims=True) + 1e-9)


def sections(stems, sr, bars, lyrics, chords=()):
    n = len(bars)
    if n < 8:
        return [{"name": "Song", "label": "Song", "first": 0, "last": n - 1, "start": bars[0]["start"], "end": bars[-1]["end"]}]
    C, M, E = bar_features(stems, sr, bars)
    loud = {k: float(np.sqrt(np.mean(np.square(v)))) for k, v in stems.items()}
    sung = loud.get("vocals", 0) > 0.03 * (sum(v * v for v in loud.values()) ** 0.5 + 1e-9)      # else only leakage
    if len(chords):
        C = chord_rows(chords, bars)
    # Chords loop every two or four bars, so compare stretches of four bars, not single ones.
    loop = np.stack([C[np.arange(i, i + 4) % n if i + 4 > n else np.arange(i, i + 4)].mean(0) for i in range(n)])
    back4 = np.stack([C[max(0, i - 4):max(1, i)].mean(0) for i in range(n)])
    F = np.hstack([1.6 * C, 0.35 * M, 1.4 * E])
    D = np.linalg.norm(F[:, None] - F[None], axis=2)
    S = np.exp(-(D / np.median(D)) ** 2)
    # Novelty: how different the four bars before are from the four after.
    nov = np.zeros(n)
    for i in range(2, n - 1):
        w = min(4, i, n - i)
        nov[i] = S[i - w:i, i - w:i].mean() + S[i:i + w, i:i + w].mean() - 2 * S[i - w:i, i:i + w].mean()
    turn = np.linalg.norm(loop - back4, axis=1)
    turn[0] = 0
    nov += 1.1 * turn / (np.percentile(turn, 95) + 1e-9)
    nov[:2] = 0
    starts = [(l["start"], _norm(l["text"])) for l in lyrics]
    rep = Counter(t for _, t in starts)
    bar_of = lambda t: max(0, int(np.searchsorted([b["start"] for b in bars], t, "right")) - 1)
    # Bars where a repeated lyric block starts are good places for a boundary.
    for k, (t, x) in enumerate(starts):
        prev = starts[k - 1][1] if k else ""
        if rep[x] >= 2 and (not k or rep[prev] < 2):
            j = bar_of(t + 0.6)
            nov[j] += 0.25
    best = np.full(n + 1, -1e9)
    best[0] = 0
    frm = np.zeros(n + 1, int)
    for e in range(1, n + 1):
        for s in range(max(0, e - 24), e):
            L = e - s
            pen = 0.42 + (2.5 if L < 4 else 0.12 if L % 4 else 0) + (0.05 * (L - 16) if L > 16 else 0)
            v = best[s] + (nov[s] if s else 0) - pen
            if v > best[e]:
                best[e], frm[e] = v, s
    cuts, e = [], n
    while e > 0:
        cuts.append((int(frm[e]), e))
        e = frm[e]
    cuts.reverse()
    lyr = [set() for _ in cuts]
    for t, x in starts:
        b = bar_of(t + 1.0)                       # singers often start just before the bar
        for k, (a, z) in enumerate(cuts):
            if a <= b < z:
                lyr[k].add(x)
    if DEBUG:
        print([(a + 1, z) for a, z in cuts], [f"{i + 1}:{v:.1f}" for i, v in enumerate(nov) if v > .5])
    info = []
    for k, (a, z) in enumerate(cuts):
        info.append({"a": a, "z": z, "vox": bool(lyr[k]) if starts else sung and E[a:z, 0].mean() > 0.22, "e": E[a:z].mean(),
                     "rep": np.mean([rep[x] >= 2 for x in lyr[k]]) if lyr[k] else 0, "lyr": lyr[k],
                     "c": C[a:z].mean(0), "m": M[a:z].mean(0), "gtr": E[a:z, 2].mean()})
    names = [""] * len(info)
    vox = [k for k, s in enumerate(info) if s["vox"]]
    # Sung parts that share their chords belong together. The family with the most repeated words is the chorus.
    unit = lambda v: v / (np.linalg.norm(v) + 1e-9)
    fam = []
    for k in vox:
        near = next((f for f in fam if max(unit(info[j]["c"]) @ unit(info[k]["c"]) for j in f) > 0.945), None)
        near.append(k) if near else fam.append([k])
    mark = lambda f: (sum(info[k]["rep"] * len(info[k]["lyr"]) for k in f) / (sum(len(info[k]["lyr"]) for k in f) + 1)
                      + 0.5 * np.mean([info[k]["e"] for k in f]) + 0.15 * min(3, len(f)) + 0.2 * (f[0] != vox[0]))
    chorus = max(fam, key=mark) if len(fam) > 1 else []
    if len(fam) == 1:                             # the same chords all the way: go by words, then by loudness
        chorus = [k for k in vox if info[k]["rep"] >= 0.5 and len(info[k]["lyr"]) >= 2]
        top = max(info[k]["e"] for k in vox)
        chorus = chorus or [k for k in vox if info[k]["e"] > 0.93 * top and info[vox[0]]["e"] < 0.8 * top]
        if len(chorus) > 0.7 * len(vox):
            chorus = []
    if DEBUG:
        print([[info[k]["a"] + 1 for k in f] for f in fam], [round(float(mark(f)), 2) for f in fam],
              np.round([[unit(x["c"]) @ unit(y["c"]) for x in info] for y in info], 2))
    first, pre = next((f for f in fam if vox[0] in f), []), []
    for k in reversed(vox):                       # neither verse nor chorus, and leading into a chorus
        if k not in first and k not in chorus and (k + 1 in chorus or k + 1 in pre):
            pre.append(k)
    verse_ref = next((info[k]["c"] for k in vox if k not in chorus), None)
    for k, s in enumerate(info):
        if k in chorus:
            names[k] = "Chorus"
        elif k in pre:
            names[k] = "Pre-chorus"
        elif s["vox"]:
            sim = float(s["c"] @ verse_ref / (np.linalg.norm(s["c"]) * np.linalg.norm(verse_ref) + 1e-9))
            late = s["a"] > 0.5 * n
            names[k] = "Bridge" if late and sim < 0.9 and not s["rep"] else "Verse"
        elif not any(j < k for j in vox):
            names[k] = "Intro"
        elif not any(j > k for j in vox):
            names[k] = "Outro"
        else:
            names[k] = "Solo" if s["a"] > 0.4 * n and s["z"] - s["a"] >= 6 and s["gtr"] > 0.6 else "Break"
    merged = []
    for nm, s in zip(names, info):
        same = merged and merged[-1]["name"] == nm
        if same and (nm in ("Intro", "Outro", "Break", "Solo") or s["z"] - merged[-1]["first"] <= (24 if nm == "Chorus" else 16)):
            merged[-1]["last"] = s["z"] - 1
        else:
            merged.append({"name": nm, "first": s["a"], "last": s["z"] - 1})
    tot, seen = Counter(m["name"] for m in merged), Counter()
    for m in merged:
        seen[m["name"]] += 1
        m["label"] = m["name"] + (f" {seen[m['name']]}" if tot[m["name"]] > 1 else "")
        m["start"], m["end"] = bars[m["first"]]["start"], bars[m["last"]]["end"]
    return merged
