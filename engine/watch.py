"""Watch a player's hands in a video: where the fretting hand is, and which way the picking hand strums.

The neck is found automatically (engine/vision.py), or from corners the user marked. Everything runs on this laptop.
Video is weak evidence, so each hand is checked against the sound separately and ignored when it does no better than chance.

Run:  python -m engine.watch <song id>        (needs <song>/video/{clip.mp4,clip.wav}; marks.json is used when there)
"""
from __future__ import annotations
import itertools
import json
import sys
from bisect import bisect_left
from statistics import median
from pathlib import Path

import numpy as np

from . import ingest, vision
from .config import Plain, why
from .pipeline import LIBRARY, Song, finish, jload, jsave, lock


def fetch(sid, vid):
    d = LIBRARY / sid / "video"
    d.mkdir(exist_ok=True)
    info = json.loads(ingest.ytdlp("-j", "--skip-download", f"https://www.youtube.com/watch?v={vid}"))
    if (info.get("duration") or 0) > 1800:
        raise Plain("That video is longer than 30 minutes. Pick a shorter lesson or performance.")
    for f in d.glob("*"):
        if f.name != "status.json":                  # the page is watching this one
            f.unlink()
    url = f"https://www.youtube.com/watch?v={vid}"
    ingest.ytdlp("-q", "--no-progress", "-f", "bv*[height<=720][ext=mp4][vcodec^=avc]/bv*[height<=720]", "-o", str(d / "clip.mp4"), url,
                 timeout=600)
    ingest.ytdlp("-q", "--no-progress", "-f", "ba[ext=m4a]/ba", "-o", str(d / "sound.%(ext)s"), url, timeout=600)
    src = next(d.glob("sound.*"))
    ingest.to_wav(src, d / "clip.wav")
    src.unlink()
    jsave(d / "about.json", {"youtube": vid, "title": info.get("title"), "duration": info.get("duration")})
    return jload(d / "about.json")


def frame_at(path, t):
    import cv2
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, im = cap.read()
    cap.release()
    if not ok:
        raise Plain("There is no picture at that moment.")
    return im


def match_times(clip, song, sr=11025, hop=2048):
    """For each step of the clip, the matching moment in the song (nan when they do not match)."""
    import librosa

    def feat(p):
        y, _ = librosa.load(str(p), sr=sr)
        c = librosa.feature.chroma_cens(y=y, sr=sr, hop_length=hop, win_len_smooth=9)
        return c / (np.linalg.norm(c, axis=0, keepdims=True) + 1e-9)
    return line_up(feat(clip), feat(song), hop / sr)


def line_up(A, B, dt):
    import librosa
    flip = A.shape[1] > B.shape[1]                  # librosa needs the shorter one first, and swaps silently if not
    # A cover may be tuned differently, so try every transposition on a coarse grid first.
    a, b = A[:, ::8], B[:, ::8]
    side = (lambda c: c.T) if flip else (lambda c: c)
    cost = [librosa.sequence.dtw(C=side(1 - np.roll(a, k, 0).T @ b), subseq=True, backtrack=False)[-1].min() for k in range(12)]
    A = np.roll(A, int(np.argmin(cost)), 0)
    C = 1 - A.T @ B
    D, wp = librosa.sequence.dtw(C=side(C), subseq=True, step_sizes_sigma=np.array([[1, 1], [1, 2], [2, 1]]))
    wp = wp[::-1, ::-1] if flip else wp[::-1]
    step = np.arange(A.shape[1])
    pos = np.interp(step, wp[:, 0], wp[:, 1])
    fit = 1 - C[step, np.clip(np.round(pos).astype(int), 0, B.shape[1] - 1)]
    w = np.ones(int(6 / dt)) / int(6 / dt)
    fit = np.convolve(np.pad(fit, len(w) // 2, "edge"), w, "same")[len(w) // 2:][:len(step)]
    slope = np.gradient(np.convolve(np.pad(pos, len(w) // 2, "edge"), w, "same")[len(w) // 2:][:len(step)])
    good = (step >= wp[0, 0]) & (step <= wp[-1, 0]) & (fit > 0.8) & (slope > 0.75) & (slope < 1.33)
    return dt, np.where(good, pos * dt, np.nan), float(fit.mean())


NECK, fret_of = vision.NECK, vision.fret_of


def draw_frets(im, corners):
    """Draw where frets 0 to 15 fall for these corners, so the user can see whether they are right."""
    import cv2
    h, w = im.shape[:2]
    H = cv2.getPerspectiveTransform(NECK, np.float32([[x * w, y * h] for x, y in corners]))
    for f in range(16):
        u = 2 * (1 - 2 ** (-f / 12))
        (a, b) = cv2.perspectiveTransform(np.float32([[[u, -0.15], [u, 1.15]]]), H)[0]
        if np.isfinite([a, b]).all() and np.abs([a, b]).max() < 1e5:
            cv2.line(im, tuple(map(int, a)), tuple(map(int, b)), (246, 178, 134) if f % 12 else (60, 90, 250), 2, cv2.LINE_AA)
    return im


def auto_neck(clip, sure=0.6):
    """Neck corners for each camera angle, found with no clicks, in the marks.json form plus "conf". [] when unsure."""
    return [{k: m[k] for k in ("t", "corners", "conf")} for m in vision.necks(clip) if m["conf"] >= sure]


def reach(notes, tun, capo, hand, slack=0.7):
    """Share of heard notes the hand could play from where the video shows it."""
    hits = n = 0
    ts = np.array([n["t"] for n in notes])
    for t, lo, hi in hand:
        for k in range(np.searchsorted(ts, t - 0.12), np.searchsorted(ts, t + 0.12)):
            m = notes[k]["midi"]
            fr = [m - o for o in tun if capo < m - o <= 19]
            if not fr or m - capo in tun:          # it could be an open string, which says nothing about the hand
                continue
            n += 1
            hits += any(lo - slack <= f <= max(min(hi, lo + 4), lo + 2.5) + slack for f in fr)
    return hits / n if n else 0.0, n


def trust(real, n, shifted):
    """Would the notes fit as well if the hand were elsewhere on the neck? Works even when the hand hardly moves."""
    other = [shifted(k) for k in (-4, -3, -2, 2, 3, 4, 5, 6)]
    base = float(np.mean(other))
    return base, bool(n >= 80 and real > 0.6 and real - base > 0.06 and real > max(other) - 0.02)


def placed(rows, notes, tun, capo, block=20.0):
    """Keep only the stretches where the hand explains the notes no worse than it would two or three frets away."""
    out = []
    for a in np.arange(rows[0][0], rows[-1][0] + block, block) if rows else ():
        part = [r for r in rows if a <= r[0] < a + block]
        real, n = reach(notes, tun, capo, part)
        other = np.mean([reach(notes, tun, capo, [(t, x + k, y + k) for t, x, y in part])[0] for k in (-3, -2, 2, 3)]) if n else 0
        if n < 8 or real >= other:                    # too few notes to judge: go by the whole video
            out += part
    return out


class Unclear(Plain):
    """The neck could not be found, but someone could still point at it."""


def run(sid, auto=True):
    """Watch the clip in <song>/video and write watch.json. Corners in marks.json win; without them the neck is looked for."""
    song = Song(sid)
    d = song.dir / "video"
    say = lambda s, p=None: jsave(d / "status.json", {"state": "working", "label": s, "progress": p})
    about = jload(d / "about.json", {})
    marks = jload(d / "marks.json", [])
    if not marks and auto:
        say("Finding the neck")
        marks = auto_neck(d / "clip.mp4")
        if marks:
            jsave(d / "marks.json", marks)
    if not marks:
        raise Unclear("The neck is not clear enough in this video to follow by itself. Mark its four corners, or try another video.")
    say("Matching the video to the song")
    if about.get("youtube") and about["youtube"] == song.meta.get("youtube"):
        dt, n = 0.1, int((song.meta.get("duration") or about.get("duration") or 0) / 0.1) + 1
        when, fit = np.arange(n) * dt, 1.0                                      # the song is this video: nothing to line up
    else:
        dt, when, fit = match_times(d / "clip.wav", song.dir / "song.wav")
    ok = np.isfinite(when)
    if ok.mean() < 0.05:
        raise Plain("The sound in this video does not match the song closely enough to line them up.")
    S = jload(song.dir / "song.json")
    main = sorted((n for n in S["versions"].get("main", {"full": []})["full"] if n["conf"] > 0.5), key=lambda n: n["t"])
    out = measure(d / "clip.mp4", d / "clip.wav", marks, dt, when, main, S["tuning"]["strings"], S["capo"],
                  lambda p: say("Watching the hands", round(p, 2)))
    out = {**out, "auto": all("conf" in m for m in marks), "neck_conf": max((m.get("conf", 1.0) for m in marks), default=0), "matched": round(float(ok.mean()), 2),
           "fit": round(fit, 2), "about": about}
    jsave(song.dir / "watch.json", out)
    with lock(sid):                                     # "ignore the video" was about the last one
        fx = jload(song.dir / "fixes.json", {})
        if fx.pop("video", None) is not None:
            jsave(song.dir / "fixes.json", fx)
    finish(sid)
    jsave(d / "status.json", {"state": "done", **{k: v for k, v in out.items() if k not in ("hand", "left", "strokes", "style")}})
    return out


def measure(clip, wav, marks, dt, when, notes, tun, capo, progress=None):
    """Everything the video shows, in song time, with what the sound says about how far to trust each hand."""
    import librosa
    ok = np.concatenate([[False], np.isfinite(when), [False]])
    edge = np.flatnonzero(np.diff(ok.astype(int)))
    spans = [(a * dt, b * dt) for a, b in zip(edge[::2], edge[1::2]) if (b - a) * dt > 2]
    seen = vision.watch_all(clip, marks, spans, progress=progress)
    grid = np.arange(len(when)) * dt

    def at(t):
        """Clip time to song time, nan where the two do not match."""
        k = int(round(t / dt))
        return float(np.interp(t, grid[max(0, k - 1):k + 2], when[max(0, k - 1):k + 2])) if k < len(when) else np.nan
    looks, flip = vision.left_hand(seen)
    left = sorted((round(u, 3), tips) for t, tips in looks if np.isfinite(u := at(t)))
    hand = [(t, min(f for f, _ in tips), max(f for f, _ in tips)) for t, tips in left]
    real, n = reach(notes, tun, capo, hand)
    base, use = trust(real, n, lambda k: reach(notes, tun, capo, [(t, a + k, b + k) for t, a, b in hand])[0])
    if use:
        hand = placed(hand, notes, tun, capo)
        good = {h[0] for h in hand}
        left = [x for x in left if x[0] in good]
    y, sr = librosa.load(str(wav), sr=22050)
    hits = librosa.onset.onset_detect(y=y, sr=sr, hop_length=256, units="time")
    raw, proof = vision.strokes(seen, hits, flip)
    strk = sorted((round(u, 3), way, c) for t, way, c in raw if np.isfinite(u := at(t)))
    # The strokes fit the clip's own sound by now. A cover may still strum differently from the record, so they must also
    # land on the song's notes more often than the same strokes moved off the beat.
    ts = np.array(sorted({n["t"] for n in notes}))

    def land(shift):
        s = np.array([x[0] for x in strk]) + shift
        i = np.clip(np.searchsorted(ts, s), 1, len(ts) - 1)
        return float((np.minimum(np.abs(ts[i] - s), np.abs(ts[i - 1] - s)) < .05).mean())
    hit = land(0) if len(strk) >= 30 and len(ts) > 30 else 0.0
    miss = float(np.mean([land(k) for k in np.arange(.07, .5, .03)])) if hit else 0.0
    # A handful of strokes can land by luck, so the fewer there are the bigger the gap has to be.
    used_right = bool(hit > .4 and hit > miss + max(.08, 2.5 * (miss * (1 - miss) / max(1, len(strk))) ** .5))
    style = []
    for p in proof:
        a, b = at(p["start"]), at(p["end"])
        if np.isfinite(a) and np.isfinite(b):
            style.append({"start": round(a, 2), "end": round(b, 2), "kind": "strum" if p["ok"] else "unclear",
                          "conf": round(float(np.clip((p["real"] / max(1e-3, p["chance"]) - 1) / .5, 0, 1)), 2) if p["ok"] else 0.0})
    return {"frames": len(seen["zt"]), "neck_seen": len(seen["poses"]), "hand_seen": len(hand), "checked": n, "agree": round(real, 3),
            "chance": round(base, 3), "used": use, "used_left": use, "used_right": used_right, "land": round(hit, 3), "land_chance": round(miss, 3),
            "flipped": flip, "hand": hand, "left": [[t, [list(x) for x in tips]] for t, tips in left],
            "strokes": [{"t": t, "dir": w, "conf": c} for t, w, c in strk], "style": style}


# ---------------------------------------------------------------- what pipeline.build asks

def left_hint(watch, t, near=0.2):
    """(lowest, highest) fret the fretting hand covered around time t, counted from the nut, or None.
    The same meaning as the old "seen" hint, so fretting.py needs no change."""
    if not watch.get("used_left", watch.get("used")):
        return None
    rows = watch.get("hand") or []
    i, j = bisect_left(rows, [t - near]), bisect_left(rows, [t + near])
    return tuple(float(median(r[k] for r in rows[i:j])) for k in (1, 2)) if j > i else None


def stroke_dir(watch, t, near=0.07):
    """"D" or "U" when the video clearly showed the strumming hand cross the strings at time t, else None."""
    if not watch.get("used_right"):
        return None
    rows = watch.get("strokes") or []
    i = bisect_left(rows, t, key=lambda s: s["t"])
    best = min(rows[max(0, i - 1):i + 1], key=lambda s: abs(s["t"] - t), default=None)
    return best["dir"] if best and abs(best["t"] - t) <= near and best["conf"] >= 0.4 else None


def shape_score(watch, spans, frets, capo=0):
    """How well the fingertips seen during these (start, end) spans fit a chord shape: 1 is a perfect fit, 0 is nowhere near.
    None when there is nothing to go by. Frets are far surer than strings in a video, and are weighted that way."""
    if not watch.get("used_left"):
        return None
    dots = [(s, f + capo) for s, f in enumerate(frets) if f]
    rows = watch.get("left") or []
    got = []
    for a, b in spans:
        part = rows[bisect_left(rows, a + .12, key=lambda r: r[0]):bisect_left(rows, b - .08, key=lambda r: r[0])]
        if len(part) >= 2:
            got.append(np.median(np.array([p[1] for p in part], float), axis=0))
    if not dots or not got:
        return None
    low = min(f for _, f in dots)
    bar = [d for d in dots if d[1] == low] if len(dots) > 4 or sum(f == low for _, f in dots) > 2 else []
    rest = [d for d in dots if d not in bar]
    vals = []
    for tips in got[:60]:
        cost = lambda i, d: min(4.0, ((tips[i][0] - d[1] + .35) / .45) ** 2 / 2 + ((tips[i][1] - d[0]) / .9) ** 2 / 2)
        first = 1 if bar else 0
        if len(rest) > 4 - first:
            return None
        c = min((sum(cost(i, d) for i, d in zip(p, rest)) for p in itertools.permutations(range(first, 4), len(rest))), default=0.0)
        if bar:
            c += len(bar) * min(4.0, ((tips[0][0] - low + .35) / .45) ** 2 / 2)
        vals.append(c / len(dots))
    return round(float(np.exp(-np.median(vals))), 3)


def held(watch, spans, cands, capo=0):
    """Chord shapes in the order the hand supports them. Unchanged when the video says nothing or cannot tell them apart."""
    sc = [shape_score(watch, spans, c, capo) for c in cands]
    if not cands or any(s is None for s in sc) or max(sc) < .35:
        return cands
    fits = [c for c, s in zip(cands, sc) if s >= .7 * max(sc)]
    return fits + [c for c in cands if c not in fits] if len(fits) == len(cands) else fits


if __name__ == "__main__":
    try:
        r = run(sys.argv[1])
        print({k: v for k, v in r.items() if k not in ("hand", "left", "strokes", "style")})
    except Unclear as e:
        jsave(LIBRARY / sys.argv[1] / "video" / "status.json", {"state": "mark", "note": str(e)})
    except Exception as e:
        jsave(LIBRARY / sys.argv[1] / "video" / "status.json", {"state": "failed", "error": why(e, "Watching the video stopped early. Try again.")})
        raise
