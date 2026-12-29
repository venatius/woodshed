"""Corrections, and what the app learns from them. It never edits its own code: it writes suggestions."""
from __future__ import annotations
import json
import threading
import time

from . import shapes
from .config import DATA, LIBRARY, MAX_FRET, TUNINGS, Plain

LEARNED = DATA / "learned.json"
TECH = ("bend", "slide", "hammer", "pull", "vibrato", "mute")


def _load(p, d):
    return json.loads(p.read_text("utf8")) if p.exists() else d


def _save(p, d):
    """All or nothing, so a crash while saving cannot leave a file that blocks every later fix."""
    tmp = p.with_name(f"{p.stem}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(d), "utf8")
    for k in range(40):
        try:
            return tmp.replace(p)
        except PermissionError:                     # Windows refuses while another request reads the file
            if k == 39:
                raise
            time.sleep(0.05)


def remember(kind, detail):
    rows = _load(DATA / "corrections.json", [])
    rows.append({"at": time.time(), "kind": kind, **detail})
    _save(DATA / "corrections.json", rows)
    return rows[-1]["at"]


def unplace(fx):
    """Positions were chosen for another tuning or capo. The pitches are still right."""
    for r in [*fx.get("notes", {}).values(), *fx.get("added", [])]:
        for k in ("string", "fret"):
            r.pop(k, None)
    fx.pop("shapes", None)


def forget(undo):
    """Take back what one undone fix taught the app."""
    if undo.get("at"):
        rows = [r for r in _load(DATA / "corrections.json", []) if r["at"] != undo["at"]]
        _save(DATA / "corrections.json", rows)
    if undo.get("shape"):
        k, old = undo["shape"]
        d = _load(LEARNED, {"shapes": {}})
        d["shapes"].pop(k, None)
        if old:
            d["shapes"][k] = old
        _save(LEARNED, d)


def within(v, lo, hi, say):
    """A number in range. "nan" fails too: one saved in a song would stop it from ever opening again."""
    v = float(v)
    if not lo <= v <= hi:
        raise Plain(say)
    return v


def bar_at(k, song):
    return int(within(k, 0, len(song["bars"]) - 1, "that bar is not in this song"))


def place(b, song):
    s, f = int(b["string"]), int(b["fret"])
    if not (0 <= s <= 5 and 0 <= f <= 22 - song["capo"]):
        raise Plain(f"with this capo the frets go from 0 to {22 - song['capo']}")
    return {"string": s, "fret": f, "midi": song["tuning"]["strings"][s] + song["capo"] + f}


def apply(fx, b, song):
    """Change `fx` in place. Returns what forget() needs to take the lesson back."""
    kind, back = b["kind"], {}
    if kind == "note":
        n = next(x for v in song["versions"].values() for l in v.values() for x in l if x.get("key") == b["key"])
        if n.get("added"):
            row = next(a for a in fx["added"] if f"{a['part']}:{a['t']:.2f}:{a['midi']}" == b["key"])
        else:
            row = fx.setdefault("notes", {}).setdefault(b["key"], {})
        if b.get("delete"):
            if n.get("added"):
                fx["added"].remove(row)
                if n.get("heard"):                   # the app hears this note too, so that one has to go as well
                    fx.setdefault("notes", {})[n["heard"]] = {"delete": True}
            row["delete"] = True
        elif "tech" in b:
            if b["tech"] and b["tech"] not in TECH:
                raise Plain("I do not know that way of playing a note")
            row["tech"] = b["tech"] or None
        else:
            row.update(place(b, song))
        back["at"] = remember("note", {"song": song["id"], "was": [n["string"], n["fret"], n["midi"]], "conf": n["conf"],
                          "now": {k: row[k] for k in row}})
    elif kind == "add":
        if b["part"] not in [p["id"] for p in song["parts"] if p["id"] != "all"]:
            raise Plain("that guitar is not in this song")
        t = within(b["t"], 0, song["bars"][-1]["end"], "that moment is not in this song")
        fx.setdefault("added", []).append({"part": b["part"], "t": round(t, 4),
                                           "d": within(b.get("d", 0.3), 0.01, 60, "a note cannot be that long"),
                                           **place(b, song)})
        back["at"] = remember("missed", {"song": song["id"]})
    elif kind == "moves":
        have = {n["key"] for v in song["versions"].values() for n in v["full"] if n.get("key")}
        k = 0
        for m in b["moves"][:2000]:
            row = next((a for a in fx.get("added", []) if f"{a['part']}:{a['t']:.2f}:{a['midi']}" == m["key"]), None)
            if row and 0 <= int(m["string"]) <= 5 and 0 <= int(m["fret"]) <= 22 - song["capo"]:
                row.update(place(m, song))
                k += 1
            elif m["key"] in have and 0 <= int(m["string"]) <= 5 and 0 <= int(m["fret"]) <= 22 - song["capo"]:
                fx.setdefault("notes", {}).setdefault(m["key"], {}).update(place(m, song))
                k += 1
        back["at"] = remember("moves", {"song": song["id"], "count": k})
    elif kind == "chord":
        p = shapes.parse(b["label"], strict=True)
        if not p:
            raise Plain("I do not know that chord. Names like Am7, F#m or Gsus4 work")
        old = next(c for c in song["chords"] if abs(c["start"] - float(b["start"])) < 0.02)
        same = [c for c in song["chords"] if c["label"] == old["label"]] if b.get("everywhere") else [old]
        for c in same:
            fx.setdefault("chords", {}).pop(f"{c['start']:.2f}", None)
            fx["chords"][f"{c['start']:.2f}"] = {"label": b["label"], "end": c["end"]}
        back["at"] = remember("chord", {"song": song["id"], "was": old["label"], "now": b["label"], "count": len(same)})
    elif kind == "shape":
        fr = [None if f is None else int(f) for f in b["frets"]]
        if len(fr) != 6 or not any(f is not None for f in fr):
            raise Plain("a shape needs six strings")
        if not all(f is None or 0 <= f <= MAX_FRET - song["capo"] for f in fr):
            raise Plain(f"with this capo the frets go from 0 to {MAX_FRET - song['capo']}")
        if not shapes.parse(b["label"]):
            raise Plain("I do not know that chord")
        fx.setdefault("shapes", {})[b["label"]] = fr
        d = _load(LEARNED, {"shapes": {}})
        k = f"{song['tuning']['name']}|{song['capo']}|{b['label']}"
        back["shape"] = [k, d["shapes"].get(k)]
        d["shapes"][k] = fr
        _save(LEARNED, d)
        back["at"] = remember("shape", {"song": song["id"], "chord": b["label"]})
    elif kind == "setup":
        if b["tuning"] not in TUNINGS or not 0 <= int(b["capo"]) <= 11:
            raise Plain("I do not know that tuning")
        if (b["tuning"], int(b["capo"])) != (song["tuning"]["name"], song["capo"]):
            unplace(fx)
        fx["setup"] = {"tuning": b["tuning"], "capo": int(b["capo"])}
        back["at"] = remember("setup", {"song": song["id"], "was": [song["tuning"]["name"], song["capo"]], "now": [b["tuning"], b["capo"]]})
    elif kind == "section":
        fx.setdefault("sections", {})[f"{song['bars'][bar_at(b['first'], song)]['start']:.2f}"] = str(b["label"])[:40]
    elif kind == "bar_ok":
        k = bar_at(b["bar"], song)
        fx.setdefault("ok_bars", {})[f"{song['bars'][k]['start']:.2f}"] = sorted(
            n["midi"] for n in song["versions"].get("main", {"full": []})["full"] if n["bar"] == k)
    elif kind == "video":
        fx["video"] = bool(b["on"])
    elif kind == "sub":
        fx["sub"] = 3 if int(b["sub"]) == 3 else 4
    else:
        raise Plain("I do not know that kind of fix")
    return back


def report():
    """Numbers and suggestions for the Progress page."""
    rows = _load(DATA / "corrections.json", [])
    by = {}
    for r in rows:
        by[r["kind"]] = by.get(r["kind"], 0) + 1
    bench = _load(DATA / "bench.json", [])
    songs = []
    for d in LIBRARY.iterdir():
        s, m = _load(d / "summary.json", None), _load(d / "meta.json", {})
        if s:
            songs.append({"id": d.name, "title": m.get("title"), "confidence": s["confidence"]})
    tips = []
    notes = [r for r in rows if r["kind"] == "note" and "string" in r["now"]]
    moved = [r for r in notes if r["now"].get("midi") == r["was"][2]]
    if len(moved) >= 15:
        lower = sum(r["now"]["fret"] < r["was"][1] for r in moved) / len(moved)
        if lower > 0.7 or lower < 0.3:
            tips.append({"title": f"Prefer {'lower' if lower > .5 else 'higher'} positions on the neck",
                         "why": f"{len(moved)} of your fixes moved the same note, {max(lower, 1 - lower) * 100:.0f}% of them {'down' if lower > .5 else 'up'} the neck.",
                         "change": "Adjust the 'height' and 'home' weights in engine/fretting.py and rerun tests/bench_fretting.py."})
    dele = [r for r in rows if r["kind"] == "note" and r["now"].get("delete")]
    if len(dele) >= 20:
        q = sorted(r["conf"] for r in dele)[int(0.8 * len(dele))]
        tips.append({"title": "Be stricter about faint notes", "why": f"You deleted {len(dele)} notes, mostly ones it was unsure of.",
                     "change": f"Raise the cut-off in tidy() in engine/pipeline.py towards {q:.2f} and rerun tests/bench_notes.py."})
    if by.get("missed", 0) >= 20:
        tips.append({"title": "Listen harder for quiet notes", "why": f"You added {by['missed']} notes it missed.",
                     "change": "Lower the onset levels in do_notes() in engine/pipeline.py and rerun tests/bench_notes.py."})
    ch = {}
    for r in rows:
        if r["kind"] == "chord":
            p, q = shapes.parse(r["was"]), shapes.parse(r["now"])
            if not p or not q or p[1] == q[1]:
                continue
            k = (p[1], q[1])                          # kinds of chord, however the name was typed
            ch[k] = ch.get(k, 0) + 1
    for (a, z), c in ch.items():
        if c >= 5:
            tips.append({"title": f"'{a}' chords are often really '{z}'", "why": f"You made that change {c} times.",
                         "change": "Add this pair to a chord re-check in engine/harmony.py."})
    return {"corrections": by, "bench": bench, "songs": songs, "suggestions": tips}
