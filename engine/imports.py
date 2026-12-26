"""Read a tab or chord sheet the user pasted, and compare it with what the app heard."""
from __future__ import annotations
import difflib
import re

from . import shapes
from .config import NOTE_NAMES

CHORD = re.compile(r"^\(?[A-G][#b]?(?:maj|min|m|M|dim|aug|sus|add|\+|°)?\d{0,2}(?:sus[24]?|add\d+|maj\d+|b5|#9|b9)*(?:/[A-G][#b]?)?\)?$")
LINE = re.compile(r"^\s*([A-Ga-g][#b]?)?\s*[|:]?([-\d\s|hpbrsx/\\~()<>*.=^vtPMTL]{6,})$")


def chord_lines(text):
    out = []
    for raw in text.splitlines():
        out += re.findall(r"\[([A-G][^\]\s]{0,9})\]", raw)          # ChordPro and Ultimate Guitar style
        toks = [t for t in re.split(r"[\s|]+", re.sub(r"\[[^\]]*\]", " ", raw)) if t and t not in ("-", "%", "x2", "x3", "x4", "N.C.")]
        if toks and sum(bool(CHORD.match(t)) for t in toks) >= max(1, 0.75 * len(toks)):
            out += [t.strip("()") for t in toks if CHORD.match(t)]
    return [c for c in out if CHORD.match(c)]


def tab_notes(text, strings):
    """ASCII tab, highest string on top. Returns (column, string, fret) in reading order."""
    block, out, col0 = [], [], 0
    for raw in text.splitlines() + [""]:
        m = LINE.match(raw.rstrip())
        if m and raw.count("-") >= 3:
            block.append(m[2])
            if len(block) < 6:
                continue
        if len(block) == 6:
            for k, row in enumerate(block):
                row = re.sub(r"\|[\s(]*(?:x\s*\d+|\d+\s*x)[\s)]*$", "|", row)          # "| x4" is a repeat, not fret 4
                for d in re.finditer(r"\d{1,2}", row):
                    if int(d[0]) <= 24:
                        out.append((col0 + d.start(), 5 - k, int(d[0])))
            col0 += max(map(len, block)) + 1
        block = []
    return sorted(out)


def _run(seq):
    return [x for i, x in enumerate(seq) if not i or x != seq[i - 1]]


def compare_text(text, song):
    if len(text) > 400_000:
        raise ValueError("That is too long to be one song.")
    chords = chord_lines(text)
    tab = tab_notes(text, song["tuning"]["strings"])
    if not chords and len(tab) < 6:
        raise ValueError("I could not find chords or tab lines in that text. Paste the whole tab, with its six string lines.")
    res = {"chords": None, "tab": None}
    m = re.search(r"capo[^\d\n]{0,12}(\d{1,2})", text, re.I)
    capo = int(m[1]) if m else None
    res["capo"] = capo
    if chords:
        def key(l):
            p = shapes.parse(l, strict=True) or shapes.parse(l, strict=":" not in l)   # skip names it cannot read
            if p is None:
                return None
            iv = shapes.QUALITIES[p[1]]
            return p[0], True if 3 in iv else False if 4 in iv else None      # None: power and sus chords fit both
        fits = lambda x, y: x[0] == y[0] and (x[1] == y[1] or None in (x[1], y[1]))
        theirs = _run([key(c) for c in chords if key(c)])
        heard = [(key(c["label"]), c["end"] - c["start"]) for c in song["chords"] if key(c["label"])]
        mine = _run([k for k, _ in heard])
        time = sum(d for _, d in heard) or 1
        steps = lambda q: set(zip(q, q[1:]))
        best = None
        # A sheet usually writes a repeated part once, so ask: are its chord changes in the song, and does it explain the song's time?
        for sh in range(10):                  # a sheet may be written for a capo
            t = [((r + sh) % 12, m) for r, m in theirs]
            ts, ms, tq = steps(t), steps(mine), set(t)
            moves = sum(any(fits(x, a) and fits(y, b) for a, b in ms) for x, y in ts) / len(ts) if ts else 0
            filled = sum(d for k, d in heard if any(fits(k, x) for x in tq)) / time
            s = (0.5 * moves + 0.5 * filled if ts else filled) - 0.08 * (sh not in (0, capo or 0))
            if best is None or s > best[0]:
                best = (s, sh, tq)
        s, sh, tq = best
        nm = lambda k: NOTE_NAMES[k[0]] + ("m" if k[1] else "5" if k[1] is None else "")
        long = {}
        for k, d in heard:
            long[k] = long.get(k, 0) + d
        res["chords"] = {"agree": round(max(0, s), 2), "capo_hint": sh,
                         "only_theirs": sorted({nm(k) for k in tq if not any(fits(k, m) for m in set(mine))}),
                         "only_mine": sorted({nm(k) for k, d in long.items() if d > 0.02 * time and not any(fits(k, x) for x in tq)})}
    if len(tab) >= 6:
        cp = capo if capo is not None else song["capo"]
        theirs = [song["tuning"]["strings"][s] + cp + f for _, s, f in tab]
        mine_n = sorted(song["versions"].get("main", {"full": []})["full"], key=lambda n: (n.get("bar", 0), n.get("slot", n["t"]), n["string"]))
        mine = [n["midi"] for n in mine_n]
        sm = difflib.SequenceMatcher(None, theirs, mine, autojunk=False)
        blocks = [b for b in sm.get_matching_blocks() if b.size >= 4]
        same = where = 0
        moves = []
        for b in blocks:
            for k in range(b.size):
                same += 1
                n, (_, s, f) = mine_n[b.b + k], tab[b.a + k]
                if (n["string"], n["fret"]) == (s, f):
                    where += 1
                elif cp == song["capo"]:
                    moves.append({"key": n["key"], "string": s, "fret": f})
        res["tab"] = {"notes": len(tab), "matched": round(same / len(tab), 2),
                      "same_position": round(where / same, 2) if same else None, "moves": moves[:400]}
    return res
