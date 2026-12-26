"""Chord names to playable chord shapes."""
from __future__ import annotations
import itertools
import re
from functools import lru_cache

from .config import FLAT_NAMES, NOTE_NAMES

PC = {n: i for i, n in enumerate(NOTE_NAMES)} | {n: i for i, n in enumerate(FLAT_NAMES)} | {
    "Cb": 11, "Fb": 4, "E#": 5, "B#": 0}

QUALITIES = {
    "maj": (0, 4, 7), "min": (0, 3, 7), "5": (0, 7), "1": (0,), "dim": (0, 3, 6), "aug": (0, 4, 8),
    "sus2": (0, 2, 7), "sus4": (0, 5, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10), "minmaj7": (0, 3, 7, 11), "dim7": (0, 3, 6, 9), "hdim7": (0, 3, 6, 10),
    "maj6": (0, 4, 7, 9), "min6": (0, 3, 7, 9), "9": (0, 4, 7, 10, 2), "maj9": (0, 4, 7, 11, 2),
    "min9": (0, 3, 7, 10, 2), "add9": (0, 4, 7, 2), "madd9": (0, 3, 7, 2), "7sus4": (0, 5, 7, 10),
    "11": (0, 4, 7, 10, 5), "min11": (0, 3, 7, 10, 5), "13": (0, 4, 7, 10, 9), "maj13": (0, 4, 7, 11, 9),
    "min13": (0, 3, 7, 10, 9), "7#9": (0, 4, 7, 10, 3), "7b9": (0, 4, 7, 10, 1),
    "69": (0, 4, 7, 9, 2),
}
DISPLAY = {
    "maj": "", "min": "m", "5": "5", "1": "5", "dim": "dim", "aug": "aug", "sus2": "sus2", "sus4": "sus4",
    "7": "7", "maj7": "maj7", "min7": "m7", "minmaj7": "m(maj7)", "dim7": "dim7", "hdim7": "m7b5",
    "maj6": "6", "min6": "m6", "9": "9", "maj9": "maj9", "min9": "m9", "add9": "add9", "madd9": "m(add9)",
    "7sus4": "7sus4", "11": "11", "min11": "m11", "13": "13", "maj13": "maj13", "min13": "m13",
    "7#9": "7#9", "7b9": "7b9", "69": "6/9",
}
# Tones that can be left out of a fretted voicing without losing the chord.
OPTIONAL = {"7": {7}, "maj7": {7}, "min7": {7}, "9": {7}, "maj9": {7}, "min9": {7}, "11": {7, 4}, "min11": {7},
            "13": {7}, "maj13": {7}, "min13": {7}, "maj6": {7}, "min6": {7}, "7#9": {7}, "7b9": {7},
            "7sus4": {7}, "69": {7}, "add9": set(), "madd9": set()}
DEGREE = {"1": 0, "b2": 1, "2": 2, "b3": 3, "3": 4, "4": 5, "b5": 6, "5": 7, "#5": 8, "b6": 8, "6": 9,
          "b7": 10, "7": 11, "bb7": 9, "9": 2, "b9": 1, "#9": 3, "11": 5, "13": 9, "#4": 6}

# Shapes guitarists actually use first, relative to the nut or capo. Low string to high, None = not played.
OPEN = {
    (0, "maj"): (None, 3, 2, 0, 1, 0), (9, "maj"): (None, 0, 2, 2, 2, 0), (7, "maj"): (3, 2, 0, 0, 0, 3),
    (4, "maj"): (0, 2, 2, 1, 0, 0), (2, "maj"): (None, None, 0, 2, 3, 2),
    (9, "min"): (None, 0, 2, 2, 1, 0), (4, "min"): (0, 2, 2, 0, 0, 0), (2, "min"): (None, None, 0, 2, 3, 1),
    (0, "maj7"): (None, 3, 2, 0, 0, 0), (5, "maj7"): (None, None, 3, 2, 1, 0), (9, "maj7"): (None, 0, 2, 1, 2, 0),
    (2, "maj7"): (None, None, 0, 2, 2, 2), (7, "maj7"): (3, 2, 0, 0, 0, 2), (4, "maj7"): (0, 2, 1, 1, 0, 0),
    (9, "min7"): (None, 0, 2, 0, 1, 0), (4, "min7"): (0, 2, 2, 0, 3, 0), (2, "min7"): (None, None, 0, 2, 1, 1),
    (9, "7"): (None, 0, 2, 0, 2, 0), (4, "7"): (0, 2, 0, 1, 0, 0), (2, "7"): (None, None, 0, 2, 1, 2),
    (7, "7"): (3, 2, 0, 0, 0, 1), (0, "7"): (None, 3, 2, 3, 1, 0), (11, "7"): (None, 2, 1, 2, 0, 2),
    (2, "sus4"): (None, None, 0, 2, 3, 3), (2, "sus2"): (None, None, 0, 2, 3, 0),
    (9, "sus4"): (None, 0, 2, 2, 3, 0), (9, "sus2"): (None, 0, 2, 2, 0, 0), (4, "sus4"): (0, 2, 2, 2, 0, 0),
    (9, "7sus4"): (None, 0, 2, 0, 3, 0), (4, "7sus4"): (0, 2, 0, 2, 0, 0), (0, "add9"): (None, 3, 2, 0, 3, 0),
    (7, "sus4"): (3, 3, 0, 0, 1, 3), (0, "sus2"): (None, 3, 0, 0, 1, 3),
    (9, "9"): (None, 0, 2, 4, 2, 3), (4, "9"): (0, 2, 0, 1, 0, 2),
}
# Where the usual fingering differs from what the general rule below would pick.
FINGERS = {(None, None, 0, 2, 3, 2): (0, 0, 0, 1, 3, 2), (None, 0, 2, 4, 2, 3): (0, 0, 1, 3, 1, 2),
           (0, 2, 2, 0, 3, 0): (0, 1, 2, 0, 4, 0)}

# Movable shapes, as offsets from the root fret. Root on the low E string, then root on the A string.
MOVABLE = {
    0: {"maj": (0, 2, 2, 1, 0, 0), "min": (0, 2, 2, 0, 0, 0), "7": (0, 2, 0, 1, 0, 0), "min7": (0, 2, 0, 0, 0, 0),
        "maj7": (0, None, 1, 1, 0, None), "5": (0, 2, 2, None, None, None), "sus4": (0, 2, 2, 2, 0, 0)},
    1: {"maj": (None, 0, 2, 2, 2, 0), "min": (None, 0, 2, 2, 1, 0), "7": (None, 0, 2, 0, 2, 0),
        "min7": (None, 0, 2, 0, 1, 0), "maj7": (None, 0, 2, 1, 2, 0), "5": (None, 0, 2, 2, None, None),
        "sus2": (None, 0, 2, 2, 0, 0), "sus4": (None, 0, 2, 2, 3, 0), "9": (None, 0, -1, 0, 0, None),
        "7#9": (None, 0, -1, 0, 1, None)},
}


def parse(label: str, strict=False):
    """'C#:min7/b3' or 'C#m7' -> (root pc, quality, bass pc) or None for no chord."""
    label = (label or "").strip()
    if label in ("", "N", "X", "NC", "N.C."):
        return None
    m = re.match(r"^([A-G][#b]?)(.*)$", label)
    if not m:
        return None
    root = PC.get(m[1])
    rest = m[2].replace("6/9", "69")
    bass = None
    if "/" in rest:
        rest, b = rest.split("/", 1)
        if b in DEGREE and ":" in label:
            bass = (root + DEGREE[b]) % 12
        else:
            bass = PC.get(b, (root + DEGREE[b]) % 12 if b in DEGREE else None)
        if bass is None and strict:
            return None
    rest = rest.lstrip(":")
    rest = {"sus4(b7)": "7sus4", "sus4(b7,9)": "7sus4", "maj(9)": "add9", "7(#9)": "7#9", "7(b9)": "7b9", "min(9)": "madd9"}.get(rest, rest)
    rest = re.sub(r"\(.*\)$", "", rest) if rest not in QUALITIES and rest != "m(maj7)" else rest
    alias = {"": "maj", "m": "min", "M": "maj", "m7": "min7", "M7": "maj7", "6": "maj6", "m6": "min6",
             "m9": "min9", "m11": "min11", "m13": "min13", "sus": "sus4", "°": "dim", "+": "aug",
             "m7b5": "hdim7", "min7b5": "hdim7", "maj11": "maj9", "m(maj7)": "minmaj7", "mmaj7": "minmaj7", "mM7": "minmaj7", "7sus": "7sus4",
             "maj": "maj", "min": "min", "add2": "add9", "2": "sus2", "4": "sus4", "ø": "hdim7", "m(add9)": "madd9", "-": "min", "-7": "min7"}
    q = alias.get(rest, rest)
    if q not in QUALITIES and strict:
        return None
    if q not in QUALITIES:
        q = "min7" if q.startswith("min7") else "min" if q.startswith("m") and not q.startswith("maj") else \
            "7" if q.startswith("7") else "maj"
    return root, q, (root if bass is None else bass)


def tones(root, q):
    return {(root + i) % 12 for i in QUALITIES[q]}


def spell(pc, lo):
    """Name a pitch so it falls among the 12 fifths starting at `lo` (C is 0, G 1, F -1)."""
    p = (pc * 7 - lo) % 12 + lo
    return "FCGDAEB"[(p + 1) % 7] + ("#" * ((p + 1) // 7) if p >= 0 else "b" * -((p + 1) // 7)), p


STEP = {0: 0, 1: -5, 2: 2, 3: -3, 4: 4, 5: -1, 6: 6, 7: 1, 8: -4, 9: 3, 10: -2, 11: 5}


def name(root, q, bass=None, home=1):
    """`home` is the key's major tonic counted in fifths, so F major gives Bb and E major gives C#m."""
    minor = 3 in QUALITIES[q] and 4 not in QUALITIES[q]
    n, p = spell(root % 12, home - (2 if minor else 5))
    if len(n) > 2 or n in ("E#", "B#", "Cb", "Fb"):
        n = NOTE_NAMES[root % 12]
    s = n + DISPLAY[q]
    if bass is None or bass % 12 == root % 12:
        return s
    b = spell(bass % 12, p + STEP[(bass - root) % 12])[0]
    return s + "/" + (b if len(b) < 3 else NOTE_NAMES[bass % 12])


def fingers_needed(frets):
    """Fingers for a shape, allowing one index barre. Returns (count, barre?)."""
    pressed = [(s, f) for s, f in enumerate(frets) if f]
    if not pressed:
        return 0, False
    low = min(f for _, f in pressed)
    at_low = [s for s, f in pressed if f == low]
    above = len(pressed) - len(at_low)
    if len(at_low) >= 2:
        covered = [frets[s] for s in range(at_low[0], 6)]
        if all(f is None or f >= low for f in covered):
            return above + 1, True
    return len(pressed), False


@lru_cache(maxsize=4096)
def voicings(root, q, bass, tuning: tuple, capo=0, limit=12):
    """Playable shapes, best first. Frets are counted from the capo, the way players read them."""
    want = tones(root, q)
    need = want - {(root + i) % 12 for i in OPTIONAL.get(q, set())}
    open_pcs = [(t + capo) % 12 for t in tuning]
    std = [(b - a) for a, b in zip(tuning, tuning[1:])] == [5, 5, 5, 4, 5]
    shift = (tuning[1] + capo - 45) % 12
    rel = OPEN.get(((root - shift) % 12, q)) if std else None
    found = {}
    if rel is not None and bass == root:
        found[rel] = 100.0
    if std and bass == root:
        for s, table in MOVABLE.items():
            if q in table:
                r = (root - open_pcs[s]) % 12 
                if r + 3 <= 15 - capo and all(o is None or r + o >= 0 for o in table[q]):
                    found[tuple(None if o is None else r + o for o in table[q])] = 90.0 - r
    top = 15 if capo == 0 else max(5, 15 - capo)
    for base in range(0, top - 2):
        opts = []
        for s in range(6):
            o = [None]
            if open_pcs[s] in want | {bass}:
                o.append(0)
            o += [f for f in range(max(1, base), base + 4) if (open_pcs[s] + f) % 12 in want | {bass}]
            opts.append(o)
        for fr in itertools.product(*opts):
            on = [s for s in range(6) if fr[s] is not None]
            if len(on) < (2 if q in ("5", "1") else 3) or fr in found:
                continue
            if (open_pcs[on[0]] + fr[on[0]]) % 12 != bass:
                continue
            pcs = {(open_pcs[s] + fr[s]) % 12 for s in on}
            if not need <= pcs or (bass not in want and any((open_pcs[s] + fr[s]) % 12 == bass for s in on[1:])):
                continue
            pressed = [f for f in fr if f]
            if pressed and max(pressed) - min(pressed) > 3:
                continue
            n, barre = fingers_needed(fr)
            if n > 4:
                continue
            inner = (on[-1] - on[0] + 1) - len(on)
            opens = sum(1 for s in on if fr[s] == 0)
            low = min(pressed) if pressed else 0
            score = 6 * len(on) - 7 * inner - 1.1 * low - 1.5 * n - (2.5 if barre else 0)
            if opens and low > 4:                     # open strings under a hand high on the neck: rare
                continue
            score -= 3 if on[0] > 2 else 0
            score += 3 if want <= pcs else 0
            if q in ("5", "1"):
                score -= 8 * max(0, len(on) - 3) + 4 * opens * (low > 3)
            found[fr] = score
    ranked = sorted(found, key=lambda k: -found[k])
    return ranked[:limit]


def shape_info(fr, capo=0):
    pressed = [f for f in fr if f]
    base = 1 if not pressed or max(pressed) <= 4 else min(pressed)
    n, barre = fingers_needed(fr)
    # Give fingers from low fret to high fret, low string to high string.
    fing = [0] * 6
    if pressed:
        low = min(pressed)
        order = sorted((f, s) for s, f in enumerate(fr) if f)
        k = 1
        if barre:
            for f, s in order:
                if f == low:
                    fing[s] = 1
            order = [o for o in order if o[0] != low]
            k = 2
        spare = max(0, 4 - (k - 1) - len(order))
        prev = low
        for f, s in order:
            skip = min(spare, max(0, f - prev - 1)) if f != prev else 0
            k += skip
            spare -= skip
            fing[s] = min(k, 4)
            k += 1
            prev = f
    if tuple(fr) in FINGERS:
        fing, barre = list(FINGERS[tuple(fr)]), False
    return {"frets": list(fr), "base": base, "barre": min(pressed) if barre else 0, "fingers": fing, "capo": capo}
