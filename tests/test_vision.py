"""Video logic that can be checked without a video."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import vision, watch                                                                      # noqa: E402

G, EM = (3, 2, 0, 0, 3, 3), (0, 2, 2, 0, 0, 0)


def tips(shape, idle=(9.0, 6.0)):
    """Four fingertips a little behind the frets of a shape, spare fingers hovering out of the way."""
    p = [[f - .35, float(s)] for f, s in sorted((f, s) for s, f in enumerate(shape) if f)]
    return p + [list(idle)] * (4 - len(p))


def drawn_neck():
    """A flat neck drawn from the fret rule, with dots, as flatten() would give it."""
    import cv2
    im = np.full((vision.H, vision.W, 3), 40, np.uint8)
    cx = lambda f: int(.15 * vision.W / 1.5 + float(vision.U(f)) * 700)
    for f in range(20):
        x = cx(f)
        h = int(vision.half(x))
        cv2.line(im, (x, int(vision.MID) - h), (x, int(vision.MID) + h), (210, 210, 210), 3)
    for f in (3, 5, 7, 9, 12, 15, 17):
        cv2.circle(im, ((cx(f - 1) + cx(f)) // 2, int(vision.MID)), 5, (230, 230, 230), -1)
    return im, cx


def test_neck_positions_go_both_ways():
    for s in range(6):
        for f in (1, 5, 12):
            u, v = vision.spot(s, f)
            assert abs(float(vision.string_of(u, v)) - s) < 1e-6 and f - 1 < float(vision.fret_of(u)) < f


def test_fret_comb_finds_the_right_frets():
    im, cx = drawn_neck()
    M, why = vision.fit_frets(im)
    for f in (0, 3, 7, 12):
        assert abs(vision.carry(M, [(float(vision.U(f)), .5)])[0, 0] - cx(f)) < 6
    assert why["comb"] > .3


def test_blank_picture_gives_no_confident_neck():
    got = vision.fit_frets(np.random.default_rng(0).integers(90, 110, (vision.H, vision.W, 3)).astype(np.uint8))
    assert got is None or got[1]["comb"] < .18


def picking(phase, n=1500, fps=25, beat=.5):
    """A bright hand going up and down across the strings, one full swing each beat."""
    t = np.arange(n) / fps
    zone = np.full((n, vision.ZH, vision.ZW), 50, np.uint8)
    pos = 50 - 28 * np.cos(2 * np.pi * (t - phase) / beat)
    for z, p in zip(zone, pos):
        z[int(p) - 8:int(p) + 8, 20:40] = 200
    return {"zt": t, "zone": zone, "shot": np.zeros(n, int)}


def test_strokes_go_the_right_way_and_need_the_sound():
    seen = picking(0.0)
    on = np.arange(2, 56, .25) + .125 + .08                         # sound a little late, as in real clips
    st, proof = vision.strokes(seen, on)
    assert len(st) > 150
    want = ["D" if round((t - .205) / .25) % 2 == 0 else "U" for t, _, _ in st]
    assert np.mean([a[1] == b for a, b in zip(st, want)]) > .98
    flip, _ = vision.strokes(seen, on, flip=True)
    assert flip[0][1] != st[0][1]
    random = np.sort(np.random.default_rng(1).uniform(2, 56, 200))
    assert len(vision.strokes(seen, random)[0]) < 40


def test_a_still_hand_gives_no_strokes():
    seen = picking(0.0)
    seen["zone"][:] = seen["zone"][0]
    assert vision.strokes(seen, np.arange(2, 56, .25))[0] == []


def test_shape_score_picks_the_held_chord():
    w = {"used_left": True, "left": [[t, tips(G)] for t in np.arange(0, 4, .125)]}
    assert watch.shape_score(w, [(0, 4)], G) > .8 > watch.shape_score(w, [(0, 4)], EM)
    assert watch.held(w, [(0, 4)], [EM, G])[0] == G
    assert watch.held({"used_left": False}, [(0, 4)], [EM, G]) == [EM, G]
    assert watch.held(w, [(10, 14)], [EM, G]) == [EM, G]


def test_hints_stay_quiet_unless_trusted():
    w = {"used_left": True, "used_right": True, "hand": [[1.0, 5.1, 7.2], [1.1, 5.3, 7.0]], "strokes": [{"t": 2.0, "dir": "U", "conf": .9}, {"t": 3.0, "dir": "D", "conf": .1}]}
    assert watch.left_hint(w, 1.05)[0] > 5 and watch.left_hint(w, 9) is None
    assert watch.stroke_dir(w, 2.03) == "U" and watch.stroke_dir(w, 2.2) is None and watch.stroke_dir(w, 3.0) is None
    off = {**w, "used_left": False, "used_right": False}
    assert watch.left_hint(off, 1.05) is None and watch.stroke_dir(off, 2.0) is None
    assert watch.left_hint({"used": True, "hand": [[1.0, 5, 7]]}, 1.0) == (5.0, 7.0)                 # files from before


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))
