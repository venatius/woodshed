"""Measure the video part against answers that can be checked. Clips live in ~/.woodshed/bench/video/<youtube id>.

  marks    neck corners found on their own, against corners clicked by hand
  strokes  down/up strokes, against the strum letters two of the lessons light up on screen
  fingers  fingertips, against the chord diagram the same lessons draw on screen
  speed    seconds of work for each minute of video

Run:  python tests/bench_video.py [youtube id ...]
"""
import json
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import pipeline, vision, watch                                                                 # noqa: E402
from engine.config import BENCH, LIBRARY                                                                 # noqa: E402

CLIPS = BENCH / "video"
# Where the lesson prints its strum letters (x0, x1, y0, y1), the y of fret 1 in its chord diagram, and its capo.
# They are in mine.json beside the clips, with the song each clip belongs to, because the songs are private.
MINE = json.loads((CLIPS / "mine.json").read_text(encoding="utf8")) if (CLIPS / "mine.json").exists() else {}
SCREEN = MINE.get("screen", {})


def truth(vid):
    """Read the on-screen answers: [(t, 'D' or 'U')] and [(t, {string: fret})], one entry per change."""
    out = CLIPS / vid / "truth.json"
    if out.exists():
        return json.loads(out.read_text())
    (x0, x1, y0, y1), first, capo = SCREEN[vid]
    cap = cv2.VideoCapture(str(CLIPS / vid / "clip.mp4"))
    fps, i, last, old, strokes, shapes = cap.get(5), -1, None, None, [], []
    while cap.grab():
        i += 1
        im = cap.retrieve()[1]
        box = im[y0:y1, x0:x1]
        if np.median(box) > 200:                                   # the white panel is on screen
            dark = box.min(2) < 110                                # lit letters are black, or green where the chord changes
            cols = np.flatnonzero((dark.sum(0) >= 3) & ~dark.all(0))
            # Bar lines are one or two pixels wide and full height; a lit letter is about as wide as it is tall.
            runs = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > 6) + 1) if 9 <= len(r) <= 40] if len(cols) else []
            if len(runs) == 1:
                a, b = runs[0][0], runs[0][-1] + 1
                rows = np.flatnonzero(dark[:, a:b].any(1))
                c, half = (a + b) // 2, (rows[0] + rows[-1]) // 2
                mid = box[:, c - 1:c + 2].min(2).mean(1)            # a D is closed at the top, a U is open
                name = "D" if mid[rows[0]:half].min() < mid[half:rows[-1] + 1].min() + 60 else "U"
                if last is None or abs(a - last) > 6:
                    strokes.append((round(i / fps, 3), name))
                last = a
            elif not runs:
                last = None
        if i % 5 == 0:
            side = im[:, :170].astype(int)
            green = ((side[..., 1] > side[..., 2] + 60) & (side[..., 1] > side[..., 0] + 40)).astype(np.uint8)
            full = cv2.erode(green, np.ones((5, 5), np.uint8))
            n, _, st, mid = cv2.connectedComponentsWithStats(cv2.dilate(full, np.ones((3, 3), np.uint8)))
            pick = {}
            for k in range(1, n):
                x, y, w, h, area = st[k]
                if area > 150 and h > 14 and y > 60:
                    for cx in ([mid[k][0]] if w < 36 else np.linspace(x + 14, x + w - 14, round(w / 28))):
                        s, f = round((cx - 14) / 28.2), round((mid[k][1] - first) / 56) + 1
                        if 0 <= s <= 5 and 1 <= f <= 5:
                            pick[str(s)] = f + capo
            if pick and pick != old:
                shapes.append((round(i / fps, 3), pick))
            old = pick or old
    got = {"strokes": strokes, "shapes": shapes, "end": round(i / fps, 2)}
    out.write_text(json.dumps(got))
    return got


SONGS = MINE.get("songs", {})


def copy_song(vid, sid):
    """A throwaway copy of the song beside the clips, so measuring never touches the library."""
    lab = CLIPS / "lab"
    pipeline.LIBRARY = watch.LIBRARY = lab
    new, old = lab / sid, LIBRARY / sid
    if not new.exists():
        shutil.copytree(old, new, ignore=shutil.ignore_patterns("stems", "video", "watch.json"))
    (new / "video").mkdir(exist_ok=True)
    for f in ("clip.mp4", "clip.wav"):
        if not (new / "video" / f).exists():
            shutil.copy(CLIPS / vid / f, new / "video" / f)
    (new / "video" / "marks.json").unlink(missing_ok=True)
    about = CLIPS / vid / "about.json"
    (new / "video" / "about.json").write_text(about.read_text(encoding="utf8") if about.exists() else json.dumps({"youtube": vid}), encoding="utf8")
    return new


def check_fingers(vid, looks):
    """Share of drawn finger dots with a fingertip on the right fret, and how often the shape scorer picks the shape on screen."""
    g = truth(vid)
    w = {"used_left": True, "left": looks}
    shapes, ends = g["shapes"], [s[0] for s in g["shapes"][1:]] + [g["end"]]
    frets = lambda d: tuple(d.get(str(s), 0) for s in range(6))
    every = sorted({frets(d) for _, d in shapes if len(d) >= 2})
    right = n = 0
    for (a, d), b in zip(shapes, ends):
        if len(d) < 2 or b - a < .6:
            continue
        sc = [watch.shape_score(w, [(a + .2, b)], c) for c in every]
        if None not in sc:
            n += 1
            right += every[int(np.argmax(sc))] == frets(d)
    return {"changes": n, "shape_right": round(right / max(1, n), 3), "chance": round(1 / max(1, len(every)), 3)}


def check_strokes(vid, strokes, lag):
    g = truth(vid)["strokes"]
    s = np.array([x[0] for x in strokes]) + lag                    # strokes are in sound time, the letters in picture time
    near = [(int(np.argmin(np.abs(s - t))), t, d) for t, d in g]
    hit = [(j, d) for j, t, d in near if abs(s[j] - t) < .09]
    return {"letters": len(g), "found": len(hit), "right": round(float(np.mean([strokes[j][1] == d for j, d in hit])), 3) if hit else None,
            "always_down": round(float(np.mean([d == "D" for _, d in g])), 3)}


if __name__ == "__main__":
    import librosa
    for v in sys.argv[1:] or [*SONGS, *MINE.get("others", [])]:
        t0 = time.time()
        if v in SONGS:
            new = copy_song(v, SONGS[v])
            try:
                r = watch.run(SONGS[v], auto=True)
                print(v, round(time.time() - t0, 1), "s", {k: x for k, x in r.items() if k not in ("hand", "left", "strokes", "style", "about")}, "strokes", len(r["strokes"]), flush=True)
            except ValueError as e:
                print(v, "refused:", e, flush=True)
                continue
            marks = json.loads((new / "video" / "marks.json").read_text())
        else:
            marks = watch.auto_neck(CLIPS / v / "clip.mp4")
        t1 = time.time()
        y, sr = librosa.load(CLIPS / v / "clip.wav", sr=22050)
        if v in SCREEN or v not in SONGS:
            seen = vision.watch_all(CLIPS / v / "clip.mp4", marks, [(0, len(y) / sr)])
            looks, flip = vision.left_hand(seen)
            st, proof = vision.strokes(seen, librosa.onset.onset_detect(y=y, sr=sr, hop_length=256, units="time"), flip)
            print(" ", v, "clip", round(len(y) / sr), "s, watched in", round(time.time() - t1, 1), "neck+", round(t1 - t0, 1), "hands", len(looks), "strokes", len(st), flush=True)
            if v in SCREEN:
                print("  fingers", check_fingers(v, looks), "strokes", check_strokes(v, st, proof[0]["lag"]) if st else "refused", flush=True)
