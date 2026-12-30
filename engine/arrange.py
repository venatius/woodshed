"""Easy versions and the solo fingerstyle arrangement."""
from __future__ import annotations
import numpy as np

from . import fretting, shapes
from .rhythm import place, slot_time


def chord_at(chords, t):
    return next((c for c in chords if c["start"] - 0.03 <= t < c["end"] - 0.03), None)


def ease(notes, bars, sub, shape_at=None, tuning=None, capo=0):
    """Every beat, the two strongest notes between beats, at most three strings at once, no hard techniques.
    A strum becomes three strings of the simplest shape for its chord."""
    slots, late = {}, {}
    for n in notes:
        b, s, _ = place(bars, n["t"], sub)
        (late if sub == 4 and s % 2 else slots).setdefault((b, s), []).append(n)
    for (b, s), g in late.items():                # an off-beat sixteenth only counts when its eighth is empty
        slots.setdefault((b, s - 1), g)
    between = {}
    for (b, s), g in slots.items():
        if s % sub:
            between.setdefault(b, []).append((max(n["conf"] + 0.3 * min(1.0, n["d"]) for n in g) + 0.1 * len(g), s))
    drop = {(b, s) for b, row in between.items() for _, s in sorted(row, reverse=True)[max(2, len(bars[b]["beats"]) // 2):]}
    out = []
    for (b, s), g in sorted(slots.items()):
        if (b, s) in drop:
            continue
        g = sorted({n["midi"]: n for n in sorted(g, key=lambda n: n["conf"])}.values(), key=lambda n: n["midi"])
        t, weak = slot_time(bars[b], s, sub), {"weak": True} if s % sub else {}
        sh = shape_at(t + 0.02) if shape_at and len(g) >= 3 else None
        if sh:
            on = [(tuning[q] + capo + f, q, f) for q, f in enumerate(sh) if f is not None]
            top = min(range(2, len(on)), key=lambda k: abs(on[k][0] - g[-1]["midi"]))
            pick = [on[0], on[top - 1], on[top]] if g[0]["midi"] < 55 and top > 1 else on[top - 2:top + 1]
            much = {k: max(n[k] for n in g) for k in ("d", "vel", "conf")}
            out += [{"t": round(t, 4), **much, "d": max(much["d"], 0.2), "midi": m, "lock": (q, f), **weak} for m, q, f in pick]
            continue
        if len(g) > 3:
            g = [g[0]] + sorted(g[1:], key=lambda n: -n["conf"])[:2]
        out += [{"t": round(t, 4), "d": max(n["d"], 0.2), "midi": n["midi"] + n.get("bend", 0), "vel": n["vel"],
                 "conf": n["conf"], **weak} for n in g]
    return out


def gather(notes, tuning, capo, reach=5, near=4.0):
    """Between strums near the nut, a phrase that climbs out of reach is played an octave lower, so the hand can stay.
    The whole phrase moves, which keeps its tune. Phrases with no strum close by stay where they are."""
    top, low = tuning[-1] + capo + reach, tuning[0] + capo
    out, run, strum = [], [], None

    def close(after):
        if run:
            by = min(run[0][0]["t"] - strum if strum is not None else near, after - run[-1][0]["t"] if after is not None else near)
            hi = max(n["midi"] for g in run for n in g)
            down = 12 if hi > top and by < near else 0
            for g in run:
                seen = set()
                for n in g:
                    m = n["midi"] - down if n["midi"] - down >= low else n["midi"]
                    if m not in seen:
                        seen.add(m)
                        out.append({**n, "midi": m})
        run.clear()
    for g in fretting.group(notes):
        t = g[0]["t"]
        if any(n.get("lock") for n in g):
            close(t)
            out.extend(g)
            strum = t
            continue
        if run and t - run[-1][0]["t"] > 1.5:
            close(None)
        run.append(g)
    close(None)
    return out


def simplest(cands):
    """The shape a beginner would reach for: near the nut, few fingers, no barre."""
    def effort(v):
        n, barre = shapes.fingers_needed(v)
        on, fr = [s for s, f in enumerate(v) if f is not None], [f for f in v if f]
        if len(fr) <= 4:                              # four fingers reach these one by one, as in an open D
            n, barre = len(fr), False
        gaps = on[-1] - on[0] + 1 - len(on)           # a silent string in the middle is hard to strum past
        wide = max(fr, default=0) - min(fr, default=0) > 2
        return n + 2.5 * barre + 0.5 * max(fr, default=0) + 3 * gaps + 1.5 * wide + 0.15 * on[0] + 1.3 * (5 - on[-1])
    full = [v for v in cands if sum(f is not None for f in v) >= 3]
    return min(full, key=effort) if full else None


def leaps(notes):
    """Pairs of groups the hand would have to jump between: more than four frets in under 0.4 seconds."""
    out, last = [], None
    for g in fretting.group(notes):
        fr = [n["fret"] for n in g if n["fret"]]
        if fr:
            if last and g[0]["t"] - last[0][0]["t"] < 0.4 and (min(fr) - last[2] > 4 or last[1] - max(fr) > 4):
                out.append((last[0], g))
            last = (g, min(fr), max(fr))
    return out


def calm(notes, fret, rounds=5):
    """Take out what makes the hand jump: first the filling and notes between beats, then a bass note off the first beat. The tune always stays."""
    out = fret(notes)
    for _ in range(rounds):
        gone = set()
        for a, b in leaps(out):
            if (round(a[0]["t"], 3) in {t for t, _ in gone}):
                continue                          # may be solved already
            for role in ("fill", "bass"):
                hit = [n for g in (b, a) for n in g if (n.get("role") == role or role == "fill" and n.get("weak")) and n["fret"] and not (role == "bass" and n.get("one"))]
                if hit:
                    gone |= {(round(n["t"], 3), n["midi"]) for n in hit if n["t"] == hit[0]["t"]}
                    break
        if not gone:
            break
        notes = [n for n in notes if (round(n["t"], 3), n["midi"]) not in gone or n.get("role") == "tune"]
        out = fret(notes)
    return out


def melody(vox, sr, bars, sub, hop=512):
    """Sung notes from the vocal stem."""
    import librosa
    y = librosa.resample(vox, orig_sr=sr, target_sr=16000)
    f0, voiced, prob = librosa.pyin(y, fmin=75, fmax=900, sr=16000, frame_length=2048, hop_length=hop, resolution=0.2)
    m = librosa.hz_to_midi(np.where(np.isnan(f0), 1, f0))
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0][:len(m)]
    ok = voiced & (rms > 0.06 * np.percentile(rms, 97))
    dt = hop / 16000
    out, cur = [], []

    def flush():
        if len(cur) * dt >= 0.09:
            out.append({"t": cur[0][0] * dt, "d": len(cur) * dt, "midi": int(round(np.median([x[1] for x in cur]))),
                        "raw": round(float(np.median([x[1] for x in cur])), 2),
                        "conf": float(np.mean([prob[x[0]] for x in cur]))})
        cur.clear()
    for i in range(len(m)):
        if not ok[i]:
            flush()
            continue
        if cur and abs(m[i] - np.median([x[1] for x in cur[-8:]])) > 0.8:
            flush()
        cur.append((i, m[i]))
    flush()
    q = {}
    for n in out:                                 # write the tune on the grid, one note per slot
        b, s, _ = place(bars, n["t"], sub)
        if (b, s) not in q or q[b, s]["d"] < n["d"]:
            q[b, s] = {**n, "t": round(slot_time(bars[b], s, sub), 4), "slot": s, "bar": b}
    res = []
    for k in sorted(q):
        n = q[k]
        if res and res[-1]["midi"] == n["midi"] and n["t"] - (res[-1]["t"] + res[-1]["d"]) < 0.03 and n["d"] < 0.12:
            res[-1]["d"] = n["t"] + n["d"] - res[-1]["t"]
            continue
        res.append(n)
    return res


def in_key(mel, key, cents):
    """Singers slide around the note. Correct for the recording's tuning and lean towards notes in the key."""
    steps = (0, 2, 4, 5, 7, 9, 11) if key["mode"] == "major" else (0, 2, 3, 5, 7, 8, 10, 11)
    scale = {(key["tonic"] + i) % 12 for i in steps}
    out = []
    for n in mel:
        m = n.get("raw", n["midi"]) - cents / 100
        lo = int(np.floor(m))
        out.append({**n, "midi": min((lo, lo + 1), key=lambda c: abs(m - c) + 0.3 * (c % 12 not in scale))})
    return out


def fingerstyle(mel, chords, bars, sub, tuning, capo, guitar, easy=False, shape_at=None):
    """Bass with the thumb, tune on top, the chord shape's middle strings between."""
    low = tuning[0] + capo
    if mel:
        med = np.median([n["midi"] for n in mel])
        octv = 12 * round((low + (22 if easy else 26) - med) / 12)     # easy: closer to the nut, where the bass is
    out = []
    by_bar = {}
    for n in mel:
        by_bar.setdefault(n["bar"], []).append(n)
    lead = {}
    for n in guitar:
        b, s, _ = place(bars, n["t"], sub)
        lead.setdefault(b, {}).setdefault(s, []).append(n)
    prev_root = None
    for b in bars:
        meter = len(b["beats"])
        tops = {}
        if b["i"] in by_bar:
            for n in by_bar[b["i"]]:
                m = n["midi"] + octv
                while m < low + 14:
                    m += 12
                while m > low + 36:
                    m -= 12
                tops[n["slot"]] = (m, n["d"], 0.5 + 0.5 * n["conf"])
        elif b["i"] in lead:                       # no singing here: keep the top of the guitar part
            for s, g in lead[b["i"]].items():
                if len(g) <= 3 or s % sub == 0:
                    n = max(g, key=lambda n: n["midi"])
                    if n["midi"] >= low + 12:
                        tops[s] = (n["midi"], n["d"], n["conf"])
        if easy:
            tops = {s - (s % 2 if sub == 4 else 0): v for s, v in sorted(tops.items(), reverse=True)}
        for s, (m, d, c) in tops.items():
            out.append({"t": slot_time(b, s, sub), "d": max(0.2, d), "midi": m, "conf": c, "vel": 96, "role": "tune"})
        beats = [0] if easy else ([0, 2] if meter == 4 else [0])
        for k in range(meter):
            t = b["beats"][k]
            c = chord_at(chords, t + 0.02)
            p = shapes.parse(c["label"]) if c else None
            if not p:
                continue
            root = low + (p[2] - low) % 12
            changed = prev_root != (p[0], p[2])
            prev_root = (p[0], p[2])
            if k in beats or changed:
                bass = root
                if k == 2 and not changed and 7 in shapes.QUALITIES[p[1]]:
                    f = low + (p[0] + 7 - low) % 12
                    bass = f if f != root else root
                out.append({"t": t, "d": 0.9 * (b["end"] - t) if k == beats[-1] else 0.9 * 60 / 100, "midi": bass,
                            "conf": 0.9, "vel": 84, "role": "bass", **({"one": True} if k == 0 else {})})
            sh = shape_at(t + 0.02) if shape_at else None
            mid = [tuning[q] + capo + sh[q] for q in (2, 3, 4) if sh[q] is not None] if sh else []
            near = [v[0] for q, v in tops.items() if abs(q - k * sub) <= 1]
            mid = [m for m in mid if m > root + 4 and m < min(near or [low + 27]) - 1][:2]
            if not easy and k not in beats and mid:      # soft pinch of the middle strings on 2 and 4
                out += [{"t": t, "d": 0.45, "midi": m, "conf": 0.8, "vel": 60, "role": "fill"} for m in mid]
            if not easy:
                s = k * sub + (sub // 2 if sub == 4 else 1)
                if not any(q in tops for q in (s - 1, s, s + 1)) and b["end"] - b["start"] < 5:
                    ceil = min([v[0] for q, v in tops.items() if abs(q - s) <= sub] or [low + 27])
                    inner = [m for m in mid if m < ceil - 1] or [m for m in range(low + 12, ceil - 1) if m % 12 in shapes.tones(p[0], p[1])]
                    if inner:
                        pickm = inner[-1 - (k % 2) if len(inner) > 1 else -1]
                        out.append({"t": slot_time(b, s, sub), "d": 0.35, "midi": pickm, "conf": 0.8, "vel": 62,
                                    "role": "fill"})
    seen, res = set(), []
    for n in sorted(out, key=lambda n: (n["t"], -n["vel"])):
        k = (round(n["t"], 2), n["midi"])
        if k not in seen:
            seen.add(k)
            res.append({**n, "t": round(n["t"], 4), "d": round(n["d"], 4)})
    return res
