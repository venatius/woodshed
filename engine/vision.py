"""Find a guitar neck in a video with no clicks.

1. Only the clip's key frames are decoded, which takes a second or two.
2. A small detector (YOLO26n keypoints, run through OpenVINO) gives four rough corners in each: both ends of the nut and
   both sides of the neck where it meets the body. Frames with no guitar score near zero and are skipped.
3. Frames of the same camera angle are lined up on each other. Taking the middle value of all of them wipes out the
   moving hand and leaves a clean picture of the neck.
4. Frets are spaced by 2^(-f/12), so a comb with that spacing is slid over the clean neck until it fits. One comb shifted
   by a whole fret fits nearly as well, so the nut and the inlay dots decide which one it is.
5. The four corners are returned in the same form as marks made by hand, with a confidence. No confident answer, no marks.
"""
from __future__ import annotations
import os

import numpy as np

from .config import MODELS

NET = MODELS / "neck" / "neck.xml"
HAND = MODELS / "hands" / "hand_landmarker.task"
# Nut low E, fret 12 low E, fret 12 high E, nut high E. A neck is about a fifth wider at fret 12 than at the nut;
# treating it as a rectangle puts the frets in between up to half a fret out.
NECK = np.float32([[0, 0], [1, -0.1], [1, 1.1], [0, 1]])
INLAYS = {3, 5, 7, 9, 12, 15, 17}
W, H = 1200, 96                                       # size of the flattened neck picture
MID = .7 * H / 1.4
half = lambda x: H / 2.8 * (1 + .24 * (np.asarray(x) * 1.5 / W - .15)) / 1.24       # half the neck's width in that picture: real necks taper
U = lambda f: 2 * (1 - 2 ** (-np.asarray(f, float) / 12))


def fret_of(u):
    """Position along the neck (0 at the nut, 1 at the 12th fret) to a fret number."""
    return -12 * np.log2(np.maximum(1e-3, 1 - np.asarray(u, float) / 2))


def string_of(u, v):
    """Place across the neck to a string number: 0 is low E, 5 is high E, halves are between strings."""
    return 5 * ((np.asarray(v, float) - 0.5) / (1 + 0.2 * np.asarray(u, float)) + 0.5)


def spot(string, fret):
    """Where a string is pressed for a fret, on the neck: a little behind the wire."""
    u = (U(fret) * 0.7 + U(np.asarray(fret) - 1) * 0.3)
    return u, (np.asarray(string) / 5 - 0.5) * (1 + 0.2 * u) + 0.5


class Finder:
    """The neck detector. Four corners in pixels (body top, nut top, nut bottom, body bottom) and how sure it is."""

    def __init__(self, threads=4, size=640):
        import openvino as ov
        core = ov.Core()
        core.set_property({"CACHE_DIR": str(MODELS / "ov-cache")})
        self.net = core.compile_model(str(NET), "CPU", {"INFERENCE_NUM_THREADS": threads, "PERFORMANCE_HINT": "LATENCY"})
        self.n = size

    def __call__(self, im, mirror=False):
        """mirror: the nut is on the left. The network only knows necks that point right, so it is shown the picture flipped."""
        import cv2
        if mirror:
            sure, q = self(im[:, ::-1])
            return sure, np.float32([im.shape[1] - 1, 0]) + q * np.float32([-1, 1])
        h, w = im.shape[:2]
        s = self.n / max(h, w)
        r = cv2.resize(im, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        y, x = (self.n - r.shape[0]) // 2, (self.n - r.shape[1]) // 2
        pad = np.full((self.n, self.n, 3), 114, np.uint8)
        pad[y:y + r.shape[0], x:x + r.shape[1]] = r
        out = self.net((pad[..., ::-1].transpose(2, 0, 1)[None] / 255).astype(np.float32))[0][0]
        b = out[out[:, 4].argmax()]
        return float(b[4]), np.float32((b[5:].reshape(4, 3)[:, :2] - [x, y]) / s)


def key_frames(clip, gap=1.5, most=90):
    """[(seconds, picture)] from the frames the video stores whole, which decode without touching the rest."""
    import av
    out, last = [], -9.0
    with av.open(str(clip)) as c:
        st = c.streams.video[0]
        st.thread_type = "AUTO"
        st.codec_context.thread_count = 4
        st.codec_context.skip_frame = "NONKEY"
        for f in c.decode(st):
            t = float(f.pts * st.time_base)
            if t - last >= gap:
                last = t
                out.append((t, f.to_ndarray(format="bgr24")))
    if len(out) > most:
        out = [out[i] for i in np.linspace(0, len(out) - 1, most).astype(int)]
    return out


# ---------------------------------------------------------------- lining pictures up

def carry(M, pts):
    import cv2
    return cv2.perspectiveTransform(np.float32(pts).reshape(1, -1, 2), np.float64(M))[0]


def neck_spots(g, quad, n=260):
    """Easy-to-follow points on the neck itself."""
    import cv2
    mask = np.zeros(g.shape, np.uint8)
    cv2.fillConvexPoly(mask, np.int32(carry(cv2.getPerspectiveTransform(NECK, np.float32(quad)), [[-.1, -.1], [1.35, -.25], [1.35, 1.25], [-.1, 1.1]])), 255)
    p = cv2.goodFeaturesToTrack(g, n, .008, 5, mask=mask)
    return p.reshape(-1, 2) if p is not None else np.zeros((0, 2), np.float32)


def follow(a, g, start, quad, need=.4):
    """Follow points from picture a to picture g, starting from a guess. Returns (corners now, points now) or None.
    Hands cover part of the neck, so the points only have to agree with each other, not all be found."""
    import cv2
    pic, pts = a
    if len(pts) < 20:
        return None
    to, ok, _ = cv2.calcOpticalFlowPyrLK(pic, g, pts, start.astype(np.float32).copy(), winSize=(21, 21), maxLevel=3, flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
    ok = ok[:, 0] > 0
    if ok.sum() < 14:
        return None
    M, good = cv2.findHomography(pts[ok], to[ok], cv2.RANSAC, 2.5, maxIters=600)
    n = int(good.sum()) if good is not None else 0
    if M is None or n < max(14, need * len(pts)):
        return None
    now = carry(M, quad)
    if not cv2.isContourConvex(now) or np.abs(now).max() > 1e4:
        return None
    return now, np.where(ok[:, None], to, carry(M, pts)).astype(np.float32), n / len(pts)


def angles(found):
    """Group frames by camera angle. found: [(sure, seconds, picture, rough corners)]. Each group keeps, for every frame,
    the homography that carries the group's first picture onto it."""
    import cv2
    out = []
    for c, t, im, q in sorted(found, key=lambda x: -x[0]):
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        for a in out:
            M = cv2.getPerspectiveTransform(a["q"], q)
            if abs(np.linalg.det(M)) < 1e-3:
                continue
            # The detector's corners bring the two necks roughly together; following points makes it exact.
            flat = cv2.warpPerspective(g, np.linalg.inv(M), g.shape[::-1])
            got = follow((a["g"], a["pts"]), flat, a["pts"], a["q"], .3)
            if got is not None:
                a["all"].append((M @ cv2.getPerspectiveTransform(a["q"], got[0]), im, q, c))
                break
        else:
            # The detector's corners as if they were nut and fret 12: near enough to say where the neck is.
            pts = neck_spots(g, np.float32([q[1], q[0], q[3], q[2]]))
            if len(pts) >= 30:
                out.append({"t": t, "im": im, "g": g, "pts": pts, "q": q, "all": [(np.eye(3), im, q, c)]})
    return out


# ---------------------------------------------------------------- fitting the frets

def flatten(angle):
    """The neck of one camera angle as a flat picture, nut on the left, with the hand averaged away."""
    import cv2
    inv = [np.linalg.inv(M) for M, *_ in angle["all"]]
    quads = np.array([carry(I, q) for I, (_, _, q, _) in zip(inv, angle["all"])])
    quad = np.median(quads, 0)
    spread = float(np.median(np.abs(quads - quad)))
    x0, x1 = .15 * W / 1.5, 1.15 * W / 1.5
    to = np.float32([[x1, MID - half(x1)], [x0, MID - half(x0)], [x0, MID + half(x0)], [x1, MID + half(x1)]])
    P = cv2.getPerspectiveTransform(np.float32(quad), to)
    pick = np.linspace(0, len(inv) - 1, min(24, len(inv))).astype(int)
    flat = [cv2.warpPerspective(angle["all"][i][1], P @ inv[i], (W, H), flags=cv2.INTER_AREA) for i in pick]
    return np.median(flat, 0).astype(np.uint8), P, quad, spread


def ridge(g, k, axis):
    """How much each point stands out as a thin line, bright or dark, from what is beside it."""
    import cv2
    g = g.astype(np.float32)
    size = (k, 1) if axis else (1, k)
    r = np.abs(g - cv2.blur(g, size))
    r = cv2.blur(r, (1, 9) if axis else (31, 1))
    top = cv2.blur(r, (161, 1)) if axis else cv2.blur(r, (161, 1))
    return np.minimum(r / (2.5 * top + 1.5), 1.0)


def fit_frets(flat, edge=False):
    """Slide a fret comb over the flat neck. Returns (homography neck -> flat picture, scores) or None.

    edge: the nut is at the rim of the picture, so the detector's idea of where it is counts for less."""
    import cv2
    g = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY) if flat.ndim == 3 else flat
    R = ridge(g, 13, 1)
    # Wires lean a little when the rough corners are off, so lean the picture until its columns are sharpest.
    lean = lambda k: cv2.warpAffine(R, np.float32([[1, k, -k * H / 2], [0, 1, 0]]), (W, H))[int(H * .25):int(H * .75)].mean(0)
    tilt = max(np.arange(-.5, .51, .05), key=lambda k: float((lean(k)[150:1000] ** 2).sum()))
    prof = lean(tilt)
    prof = prof - cv2.GaussianBlur(prof[None], (0, 0), 14)[0]
    prof = cv2.GaussianBlur((prof / (prof[150:1000].std() + 1e-6))[None], (0, 0), 1.6)[0].clip(-1, 2)
    fr = np.arange(0, 17)
    uf, um = U(fr), U(np.concatenate([fr[1:] - q for q in (.28, .5, .72)]))
    d, uj, c = np.meshgrid(np.arange(-.12, .1201, .004), np.arange(.9, 1.5, .01), np.arange(-.6, .61, .05), indexing="ij")
    d, uj, c = (a.reshape(-1, 1) for a in (d, uj, c))
    k = (1 - d) * (1 + c * uj) / uj
    X = lambda u, d=d, k=k, c=c: ((d + k * u / (1 + c * u)) + .15) * W / 1.5

    def at(x):
        i = np.round(x).astype(int)
        return np.where((i >= 0) & (i < W), prof[np.clip(i, 0, W - 1)], np.nan)
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            line, gap = np.nanmean(at(X(uf)), 1), np.nanmean(at(X(um)), 1)
        s = np.nan_to_num(line - gap, nan=-1) - 0.4 * np.abs(c[:, 0])
    top = int(np.argmax(s - (0.0 if edge else 1.0) * np.abs(d[:, 0])))
    d0, k0, c0 = float(d[top, 0]), float(k[top, 0]), float(c[top, 0])

    # The same comb one fret along: u' = a + b*u for frets renumbered by `sh`.
    best = None
    med = cv2.GaussianBlur(g[int(H * .32):int(H * .68)].astype(np.float32), (0, 0), 1.0)
    for sh in (-2, -1, 0, 1, 2):
        a, b = float(U(sh)), 2 ** (-sh / 12)
        pos = lambda f: ((d0 + k0 * (a + b * U(f)) / (1 + c0 * (a + b * U(f)))) + .15) * W / 1.5
        nut = float(pos(0))
        if not (-0.12 * W < nut < 0.3 * W):
            continue
        # Inlays sit in the middle of certain frets and look different from the wood of the frets around them.
        odd = {}
        for f in range(1, 18):
            x0, x1 = float(pos(f - 1)), float(pos(f))
            if x0 < 0 or x1 > W or x1 - x0 < 10:
                continue
            m, e = (x0 + x1) / 2, (x1 - x0) * 0.2
            slot = med[:, int(x0 + e * .8):int(x1 - e * .8) + 1]
            mid = med[:, int(m - e):int(m + e) + 1]
            odd[f] = float(np.percentile(np.abs(mid - np.median(slot)), 90) + np.abs(mid.mean() - np.median(slot)))
        yes, no = [v for f, v in odd.items() if f in INLAYS], [v for f, v in odd.items() if f not in INLAYS]
        z = 0.0
        if len(yes) >= 3 and len(no) >= 3:
            both = np.array(yes + no)
            rank = both.argsort().argsort() / (len(both) - 1)
            z = float(rank[:len(yes)].mean() - rank[len(yes):].mean())          # -1 to 1, about 0 when there is no pattern
        first = float(pos(1)) - nut
        off = (nut - .15 * W / 1.5) / max(8.0, first)                            # how many frets from where the detector put the nut
        i = int(round(nut))
        wire = min(1.0, float(prof[max(0, i - 3):i + 4].max())) if 3 < i < W - 4 else 0.3
        score = 1.6 * z - 0.5 * min(4.0, (off / (0.9 if edge else 0.4)) ** 2) + 0.5 * wire
        row = {"shift": sh, "z": z, "off": off, "score": score, "nut": nut}
        if best is None or score > best[0]["score"]:
            best = (row, a, b, best[0]["score"] if best else -9)
        else:
            best = (*best[:3], max(best[3], score))
    if best is None:
        return None
    row, a, b, second = best

    # Now the strings: six lines, evenly spaced, found near the nut end and near fret 12 separately.
    pos = lambda u: ((d0 + k0 * (a + b * u) / (1 + c0 * (a + b * u))) + .15) * W / 1.5
    S = ridge(cv2.GaussianBlur(g, (0, 0), .7), 9, 0)

    def across(u0, u1):
        x0, x1 = int(np.clip(pos(u0), 0, W - 1)), int(np.clip(pos(u1), 0, W - 1))
        if x1 - x0 < 40:
            return None
        p = S[:, x0:x1].mean(1)
        rows = np.arange(H, dtype=float)
        y0, y1 = MID - half((x0 + x1) / 2), MID + half((x0 + x1) / 2)
        o, sp = np.meshgrid(np.arange(y0 - 1, y0 + .24 * (y1 - y0), .5), np.arange((y1 - y0) * .13, (y1 - y0) * .205, .25), indexing="ij")
        o, sp = o.reshape(-1, 1), sp.reshape(-1, 1)
        val = lambda q: np.interp(q, rows, p)
        sc = val(o + sp * np.arange(6)).mean(1) - val(o + sp * (np.arange(5) + .5)).mean(1)
        edge_gap = np.abs((o[:, 0] - y0) - (y1 - (o + 5 * sp)[:, 0])) / (y1 - y0)       # strings sit centred on the neck
        inset = np.abs((5 * sp[:, 0]) / (y1 - y0) - .82)
        sc = sc - .5 * edge_gap - .5 * inset
        i = int(np.argmax(sc))
        return (x0 + x1) / 2, float(o[i, 0]), float(o[i, 0] + 5 * sp[i, 0]), float(sc[i])
    A, B = across(.05, .55), across(.75, 1.15)
    if A is None or B is None:
        return None
    here, there = [], []
    for u in (0, .3, .6, 1, 1.3):
        x = float(pos(u))
        for k, v in ((1, -.1 * u), (2, 1 + .1 * u)):
            y = A[k] + (B[k] - A[k]) * (x - A[0]) / (B[0] - A[0])
            here.append((u, v))
            there.append((x - tilt * (y - H / 2), y))
    q, _ = cv2.findHomography(np.float32(here), np.float32(there), 0)
    M, comb = polish(R, S, q, 0.0)
    M, width = edges(flat, g, S, M)
    M, comb = polish(R, S, M, 0.15, 1.0)
    return M, {**row, "raw": round(float(s[top]), 2), "c": round(c0, 2), "uj": round(float(uj[top, 0]), 2), "width": round(width, 2), "comb": round(comb, 3), "lead": round(row["score"] - second, 3)}


def edges(flat, g, S, M):
    """Set the strings from the sides of the fretboard. A wire spans the whole board, so where the wires stop is its edge;
    the outer strings sit about 8% of the width in from there. The strings themselves only fine-tune that: on their own
    they are easy to miscount."""
    import cv2
    soft = cv2.GaussianBlur(flat, (0, 0), 1.2).astype(np.float32)
    soft = soft if soft.ndim == 3 else soft[..., None]
    R = np.abs(g.astype(np.float32) - cv2.blur(g.astype(np.float32), (13, 1)))
    R = np.minimum(cv2.GaussianBlur(R, (0, 0), 1.5), 30)
    vs = np.linspace(-.5, 1.5, 101)

    def lift(img, us, v):
        """Mean brightness of img along neck positions us, for each place v across the neck."""
        uu, vv = np.meshgrid(us, v)
        q = carry(M, np.stack([uu.ravel(), ((vv - .5) * (1 + .2 * uu) + .5).ravel()], -1)).reshape(len(v), len(us), 2)
        return np.median(cv2.remap(img, q[..., 0], q[..., 1], cv2.INTER_LINEAR, borderValue=0), 1)
    got = []
    for lo, hi in ((0, 6), (7, 14)):
        f = np.arange(lo, hi + 1)
        p = lift(R, U(f), vs) - lift(R, U(f[1:] - .5), vs)
        p = p / (np.percentile(p, 85) + 1e-6)
        c = np.concatenate([[0], np.cumsum(p)])
        at = carry(M, [(float(U(f).mean()), .5)])[0, 0]      # the detector's own idea of the two sides, for when wires are faint
        a, b = ((carry(np.linalg.inv(M), [(at, MID + k * half(at))])[0, 1] - .5) / (1 + .2 * float(U(f).mean())) + .5 for k in (-1, 1))
        # The colour changes at the side of the board too, which still shows when the wires are faint.
        tone = np.stack([lift(soft[..., k], np.linspace(U(lo) + .02, U(hi), 60), vs) for k in range(soft.shape[2])], -1)
        step = np.zeros(len(vs))
        step[3:-3] = np.linalg.norm(tone[6:] - tone[:-6], axis=1)
        step = step / (np.sort(step)[-8:].mean() + 1e-6)
        best = None
        for i in range(8, 40):
            for j in range(61, 93):
                w = j - i
                k = 9
                inside = min((c[i + 14] - c[i]) / 14, (c[j] - c[j - 14]) / 14, (c[j] - c[i]) / w)
                sc = .3 * step[i] + .3 * step[j - 1] + inside - .5 * (c[i] - c[i - k + 1]) / (k - 1) - .5 * (c[min(101, j + k)] - c[j]) / k - .6 * abs(w * .02 - 1.19) - 2 * max(0.0, abs((vs[i] + vs[j - 1]) / 2 - (a + b) / 2 - .03) - .05)
                if best is None or sc > best[0]:
                    best = (sc, vs[i], vs[j - 1])
        got.append(best[1:])
    w = [b - a for a, b in got]
    if max(w) / min(w) > 1.2:                            # one end is hidden: use the shape of the clearer end for both
        a, b = min(got, key=lambda x: abs(x[1] - x[0] - 1.19))
        got = [(a, b), (a, b)]
    out, us = [], (np.linspace(.03, .55, 30), np.linspace(.7, 1.15, 30))
    for (a, b), uu in zip(got, us):
        fine = np.linspace(-.3, 1.3, 321)
        p = lift(S, uu, fine)
        val = lambda q: np.interp(q, fine, p)
        tries = [(val(lo + (hi - lo) * np.arange(6) / 5).mean() - val(lo + (hi - lo) * (np.arange(5) + .5) / 5).mean() - 2 * abs(i1 - .08) - 2 * abs(i2 - .08), lo, hi)
                 for i1 in np.arange(.04, .125, .01) for i2 in np.arange(.04, .125, .01) for lo, hi in [(a + (b - a) * i1, b - (b - a) * i2)]]
        out.append(max(tries)[1:])
    put = lambda u, v: (u, (v - .5) * (1 + .2 * u) + .5)
    here = np.float32([put(.25, 0), put(.95, 0), put(.95, 1), put(.25, 1)])
    there = carry(M, [put(.25, out[0][0]), put(.95, out[1][0]), put(.95, out[1][1]), put(.25, out[0][1])])
    # Moving across the neck must not slide the wires along it, so only the across part of the change is kept.
    X = cv2.getPerspectiveTransform(here, carry(np.linalg.inv(M), there))
    q = carry(X, NECK)
    q[:, 0] = NECK[:, 0]
    return cv2.getPerspectiveTransform(NECK, carry(M, q)), float(np.mean([b - a for a, b in got]))


def polish(R, S, M, strings=0.5, across=1.0):
    """Nudge all four corners together until the wires and strings lie on the lines they should."""
    import cv2
    from scipy.optimize import minimize
    f = np.arange(0, 17)
    v = np.linspace(.08, .92, 7)
    line = lambda u, w: np.stack([u, (w - .5) * (1 + .2 * u) + .5], -1)
    wires, gaps = (line(*(a.ravel() for a in np.meshgrid(U(x), v))) for x in (f, f[1:] - .5))
    us = np.linspace(.03, 1.2, 40)
    strs, between = (line(*(a.ravel() for a in np.meshgrid(us, w))) for w in (np.arange(6) / 5, (np.arange(5) + .5) / 5))

    def look(img, H_, p):
        q = carry(H_, p)
        got = cv2.remap(img, q[None, :, 0].astype(np.float32), q[None, :, 1].astype(np.float32), cv2.INTER_LINEAR, borderValue=-1)[0]
        got = got[got >= 0]
        return float(got.mean()) if len(got) > 0.5 * len(p) else 0.0
    q0 = carry(M, NECK)
    scale = np.float32([[8, 3 * across]] * 4)

    def cost(x, r, s, keep=.03):
        Hq = cv2.getPerspectiveTransform(NECK, np.float32(q0 + x.reshape(4, 2) * scale))
        return -(look(r, Hq, wires) - .7 * look(r, Hq, gaps) + strings * (look(s, Hq, strs) - look(s, Hq, between))) + keep * float((x ** 2).mean())
    x = np.zeros(8)
    for blur in (3.0, 1.2):
        r, s = cv2.GaussianBlur(R, (0, 0), blur), cv2.GaussianBlur(S, (0, 0), min(1.5, blur))
        x = minimize(cost, x, args=(r, s), method="Powell", options={"maxiter": 6, "xtol": .02, "ftol": 1e-4}).x
    Hq = cv2.getPerspectiveTransform(NECK, np.float32(q0 + x.reshape(4, 2) * scale))
    return Hq, look(R, Hq, wires) - .7 * look(R, Hq, gaps)


def necks(clip, finder=None, debug=None):
    """Marks for every camera angle that shows a neck clearly: [{"t", "corners", "conf", "share"}]."""
    import cv2
    finder = finder or Finder()
    frames = key_frames(clip)
    some = frames[::max(1, len(frames) // 12)]             # left-handed players and mirrored videos point the other way
    mirror = bool(sum(finder(im, True)[0] for _, im in some) > sum(finder(im)[0] for _, im in some))
    found = [(c, t, im, q) for t, im in frames for c, q in [finder(im, mirror)] if c > 0.5]
    out = []
    for a in angles(found):
        n = len(a["all"])
        if n < 3:                                      # one glimpse is not enough to vote on
            continue
        flat, P, quad, spread = flatten(a)
        h, w = a["im"].shape[:2]
        nut = quad[1:3].mean(0)
        edge = bool(min(nut[0], w - nut[0]) < .05 * w or min(nut[1], h - nut[1]) < .03 * h)
        got = fit_frets(flat, edge)
        if got is None:
            continue
        M, why = got
        corners = carry(np.linalg.inv(P) @ M, NECK)
        sure = float(np.mean([x[3] for x in a["all"]]))
        # Comb contrast says the frets are really there; lead says no other numbering of them fits as well.
        conf = min(1.0, max(0.0, why["comb"] / .3)) * min(1.0, max(0.0, .5 + why["lead"])) * min(1.0, sure / .8) * min(1.0, .6 + n / 10)
        row = {"t": round(a["t"], 2), "corners": (corners / [w, h]).round(4).tolist(), "conf": round(conf, 2), "share": round(n / max(1, len(frames)), 2)}
        if debug is not None:
            debug.append({**row, **why, "n": n, "flat": flat, "M": M, "spread": spread, "edge": edge})
        out.append(row)
    return out


# ---------------------------------------------------------------- watching the whole clip

HANDS = 8                                             # hand looks a second; hands hold a shape much longer than 1/8 s
POSE = 0.4                                            # seconds between finding the neck again
ZONE = (1.0, 2.4, -2.0, 3.0)                          # where the picking hand works, in neck units: (u0, u1, v0, v1)
ZW, ZH = 56, 100


class Hands:
    """MediaPipe's own two hand networks, run through OpenVINO instead of MediaPipe: the same weights in a fraction of the
    time. The palm network looks for hands; after that each hand is followed from where its joints were last time."""

    def __init__(self, threads=2):
        import zipfile
        import openvino as ov
        core, z = ov.Core(), zipfile.ZipFile(HAND)
        core.set_property({"CACHE_DIR": str(MODELS / "ov-cache")})
        opt = {"INFERENCE_NUM_THREADS": threads, "PERFORMANCE_HINT": "LATENCY"}
        names = ("hand_detector.tflite", "hand_landmarks_detector.tflite")
        for n in names:
            if not (HAND.parent / n).exists():            # OpenVINO reads these from disk only, so unpack them once
                new = HAND.parent / f"{n}.{os.getpid()}"
                new.write_bytes(z.read(n))
                new.replace(HAND.parent / n)
        self.palm, self.joints = (core.compile_model(str(HAND.parent / n), "CPU", opt) for n in names)
        a = []
        for n, k in ((24, 2), (12, 6)):
            y, x = np.mgrid[:n, :n]
            a.append(np.repeat(np.stack([(x + .5) / n, (y + .5) / n], -1).reshape(-1, 2), k, 0))
        self.anchors = np.concatenate(a)
        self.boxes = []                               # (centre x, centre y, size, angle) for each hand being followed

    def find(self, im, sure=.45):
        import cv2
        h, w = im.shape[:2]
        s = 192 / max(h, w)
        pad = np.zeros((192, 192, 3), np.float32)
        r = cv2.resize(im, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        pad[:r.shape[0], :r.shape[1]] = r / 255.0
        o = self.palm(pad[None])
        reg, sc = o[0][0], 1 / (1 + np.exp(-np.clip(o[1][0, :, 0], -50, 50)))
        out = []
        for i in np.argsort(-sc)[:40]:
            if sc[i] < sure:
                break
            c = (reg[i, :2] / 192 + self.anchors[i]) * 192 / s
            size = float(max(reg[i, 2:4])) / s
            p0, p2 = (reg[i, 4:].reshape(7, 2)[[0, 2]] / 192 + self.anchors[i]) * 192 / s
            ang = float(np.arctan2(p2[0] - p0[0], -(p2[1] - p0[1])))         # 0 when the fingers point straight up
            c = c + np.array([np.sin(ang), -np.cos(ang)]) * .5 * size
            if all(np.hypot(*(c - b[:2])) > .5 * size for b in out):
                out.append((float(c[0]), float(c[1]), 2.6 * size, ang))
        return out

    def read(self, im, box):
        """21 joints in the picture's pixels, and how sure it is that this is a hand."""
        import cv2
        x, y, size, ang = box
        c, s = np.cos(ang) * size / 224, np.sin(ang) * size / 224
        A = np.float32([[c, -s, x - 112 * c + 112 * s], [s, c, y - 112 * s - 112 * c]])          # crop -> picture
        crop = cv2.warpAffine(im, A, (224, 224), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        o = self.joints((crop / np.float32(255))[None])
        p = o[0][0].reshape(21, 3)
        xy = p[:, :2] @ A[:, :2].T + A[:, 2]
        return np.concatenate([xy, p[:, 2:] * size / 224], 1).astype(np.float32), float(o[1][0, 0])

    def __call__(self, im, look=True):
        """[(joints, sure)] for up to two hands. look: also search the picture when fewer than two are being followed."""
        boxes = list(self.boxes)
        if look and len(boxes) < 2:
            boxes += [b for b in self.find(im) if all(np.hypot(b[0] - o[0], b[1] - o[1]) > .35 * max(b[2], o[2]) for o in boxes)]
        out, self.boxes = [], []
        for b in boxes[:3]:
            j, sure = self.read(im, b)
            if sure < .5 or len(out) == 2 or any(np.linalg.norm(j[:, :2] - k[:, :2], axis=1).mean() < .15 * b[2] for k, _ in out):
                continue
            q = j[[0, 1, 2, 3, 5, 6, 9, 10, 13, 14, 17, 18], :2]
            m = ((j[5] + j[13]) / 2 + j[9])[:2] / 2 - j[0, :2]
            ang = float(np.arctan2(m[0], -m[1]))
            R = np.array([[np.cos(ang), np.sin(ang)], [-np.sin(ang), np.cos(ang)]])
            t = q @ R.T
            lo, hi = t.min(0), t.max(0)
            size = float(max(hi - lo))
            c = R.T @ ((lo + hi) / 2 - [0, .1 * (hi - lo)[1]])
            self.boxes.append((float(c[0]), float(c[1]), 2.0 * size, ang))
            out.append((j, sure))
        return out


def luma(f):
    """The brightness of a video frame, straight from the decoder with no conversion."""
    p = f.planes[0]
    return np.frombuffer(p, np.uint8).reshape(-1, p.line_size)[:f.height, :f.width]


def points_left(quad):
    return bool(quad[[0, 3], 0].mean() < quad[[1, 2], 0].mean())


def references(clip, marks, finder):
    """What the neck looks like at each mark, to recognise it by: [(picture, points, detector's corners, true corners)]."""
    import av
    refs = []
    with av.open(str(clip)) as c:
        st = c.streams.video[0]
        for m in marks:
            c.seek(int(max(0, m["t"] - .02) / st.time_base), stream=st)
            f = next((f for f in c.decode(st) if f.pts * st.time_base >= m["t"] - .021), None)
            if f is None:
                continue
            g = luma(f).copy()
            q = np.float32([[x * g.shape[1], y * g.shape[0]] for x, y in m["corners"]])
            sure, rough = finder(f.to_ndarray(format="bgr24"), points_left(q))
            refs.append((g, neck_spots(g, q), rough if sure > .3 else None, q))
    return refs


def locate(g, f, refs, finder):
    """Find a marked neck in a frame from nothing: the detector says roughly where, following points makes it exact."""
    import cv2
    if not refs:
        return None
    sure, rough = finder(f.to_ndarray(format="bgr24"), points_left(refs[0][3]))
    best = None
    if sure < .3 or all(r[2] is None for r in refs):      # the detector sees nothing: try right where the neck was marked
        for pic, pts, _, q in refs:
            got = follow((pic, pts), g, pts, q, .4)
            if got is not None and cv2.isContourConvex(got[0]) and (best is None or got[2] > best[0]):
                best = (got[2], got[0])
        return None if best is None else best[1]
    for pic, pts, was, q in refs:
        if was is None or len(pts) < 20:
            continue
        M = cv2.getPerspectiveTransform(was, rough)
        # Bring the frame to the size and tilt of the reference first: points are only recognised at a similar size.
        flat = cv2.warpPerspective(g, np.linalg.inv(M), g.shape[::-1])
        got = follow((pic, pts), flat, pts, q, .3)
        if got is not None:
            now = carry(M, got[0])
            if cv2.isContourConvex(now) and (best is None or got[2] > best[0]):       # the angle most points agree with
                best = (got[2], now)
    return None if best is None else best[1]


_tools: dict = {}


def watch_part(clip, t0, t1, refs, hands=True, threads=2):
    """One stretch of the clip. Every frame gives a small picture of the picking zone; the neck and the hands are looked
    for a few times a second. Returns plain arrays so parts can run in separate processes."""
    import av
    import cv2
    cv2.setNumThreads(threads)
    if "finder" not in _tools:                        # each process loads the networks once and keeps them
        _tools["finder"], _tools["hands"] = Finder(threads), Hands(threads)
    finder, lm = _tools["finder"], _tools["hands"] if hands else None
    if lm is not None:
        lm.boxes = []
    anchor = None                                     # (picture, points on the neck, where they were last seen, corners)
    u0, u1, v0, v1 = ZONE
    corners_uv = np.float32([[u0, v0], [u1, v0], [u1, v1], [u0, v1]])
    corners_px = np.float32([[0, 0], [ZW, 0], [ZW, ZH], [0, ZH]])
    out = {"poses": [], "hands": [], "zt": [], "zone": [], "shot": []}
    quad, tried, hand_t, thumb, shot, k, wait = None, -9.0, -9.0, None, int(t0 * 1000), None, POSE
    with av.open(str(clip)) as c:
        st = c.streams.video[0]
        st.thread_type = "AUTO"
        st.codec_context.thread_count = threads
        c.seek(int(t0 / st.time_base), stream=st)
        for f in c.decode(st):
            t = float(f.pts * st.time_base)
            if t < t0:
                continue
            if t >= t1:
                break
            g = luma(f)
            small = cv2.resize(g[::8, ::8], (48, 27), interpolation=cv2.INTER_AREA).astype(np.float32)
            if thumb is not None and np.abs(small - thumb).mean() > 14:        # the camera changed
                quad, anchor, tried, shot, wait = None, None, -9.0, int(t * 1000), POSE
                if lm is not None:
                    lm.boxes = []
            thumb = small
            if t - tried >= wait:
                tried, got = t, None
                if anchor is not None:
                    res = follow(anchor[:2], g, anchor[2], anchor[3])
                    if res is not None and np.linalg.norm(res[0] - quad, axis=1).max() < .25 * np.ptp(quad, axis=0).max():
                        got, anchor = res[0], (*anchor[:2], res[1], anchor[3])
                if got is None:
                    got = locate(g, f, refs, finder)
                    if got is not None:
                        new = neck_spots(g, got)
                        anchor = (g.copy(), new, new, got)
                if got is not None:
                    quad, k, wait = got, t, POSE
                    out["poses"].append((t, shot, got))
                else:
                    wait = min(1.6, wait * 1.5)            # no guitar here: look less often
                    if k is None or t - k > 1.2:
                        quad = anchor = None
            if quad is None:
                continue
            uv = cv2.getPerspectiveTransform(NECK, np.float32(quad))
            zone = carry(uv, corners_uv)
            if np.abs(zone).max() < 1e4:
                z = cv2.warpPerspective(g, cv2.getPerspectiveTransform(zone, corners_px), (ZW, ZH), flags=cv2.INTER_AREA)
                out["zt"].append(t)
                out["zone"].append(z)
                out["shot"].append(shot)
            if lm is not None and t - hand_t >= 1 / HANDS - .01:
                hand_t = t
                q = carry(uv, [[-.3, -1.2], [2.1, -1.2], [2.1, 2.4], [-.3, 2.4]])
                lo, hi = q.min(0).clip(0, [g.shape[1], g.shape[0]]).astype(int), q.max(0).clip(0, [g.shape[1], g.shape[0]]).astype(int)
                if min(hi - lo) < 60:
                    continue
                im = f.to_ndarray(format="rgb24")[lo[1]:hi[1], lo[0]:hi[0]]
                lm.boxes = [(x - lo[0], y - lo[1], *more) for x, y, *more in lm.boxes]          # the window moves with the neck
                for j, sure in lm(im):
                    out["hands"].append((t, shot, j + np.float32([lo[0], lo[1], 0]), sure))
                lm.boxes = [(x + lo[0], y + lo[1], *more) for x, y, *more in lm.boxes]
    out["zone"] = np.array(out["zone"], np.uint8).reshape(-1, ZH, ZW)
    out["zt"], out["shot"] = np.array(out["zt"]), np.array(out["shot"])
    return out


def watch_all(clip, marks, spans, workers=3, threads=2, progress=None):
    """Watch the useful stretches of a clip in a few processes at once."""
    from concurrent.futures import ProcessPoolExecutor, as_completed
    refs = references(clip, marks, Finder(6))
    jobs = []
    total = sum(b - a for a, b in spans)
    piece = max(12.0, total / (workers * 3))
    for a, b in spans:
        n = max(1, round((b - a) / piece))
        e = np.linspace(a, b, n + 1)
        jobs += [(float(x), float(y)) for x, y in zip(e, e[1:])]
    parts = {}
    if workers < 2 or len(jobs) < 2:
        for j in jobs:
            parts[j] = watch_part(str(clip), *j, refs, True, threads)
    else:
        with ProcessPoolExecutor(workers) as ex:
            fs = {ex.submit(watch_part, str(clip), *j, refs, True, threads): j for j in jobs}
            for i, f in enumerate(as_completed(fs)):
                parts[fs[f]] = f.result()
                if progress:
                    progress((i + 1) / len(jobs))
    ps = [parts[j] for j in sorted(parts)]
    out = {k: [x for p in ps for x in p[k]] for k in ("poses", "hands")}
    for k in ("zt", "shot"):
        out[k] = np.concatenate([p[k] for p in ps]) if ps else np.zeros(0)
    out["zone"] = np.concatenate([p["zone"] for p in ps]) if ps else np.zeros((0, ZH, ZW), np.uint8)
    return out


# ---------------------------------------------------------------- reading the hands

def left_hand(seen):
    """Where the four fretting fingertips are: [(t, [(fret, string), ...])], first finger first, and which way up it is.

    The fingers reach over the strings from the high E side whichever way the guitar is held or filmed, so if they seem to
    come from the low E side the neck was marked upside down and every string is counted from the other end."""
    import cv2
    pt = np.array([p[0] for p in seen["poses"]])
    rows, lean = [], []
    for t, shot, j, sure in seen["hands"]:
        i = int(np.searchsorted(pt, t))
        near = [k for k in (i - 1, i) if 0 <= k < len(pt) and seen["poses"][k][1] == shot and abs(pt[k] - t) < 1.3]
        if not near:
            continue
        a, b = near[0], near[-1]
        w = (t - pt[a]) / (pt[b] - pt[a]) if b != a and pt[b] > pt[a] else 0.0
        q = seen["poses"][a][2] * (1 - w) + seen["poses"][b][2] * w
        uv = carry(cv2.getPerspectiveTransform(np.float32(q), NECK), j[:, :2])
        tips = uv[[8, 12, 16, 20]]
        on = (tips[:, 0] > -.05) & (tips[:, 0] < 1.4) & (tips[:, 1] > -.7) & (tips[:, 1] < 1.7)
        if on.sum() < 3:
            continue
        lean.append(float(uv[[5, 9, 13, 17], 1].mean() - tips[:, 1].mean()))
        rows.append((t, tips))
    flip = bool(len(lean) > 20 and np.median(lean) < -.15)
    out = []
    for t, p in rows:
        s = string_of(p[:, 0], p[:, 1])
        out.append((t, [(round(float(f), 2), round(float(5 - x if flip else x), 2)) for f, x in zip(fret_of(p[:, 0].clip(-.2, 1.7)), s)]))
    return out, flip


def swing(seen, flip=False):
    """How far down the picking hand is in every frame, with no hand model: strumming hands are a blur, but a blur has a
    place. The biggest change in the picking zone within a stretch is the hand going up and down; the middle of
    everything that is not background says which way is down. Returns (times, position, travel in neck widths)."""
    t, z, shot = seen["zt"], seen["zone"], seen["shot"]
    x, size = np.full(len(t), np.nan), np.zeros(len(t))
    if len(t) < 60:
        return t, x, size
    row = np.linspace(ZONE[2], ZONE[3], ZH)[:, None]
    cuts = np.flatnonzero((np.diff(t) > .3) | (np.diff(shot) != 0)) + 1
    for part in np.split(np.arange(len(t)), cuts):
        for c in np.array_split(part, max(1, len(part) // 1200)):
            if len(c) < 60:
                continue
            f = z[c].astype(np.float32)
            d = np.abs(f - np.median(f[::max(1, len(c) // 150)], 0))
            d = np.where(d > 16, np.minimum(d, 60), 0)
            mid = (d * row).sum((1, 2)) / (d.sum((1, 2)) + 1e-6)
            y = f[:, ::4, ::4].reshape(len(c), -1)
            y = y - y.mean(0)
            v = np.linalg.svd(y[::max(1, len(c) // 250)], full_matrices=False)[2][0]
            p = y @ v
            r = np.corrcoef(p, mid)[0, 1]
            if not np.isfinite(r) or abs(r) < .25:         # cannot tell which way is down
                continue
            x[c] = p / (p.std() + 1e-6) * np.sign(r) * (-1 if flip else 1)
            size[c] = np.percentile(mid, 90) - np.percentile(mid, 10)
    return t, x, size


def strokes(seen, onsets, flip=False, block=10.0):
    """Down and up strokes at the moments a string was heard: [(t, dir, conf)], and the evidence for each stretch.

    Evidence: a strumming hand is fastest just as it crosses the strings, so it must move more when the sound says a string
    was hit than at the same moments shifted in time. Stretches that fail this give no strokes at all."""
    t, x, size = swing(seen, flip)
    onsets = np.asarray(onsets, float)
    ok = np.isfinite(x)
    if ok.sum() < 60 or not len(onsets):
        return [], []
    tt, xx = t[ok], x[ok]

    def move(s):
        """Travel over 0.16 s around each moment, nan where the hand was not watched."""
        i = np.clip(np.searchsorted(tt, s), 1, len(tt) - 1)
        there = np.minimum(np.abs(tt[i] - s), np.abs(tt[i - 1] - s)) < .06
        return np.where(there, np.interp(s + .08, tt, xx) - np.interp(s - .08, tt, xx), np.nan)
    # Sound and picture are rarely in step: in the test lessons the sound came about 0.1 s late. Find the offset once for the
    # whole clip. The window is narrow on purpose: half a strum either way the hand is just as fast but going the other way.
    lags = np.arange(-.18, .021, .02)
    speed = np.array([np.nanmean(np.abs(move(onsets + g))) for g in lags])
    lag = float(lags[int(np.argmax(np.convolve(np.pad(speed, 1, "edge"), [.25, .5, .25], "valid")))])
    if lag > 0.01 or lag < -.17:                           # best at the rim: there is no real peak in here
        return [], []
    m, sound, onsets = move(onsets + lag), onsets, onsets + lag
    shifts = np.concatenate([np.arange(.07, .8, .045), -np.arange(.07, .8, .045)])
    other = np.array([np.abs(move(onsets + s)) for s in shifts])
    out, proof = [], []
    for a in np.arange(tt[0], tt[-1], block):
        k = (onsets >= a - block / 2) & (onsets < a + block * 1.5) & np.isfinite(m)       # judged with its neighbours: 20 s of playing
        here = (onsets >= a) & (onsets < a + block) & np.isfinite(m)
        if k.sum() < 16:
            continue
        real = float(np.abs(m[k]).mean())
        o = np.nanmean(other[:, k], 1)
        sz = float(np.median(size[ok][(tt >= a) & (tt < a + block)])) if ((tt >= a) & (tt < a + block)).any() else 0.0
        good = bool(real > 1.15 * o.mean() and real >= np.percentile(o, 90) and sz > .35)
        proof.append({"start": round(float(a), 2), "end": round(float(a + block), 2), "real": round(real, 3), "chance": round(float(o.mean()), 3), "travel": round(sz, 2), "lag": round(lag, 2), "ok": good})
        if good:
            out += [(float(s), "D" if v > 0 else "U", round(float(min(1.0, abs(v) / 1.2)), 2)) for s, v in zip(sound[here], m[here]) if abs(v) > .3]
    return out, proof
