"""Recording in, playable song out.

analyse()  the slow listening, done once per song and cached stage by stage
finish()   fast: turns what was heard, plus the user's fixes, into tab. Reruns after every fix.

Run:  python -m engine.pipeline <song id>          (folder must hold song.wav and meta.json)
"""
from __future__ import annotations
import json
from collections import Counter
from functools import lru_cache
import threading
from concurrent.futures import ThreadPoolExecutor
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from bisect import bisect_right
from pathlib import Path

import numpy as np
from filelock import FileLock

from . import arrange, blend, check, form, fretting, harmony, learn, patterns, rhythm, shapes
from .config import DATA, LIBRARY, TUNINGS, Plain, why

VERSION = 4              # raise it when the tab is built differently: older songs are then rebuilt when opened
STAGES = [("separate", "Separating the instruments"), ("rhythm", "Finding the beat"),
          ("chords", "Naming the chords"), ("notes", "Writing down the guitar notes"),
          ("lyrics", "Matching the lyrics"), ("form", "Marking the sections"), ("tab", "Choosing fingerings")]


# Seconds still to go when each stage starts, for a four-minute song.
AFTER = {"separate": 330, "rhythm": 130, "chords": 125, "notes": 100, "lyrics": 45, "form": 15, "tab": 8}


def is_draft(d):
    """True while the song on screen is the quick first version."""
    return (Path(d) / "draft.json").exists() and (Path(d) / "song.json").exists()


def jload(p, default=None):
    p = Path(p)
    for k in range(20):                 # Windows can refuse for a moment while another process saves the file
        try:
            return json.loads(p.read_text("utf8"))
        except FileNotFoundError:
            return default
        except (PermissionError, ValueError) as e:  # saving swaps whole files in, so a broken one stays broken
            if k == 19 or (k > 2 and isinstance(e, ValueError)):
                raise
            time.sleep(0.05)


def jsave(p, d):
    p = Path(p)
    tmp = p.with_name(f"{p.stem}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":"), default=lambda o: o.item()), "utf8", "replace")
    for k in range(40):                 # a page reading the old file blocks this briefly on Windows
        try:
            return tmp.replace(p)
        except PermissionError:
            if k == 39:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


class Song:
    """`work` is for the slow listening. A song being listened to again fills cache-new, so the finished
    version stays playable and fixable until the new one is complete."""
    def __init__(self, sid, work=False):
        self.id = sid
        self.dir = LIBRARY / sid
        self.cache = self.dir / "cache"
        if work and (self.dir / "cache-new").is_dir():
            self.cache = self.dir / "cache-new"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.meta = jload(self.dir / "meta.json", {})
        self.times = jload(self.cache / "times.json", {})

    def status(self, stage, state="working", error=None, sides=False):
        k = [s for s, _ in STAGES].index(stage) if stage in dict(STAGES) else len(STAGES)
        # Seconds left, from measured shares of the whole. The server counts down from it and, while the
        # instruments are being separated, uses the separator's own estimate instead.
        left = AFTER.get(stage, 0) * (self.meta.get("duration") or 240) / 240 if state == "working" else None
        jsave(self.dir / "status.json", {"state": state, "stage": stage, "step": k + 1, "steps": len(STAGES),
                                         "label": dict(STAGES).get(stage, ""), "error": error, "at": time.time(),
                                         "draft_ready": is_draft(self.dir), "eta": left and round(left), "sides": sides})

    def stage(self, name, fn):
        p = self.cache / f"{name}.json"
        if p.exists():
            return jload(p)
        self.status(name)
        t = time.time()
        r = fn()
        jsave(p, r)
        self.times[name] = round(time.time() - t, 1)
        jsave(self.cache / "times.json", self.times)
        print(f"{name}: {self.times[name]}s", flush=True)
        return r


def lock(sid):
    return FileLock(str(LIBRARY / sid / ".lock"), timeout=60)


def start_over(sid, stages):
    """Prepare to listen again, dropping only these stages. Call with the lock held."""
    d = LIBRARY / sid
    new = d / "cache-new"
    if is_draft(d):                     # the cache holds rough results: keep what the full listen has finished so far
        for s in stages:
            (new / f"{s}.json").unlink(missing_ok=True)
        return
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    for f in (d / "cache").iterdir():
        if f.is_file() and f.stem not in stages:
            shutil.copy2(f, new / f.name)


def swap_in(song):
    if song.cache.name != "cache-new":
        return
    with lock(song.id):
        for f in list(song.cache.iterdir()):
            f.replace(song.dir / "cache" / f.name)
        song.cache.rmdir()
    song.cache = song.dir / "cache"


def load(path, sr=44100, mono=False):
    import soundfile as sf
    y, r = sf.read(str(path), dtype="float32", always_2d=True)
    assert r == sr, f"{path} is {r} Hz"
    return y.mean(1) if mono else y


def write_web(stems, web):
    """The playback files. The page may be playing the draft's, so each is finished aside and then swapped in."""
    web.mkdir(exist_ok=True)
    new = lambda s: web / f"new-{s}.ogg"
    enc = ["-c:a", "libopus", "-b:a", "128k"]
    jobs = [subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-i", str(stems / f"{s}.wav"), *enc, str(new(s))])
            for s in ("guitar", "vocals", "bass", "drums")]
    jobs.append(subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-i", str(stems / "piano.wav"), "-i",
                                  str(stems / "other.wav"), "-filter_complex", "amix=inputs=2:normalize=0", *enc,
                                  str(new("rest"))]))
    if any([j.wait() for j in jobs]):
        raise Plain("The playback files could not be written. Check that the disk is not full, then try again.")
    for s in ("guitar", "vocals", "bass", "drums", "rest"):
        for k in range(100):                         # Windows refuses while the old file is being sent to the page
            try:
                new(s).replace(web / f"{s}.ogg")
                break
            except PermissionError:
                if k == 99:
                    raise Plain("The playback files are in use. Pause the song, then try again.")
                time.sleep(0.1)


def do_separate(song):
    stems, prog = song.dir / "stems", song.cache / "separating.json"
    # Runs in its own process so the memory is given back afterwards.
    p = subprocess.run([sys.executable, "-W", "ignore", "-m", "engine.separate", str(song.dir / "song.wav"),
                        str(stems), str(prog)],
                       cwd=Path(__file__).parents[1], capture_output=True, text=True, encoding="utf8", errors="replace")
    if p.returncode or not (stems / "guitar.wav").exists():
        print((p.stderr or "")[-3000:], flush=True)
        raise Plain("The instruments could not be separated. Close other apps to free memory, then try again.")
    how = jload(prog, {})
    prog.unlink(missing_ok=True)
    write_web(stems, song.dir / "web")
    return how


def level(y, sr, top=20.0):
    """Lift a long, very quiet passage, such as a soft intro, so it is heard as well as the chorus.
    Everything else is left exactly as it was: levelling ordinary playing made note finding slightly worse."""
    hop = sr // 4
    n = max(1, len(y) // hop + 1)
    rms = np.sqrt(np.array([np.mean(y[max(0, (i - 4) * hop):(i + 5) * hop] ** 2) if len(y[max(0, (i - 4) * hop):(i + 5) * hop]) else 0
                            for i in range(n)]) + 1e-12)
    if n < 24:
        return y                                     # too short to have a quiet passage
    loud = np.percentile(rms, 75)
    gain = np.clip(0.7 * loud / rms, 1, 10 ** (top / 20))
    gain[rms < loud * 10 ** (-45 / 20)] = 1
    soft = np.r_[False, rms < loud * 10 ** (-14 / 20), False]
    edge = np.flatnonzero(np.diff(soft.astype(int)))
    keep = np.zeros(n, bool)
    for i, j in zip(edge[::2], edge[1::2]):
        keep[i:j] = j - i >= 20                      # five seconds or more
    gain[~keep] = 1
    gain = np.minimum.reduce([np.roll(gain, k) if k == 0 else np.r_[gain[k:], np.repeat(gain[-1], k)] if k > 0
                              else np.r_[np.repeat(gain[0], -k), gain[:k]] for k in range(-3, 4)])     # ease off before a loud entry
    g = np.interp(np.arange(len(y)), np.arange(n) * hop, gain)
    return np.where(g > 1, np.clip(y * g, -1, 1), y).astype(np.float32)


def do_notes(song, bars, stems=None, quick=False, heard=lambda: None, sides=False):
    """Transcribe the guitar three ways and keep what best explains each bar. Quick: the whole part once, for a draft.
    Guitars that sit far left and right are written down too, but only when asked for with `sides`: the main part comes first."""
    import librosa
    from . import notes as N
    from .technique import Ear, tag
    stems = stems or song.dir / "stems"
    st = load(stems / "guitar.wav")
    mono = st.mean(1)
    from .lyrics import is_silent
    if is_silent(mono, load(song.dir / "song.wav", mono=True), -45):
        return {"cents": 0, "parts": []}
    mid = len(mono) // 2
    cents = harmony.tuning_cents(mono[max(0, mid - 44100 * 40):mid + 44100 * 40], 44100)
    r = 2 ** (cents / 1200)
    side, m = (st[:, 0] - st[:, 1]) / 2, mono
    width = float(np.sqrt(np.mean(side ** 2)) / (np.sqrt(np.mean(m ** 2)) + 1e-9))
    lr = float(np.corrcoef(st[::16, 0], st[::16, 1])[0, 1])
    todo = [("main", "Whole guitar part", mono)]
    if sides:
        todo = [("left", "Left guitar", st[:, 0]), ("right", "Right guitar", st[:, 1])]
    parts = []
    for pid, label, y in todo:
        y = y / (np.percentile(np.abs(y), 99.9) + 1e-6) * 0.7
        up = level(y, 44100)                         # both the note finder and the check must hear a soft intro
        y16 = librosa.resample(up, orig_sr=44100, target_sr=16000 * r)
        versions, act = [], None
        for on in (0.4,) if quick else (0.4, 0.28, 0.55):
            if act is None:
                saved = stems / f"heard2-{pid}.npz"   # the slowest step, so keep its raw result
                if saved.exists():
                    with np.load(saved) as z:
                        act = {k: z[k].astype(np.float32) for k in z.files}
                    ns = N.decode(act, onset=on)
                else:
                    ns, act = N.transcribe(y16, onset=on)
                    half = saved.with_name(f"half-{pid}.npz")
                    np.savez_compressed(half, **{k: np.where(v < 0.02, 0, v).astype(np.float16) for k, v in act.items()})
                    half.replace(saved)              # complete or absent, never cut short
            else:
                ns = N.decode(act, onset=on)
            versions.append([{**n, "t": round(n["t"] / r, 4), "d": round(n["d"] / r, 4)} for n in ns
                             if 36 <= n["midi"] <= 88])
        heard()                                      # done with the graphics chip
        C = check.spectrum(librosa.resample(up, orig_sr=44100 * 1.0, target_sr=22050 * r), 22050)
        # The spectrum above is pitch-corrected, so its clock runs r times slower.
        scale = lambda ns: [{**n, "t": n["t"] * r, "d": n["d"] * r} for n in ns]
        bb = [{"start": b["start"] * r, "end": b["end"] * r} for b in bars]
        notes, pick = check.best_per_bar([scale(v) for v in versions], C, bb)
        score = check.bar_scores(notes, C, bb)
        notes = [{**n, "t": round(n["t"] / r, 4), "d": round(n["d"] / r, 4)} for n in notes]
        notes = tag(notes, Ear(y, 44100, cents))
        parts.append({"id": pid, "label": label, "notes": notes, "bar_score": score,
                      "rechecked": int(sum(p > 0 for p in pick))})
    return {"cents": round(cents, 1), "width": round(width, 2), "lr": round(lr, 2), "parts": parts, "more": lr < 0.55 and not quick and not sides}


def do_chords(song, stems):
    import soundfile as sf
    band = sum(load(stems / f"{s}.wav") for s in ("guitar", "bass", "piano", "other"))
    tmp = song.cache / f"band-{stems.name}.wav"
    sf.write(str(tmp), band / max(1.0, float(np.abs(band).max())), 44100)
    try:
        return harmony.recognise(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def small(stems, names):
    import librosa
    return {s: librosa.resample(load(stems / f"{s}.wav", mono=True), orig_sr=44100, target_sr=22050) for s in names}


def do_form(song, stems, bars, lines):
    heard = jload(song.cache / "notes.json")["parts"]
    named = harmony.fuse(jload(song.cache / "chords.json"), jload(song.cache / "harm.json"), bars,
                         heard[0]["notes"] if heard else [])
    return form.sections(small(stems, ("vocals", "drums", "bass", "guitar", "piano", "other")), 22050, bars, lines, named)


def do_words(song, stems, listen):
    from . import lyrics
    vox = load(stems / "vocals.wav", mono=True)
    return lyrics.build(song.meta.get("title", ""), song.meta.get("artist", ""), song.meta.get("duration") or len(vox) / 44100,
                        vox, 44100, listen, load(song.dir / "song.wav", mono=True))


def warm():
    """Load the listening tools while the quick split runs: that alone takes twenty seconds."""
    import librosa
    from . import notes, technique                  # noqa: F401
    librosa.estimate_tuning, librosa.cqt, librosa.resample
    notes._quick("guitar-fl")


def draft_split(song):
    """In its own process: the memory comes back, and a graphics driver crash costs only the draft."""
    stems = song.dir / "stems-draft"
    stems.mkdir(exist_ok=True)
    p = subprocess.run([sys.executable, "-W", "ignore", "-m", "engine.draft", str(song.dir / "song.wav"), str(stems)],
                       cwd=Path(__file__).parents[1], capture_output=True, text=True, encoding="utf8", errors="replace")
    if p.returncode or not (stems / "guitar.wav").exists():
        shutil.rmtree(stems, ignore_errors=True)
        raise RuntimeError(f"quick split stopped with code {p.returncode}: {(p.stderr or '')[-300:]}")
    return stems


def do_draft(song, stems, beat, heard):
    """A rough version from the quick separator. It lives in cache/ while the full pass fills cache-new/.
    No sung melody and one guitar only. separate.json is never written, so it cannot pass for the real thing."""
    t = time.time()
    old = Song(song.id)
    old.cache = song.dir / "cache"
    web = threading.Thread(target=write_web, args=(stems, song.dir / "web"))
    web.start()
    bars = beat.result()["bars"]
    with ThreadPoolExecutor(2) as ex:
        ch, ly = ex.submit(do_chords, old, stems), ex.submit(do_words, song, stems, False)
        jsave(old.cache / "notes.json", do_notes(song, bars, stems, quick=True, heard=heard))
        print(f"draft notes: {time.time() - t:.0f}s", flush=True)
        jsave(old.cache / "harm.json", harmony.beat_features(small(stems, ("guitar", "piano", "other", "bass")), 22050, bars))
        jsave(old.cache / "chords.json", ch.result())
        lines, src = ly.result()
    jsave(old.cache / "rhythm.json", beat.result())
    jsave(old.cache / "lyrics.json", {"lines": lines, "source": src, "melody": []})
    jsave(old.cache / "form.json", do_form(old, stems, bars, lines))
    web.join()
    jsave(song.dir / "draft.json", {"at": time.time()})
    finish(song.id)
    shutil.rmtree(stems, ignore_errors=True)
    print(f"draft: ready {time.time() - t:.0f}s after its split", flush=True)


def analyse(sid, listen=True):
    """Things that do not need the graphics chip run beside the separator instead of after it."""
    d, t0 = LIBRARY / sid, time.time()
    want = not (d / "cache" / "separate.json").exists() and (is_draft(d) or not (d / "song.json").exists())
    if want:                                        # first time: the full pass fills cache-new, the draft fills cache
        new = d / "cache-new"
        if is_draft(d) and new.is_dir() and not (new / "separate.json").exists():
            shutil.rmtree(new, ignore_errors=True)  # may hold the draft's rough results, copied by "listen again"
        (d / "cache").mkdir(parents=True, exist_ok=True)
        new.mkdir(exist_ok=True)
    song = Song(sid, work=True)
    S = d / "stems"
    side = ThreadPoolExecutor(4)

    def r_():
        p = song.cache / "rhythm.json"
        return jload(p) if p.exists() else rhythm.track(load(d / "song.wav", mono=True), 44100)
    song.status("separate")
    beat = side.submit(r_)
    if want and not is_draft(d) and not (song.cache / "separate.json").exists():
        side.submit(warm)
        try:
            heard = threading.Event()
            split = draft_split(song)                                    # alone on the graphics chip, so it is quick
            print(f"draft split: {time.time() - t0:.0f}s", flush=True)

            def go():
                try:
                    do_draft(song, split, beat, heard.set)
                    song.status("separate")                               # tells the page the draft can be opened
                except Exception:
                    traceback.print_exc()                                 # the draft is a bonus, never a reason to fail
                finally:
                    heard.set()
            rough = side.submit(go)
            # The big separator queues seconds of work at a time, and note finding would wait behind every piece.
            heard.wait()
        except Exception as e:
            print(f"no draft ({e})", flush=True)
            rough = None
    else:
        rough = None
    song.stage("separate", lambda: do_separate(song))
    if rough:
        rough.result()
    rh = song.stage("rhythm", beat.result)
    bars = rh["bars"]
    todo = lambda name: not (song.cache / f"{name}.json").exists()
    ch = side.submit(do_chords, song, S) if todo("chords") else None
    words = side.submit(do_words, song, S, listen) if todo("lyrics") else None
    song.stage("notes", lambda: do_notes(song, bars))
    song.stage("chords", lambda: ch.result())
    if todo("harm"):
        jsave(song.cache / "harm.json", harmony.beat_features(small(S, ("guitar", "piano", "other", "bass")), 22050, bars))

    def l_():
        lines, src = words.result()
        ons = [n["t"] for n in arrange_onsets(song)]
        mel = arrange.melody(load(S / "vocals.wav", mono=True), 44100, bars, rhythm.subdivision(bars, ons)) if src["from"] != "none" else []
        return {"lines": lines, "source": src, "melody": mel}
    ly = song.stage("lyrics", l_)
    song.stage("form", lambda: do_form(song, S, bars, ly["lines"]))
    side.shutdown()
    song.status("tab")
    swap_in(song)
    (d / "draft.json").unlink(missing_ok=True)
    with lock(sid):                                 # read inside the lock, or a fix being saved right now is lost
        fx = jload(d / "fixes.json", {})
        if fx.get("setup", {}).get("auto"):         # only the user's own choice outlasts a fresh listen
            was, now = fx.pop("setup"), build(sid, fx)
            if (now["tuning"]["name"], now["capo"]) != (was["tuning"], was["capo"]):
                learn.unplace(fx)
            jsave(d / "fixes.json", fx)
    out = finish(sid)
    song.status("done", "ready", sides=bool(jload(song.cache / "notes.json").get("more")))
    print(f"all done: {time.time() - t0:.0f}s", flush=True)
    return add_sides(sid) or out


def add_sides(sid):
    """The left and right guitars, once the song is already open to play. They join it when they are ready."""
    song = Song(sid)
    raw, rh = jload(song.cache / "notes.json"), jload(song.cache / "rhythm.json")
    if not raw.get("more"):
        song.status("done", "ready")
        return None
    t = time.time()                                 # the status says they are on their way, and a restart carries on from here
    wanted = lambda: jload(song.dir / "status.json", {}).get("sides")
    try:
        got = do_notes(song, rh["bars"], sides=True)
        if not wanted():                            # someone asked for a fresh listen meanwhile, which writes them again
            return None
        with lock(sid):
            jsave(song.cache / "notes.json", {**raw, "parts": raw["parts"][:1] + got["parts"], "more": False})
        out = finish(sid)
    except Exception:
        traceback.print_exc()                       # the song is complete without them, so this must not fail it
        return None
    finally:
        if wanted():
            song.status("done", "ready")
    print(f"left and right: {time.time() - t:.0f}s", flush=True)
    return out


def arrange_onsets(song):
    p = jload(song.cache / "notes.json", {"parts": []})["parts"]
    return p[0]["notes"] if p else []


def note_key(part, n):
    return f"{part}:{n['t']:.2f}:{n['midi']}"


def match_fixes(notes, part, fixes, near=0.06):
    """Pair saved note fixes with the notes heard now. Times shift a little when a song is listened to again."""
    pairs = []
    for key in fixes.get("notes", {}):
        p, t, m = key.split(":")
        if p == part:
            pairs += [(abs(n["t"] - float(t)), key, i) for i, n in enumerate(notes)
                      if n["midi"] == int(m) and abs(n["t"] - float(t)) <= near]
    out, used = {}, set()
    for _, key, i in sorted(pairs):
        if i not in out and key not in used:
            out[i] = key
            used.add(key)
    return out


def apply_fixes(notes, part, fixes):
    out, mine = [], match_fixes(notes, part, fixes)
    for i, n in enumerate(notes):
        key = mine.get(i)
        n = {**n, "key": key or note_key(part, n)}
        if key:
            fx = fixes["notes"][key]
            if fx.get("delete"):
                continue
            if "midi" in fx:
                n["midi"], n["fixed"] = fx["midi"], True
            if "string" in fx:
                n["lock"] = (fx["string"], fx["fret"])
            if "tech" in fx:
                set_tech(n, fx["tech"])
            n["conf"] = 1.0
        out.append(n)
    for a in fixes.get("added", []):
        if a["part"] == part:
            same = next((n for n in out if n["midi"] == a["midi"] and abs(n["t"] - a["t"]) < 0.06 and not n.get("added")), None)
            if same:                                 # heard after all, so keep one note, with the user's placing
                same.update(heard=same["key"], key=note_key(part, a), conf=1.0, fixed=True, added=True)
                if "string" in a:
                    same["lock"] = (a["string"], a["fret"])
                if "tech" in a:
                    set_tech(same, a["tech"])
                continue
            n = {"t": a["t"], "d": a.get("d", 0.3), "midi": a["midi"], "vel": 90, "conf": 1.0, "fixed": True,
                 "key": note_key(part, a), "added": True}
            if "string" in a:
                n["lock"] = (a["string"], a["fret"])
            if "tech" in a:
                set_tech(n, a["tech"])
            out.append(n)
    return sorted(out, key=lambda n: (n["t"], n["midi"]))


def set_tech(n, tech):
    n.pop("tech", None)
    n.pop("bend", None)
    n["fixed"] = True
    if tech:
        n["tech"] = tech
        if tech == "bend":
            n["bend"] = 2


def fix_chords(chords, fixes):
    """Lay the user's chords over the heard ones, by time."""
    for at, fx in fixes.get("chords", {}).items():
        a, z = float(at), fx["end"]
        out = []
        for c in chords:
            if c["end"] <= a + 0.02 or c["start"] >= z - 0.02:
                out.append(c)
                continue
            if c["start"] < a - 0.1:
                out.append({**c, "end": a})
            if c["end"] > z + 0.1:
                out.append({**c, "start": z})
        out.append({"start": a, "end": z, "label": fx["label"], "fixed": True})
        chords = sorted(out, key=lambda c: c["start"])
    return chords


@lru_cache(maxsize=20000)
def holdable(midis, tun, capo):
    if len(set(midis)) != len(midis) or len(midis) > 6:
        return False
    g = [{"t": 0.0, "d": 0.3, "midi": m, "conf": 0.9} for m in midis]
    return any(len(pick) == len(g) and hi - lo <= 4 for _, pick, lo, hi in fretting.assignments(g, tun, capo, None, fretting.load_weights()))


def settle(notes, shape_at, tun, capo):
    """When a strum clearly is the chord shape, leave out stray notes that would break the hand position.
    They usually come from a second guitar playing the same chord somewhere else."""
    out = []
    for g in fretting.group(notes):
        sh = shape_at(g[0]["t"]) if len(g) >= 3 else None
        if sh:
            fit = {tun[s] + capo + f for s, f in enumerate(sh) if f is not None}
            hits = sum(n["midi"] in fit for n in g)
            if hits >= 2 and hits >= 0.5 * len(g):
                free = {s for s, f in enumerate(sh) if f is None or tun[s] + capo + f not in {n["midi"] for n in g}}
                hand = [f for f in sh if f] or [1]
                keep = []
                for n in sorted(g, key=lambda n: -n["conf"]):
                    if n["midi"] in fit or n.get("fixed"):
                        keep.append(n)
                        continue
                    # An added or changed note is fine when a spare string has it under the hand.
                    s = next((s for s in sorted(free, reverse=True) if (f := n["midi"] - tun[s] - capo) == 0
                              or min(hand) <= f <= max(max(hand), min(hand) + 2)), None)
                    if s is not None:
                        free.discard(s)
                        keep.append(n)
                # Something heard clearly stays whenever one hand can still hold the whole strum.
                for n in sorted((n for n in g if n["conf"] > 0.7 and not any(n is k for k in keep)), key=lambda n: -n["conf"]):
                    if holdable(tuple(sorted(k["midi"] for k in [*keep, n])), tuple(tun), capo):
                        keep.append(n)
                g = keep
        out += g
    return sorted(out, key=lambda n: (n["t"], n["midi"]))


def tidy(notes, chords, bar_score, bars):
    """Drop faint notes that also clash with the chord: usually bleed from another instrument.
    Slides, bends and hammer-ons can only be heard reliably on single notes, so chords lose those marks."""
    out = []
    crowd = {id(n) for g in fretting.group(notes) if len(g) >= 2 for n in g}
    notes = [{k: v for k, v in n.items() if k not in ("tech", "bend")}
             if id(n) in crowd and not n.get("fixed") and n.get("tech") != "mute" else n for n in notes]
    for n in notes:
        if n.get("fixed") or n["conf"] >= 0.42:
            out.append(n)
            continue
        c = arrange.chord_at(chords, n["t"] + 0.03)
        p = shapes.parse(c["label"]) if c else None
        if p and n["midi"] % 12 in shapes.tones(p[0], p[1]) and n["d"] > 0.05:
            out.append(n)
    return out


def finish(sid):
    with lock(sid):
        out = build(sid, jload(LIBRARY / sid / "fixes.json", {}))
        save(sid, out)
    return out


def save(sid, out):
    d = LIBRARY / sid
    jsave(d / "song.json", out)
    heard = [c for c in out["bar_conf"] if c is not None]
    jsave(d / "summary.json", {"confidence": out["confidence"], "unsure": sum(c < 0.5 for c in heard), "check": sum(n["conf"] < 0.5 and not n.get("fixed") for n in out["versions"].get("main", {"full": []})["full"]), "bars": len(heard), "key": out["key"]["name"], "bpm": out["bpm"],
                               "tuning": out["tuning"]["name"], "capo": out["capo"]})


def build(sid, fixes):
    song = Song(sid)
    rh, raw = jload(song.cache / "rhythm.json"), jload(song.cache / "notes.json")
    ly, secs = jload(song.cache / "lyrics.json"), jload(song.cache / "form.json")
    bars = rh["bars"]
    if len(secs) == 1 and 6 <= len(bars) <= 32:        # a short clip has no verses, so practise it four bars at a time
        firsts = [k for k in range(0, len(bars), 4) if k == 0 or len(bars) - k >= 2]
        secs = [{"name": "Bars", "label": f"Bars {a + 1} to {z}", "first": a, "last": z - 1, "start": bars[a]["start"], "end": bars[z - 1]["end"]}
                for a, z in zip(firsts, [*firsts[1:], len(bars)])]
    chords, feats = jload(song.cache / "chords.json"), jload(song.cache / "harm.json")
    main = raw["parts"][0]["notes"] if raw["parts"] else []
    chords = harmony.fuse(chords, feats, bars, main) if feats else harmony.snap(chords, bars)
    chords = fix_chords(chords, fixes)
    key = harmony.find_key(chords)
    sub = fixes.get("sub") or rhythm.subdivision(bars, [n["t"] for n in main if n["conf"] > 0.45])
    ranked = harmony.setups(chords, main)
    if fixes.get("setup"):
        tn, capo = fixes["setup"]["tuning"], int(fixes["setup"]["capo"])
    else:
        tn, capo = ranked[0]["tuning"], ranked[0]["capo"]
    tun = TUNINGS[tn]
    # Players name shapes as if the capo, or the lowered nut, were the nut.
    drop = capo + tun[1] - 45
    home = harmony.key_name((key["tonic"] - drop) % 12, key["mode"])["home"]
    learned = jload(DATA / "learned.json", {"shapes": {}})

    # Chord shapes: the one the recording supports, unless the user has chosen another.
    heard = {}
    for c in chords:
        heard.setdefault(c["label"], []).extend(n for n in main if c["start"] - 0.05 <= n["t"] < c["end"] - 0.05)
    picked, plain, chart = {}, {}, []
    for c in chords:
        p = shapes.parse(c["label"])
        if not p:
            chart.append({**c, "name": None, "shape": None})
            continue
        cand = shapes.voicings(*p, tuple(tun), capo, 12)
        rel = shapes.name((p[0] - drop) % 12, p[1], (p[2] - drop) % 12, home)
        lk = f"{tn}|{capo}|{c['label']}"
        want = fixes.get("shapes", {}).get(c["label"]) or learned["shapes"].get(lk)
        if c["label"] not in picked:                 # one shape per chord for the whole song, as a player would
            picked[c["label"]] = tuple(want) if want else fretting.choose_shape(cand, heard[c["label"]], tun, capo)
            plain[c["label"]] = tuple(want) if want else arrange.simplest(cand)
        sh = picked[c["label"]]
        chart.append({**c, "name": shapes.name(*p, key["home"]), "played": rel,
                      "shape": shapes.shape_info(sh, capo) if sh else None,
                      **({"easy": shapes.shape_info(plain[c["label"]], capo)} if plain[c["label"]] and plain[c["label"]] != sh else {}),
                      "alts": [list(v) for v in cand[:5]]})
    held = [(c["start"] - 0.04, c["end"] - 0.04, tuple(c["shape"]["frets"])) for c in chart if c["shape"]]
    starts = [h[0] for h in held]

    def at(t):
        """The shape held at this moment."""
        h = held[k] if (k := bisect_right(starts, t) - 1) >= 0 else None
        return h[2] if h and t < h[1] else None

    simple = {c["start"]: plain.get(c["label"]) for c in chart if c["shape"]}

    def easy_at(t):
        """The simplest shape for the chord at this moment."""
        c = arrange.chord_at(chart, t)
        return simple.get(c["start"]) if c else None

    from . import watch                                                            # watch needs this file too
    seen = jload(song.dir / "watch.json", {})
    video = seen if fixes.get("video", True) else {}
    looks = video.get("hand", []) if video.get("used_left", video.get("used")) else []
    saw = lambda t: watch.left_hint(video, t)

    def fret(notes, kind, shape=at, extra=None):
        if looks and kind == "m":
            notes = [{**n, "seen": s} if (s := saw(n["t"])) else n for n in notes]
        out = fretting.steady(notes, tun, capo, shape, 0.7, extra)
        for i, n in enumerate(out):
            b, s, off = rhythm.place(bars, n["t"], sub)
            n.update(id=f"{kind}{i}", bar=b, slot=s)
            for k in ("lock", "hint", "seen", "one"):
                n.pop(k, None)
        return out


    def easy(ns, kind):
        out = arrange.calm(arrange.gather(arrange.ease(ns, bars, sub, easy_at, tun, capo), tun, capo), lambda x: fret(x, kind, easy_at, fretting.EASY))
        return [{k: v for k, v in n.items() if k != "weak"} for n in out]
    versions, info, unplaced = {}, [], []
    score0 = raw["parts"][0]["bar_score"] if raw["parts"] else [None] * len(bars)
    for p in raw["parts"]:
        ns = tidy(apply_fixes(p["notes"], p["id"], fixes), chords, p["bar_score"], bars)
        ns = settle(ns, at, tun, capo)
        if p["id"] == "main":                             # layered guitars become one part a single player can follow
            first = fretting.steady([{**n, "seen": s} if looks and (s := saw(n["t"])) else n for n in ns], tun, capo, at, 0.7)
            full = blend.one_part(first, at, lambda x: fret(x, "m"), [t + capo for t in tun])
            if len(full) < 0.97 * len(ns):
                versions["all"] = {"full": fret(ns, "a"), "easy": easy(ns, "ae")}
            ns = full
        else:
            full = fret(ns, p["id"][0])
        versions[p["id"]] = {"full": full, "easy": easy(ns, p["id"][0] + "e")}
        there = {n["key"] for n in full if n.get("key")}
        unplaced += [n["key"] for n in ns if n.get("fixed") and n["key"] not in there]
        info.append({"id": p["id"], "label": p["label"]})
        if p["id"] == "main" and "all" in versions:
            info.append({"id": "all", "label": "Every guitar"})
    mel = arrange.in_key(ly.get("melody") or [], key, raw.get("cents", 0))
    versions["finger"] = {
        "full": arrange.calm(arrange.fingerstyle(mel, chords, bars, sub, tun, capo, main, shape_at=at), lambda ns: fret(ns, "f", at, fretting.SOLO)),
        "easy": arrange.calm(arrange.fingerstyle(mel, chords, bars, sub, tun, capo, main, easy=True, shape_at=at), lambda ns: fret(ns, "fe", easy_at, fretting.EASY | {"travel": 5.0}))}
    def picking(notes, seen_too):
        strk = blend.right_hand(patterns.strokes(notes, bars, sub), sub)
        for s in strk if seen_too else []:
            if way := watch.stroke_dir(video, s["t"]):
                s["dir"], s["sure"] = way, True
        return {"strokes": strk, "styles": blend.styles(strk, bars)}
    hands = {k: {lv: picking(ns, k != "finger") for lv, ns in v.items()} for k, v in versions.items()}
    strk = hands["main"]["full"]["strokes"] if "main" in hands else []
    for s in secs:
        d = patterns.describe(strk, bars, s["first"], s["last"], sub)
        d["count"] = patterns.count_text(d)
        s["pattern"] = d
    for at, label in fixes.get("sections", {}).items():
        s = min(secs, key=lambda s: abs(s["start"] - float(at)))
        if abs(s["start"] - float(at)) < 3:
            s["label"] = label
    ok = {}
    for at, was in fixes.get("ok_bars", {}).items():
        ok[min(range(len(bars)), key=lambda k: abs(bars[k]["start"] - float(at)))] = was
    def still_ok(k, ns):
        """A bar marked right stays right only while it holds roughly the same notes."""
        if k not in ok or not isinstance(ok[k], list):
            return k in ok
        a, b = Counter(ok[k]), Counter(n["midi"] for n in ns)
        return sum((a & b).values()) >= 0.7 * max(1, sum(a.values()), sum(b.values()))
    low = Counter(rhythm.place(bars, n["t"], sub)[0] for n in main if n["conf"] > 0.45 and n["midi"] < tun[0] + capo)
    lost = len(fixes.get("notes", {})) - sum(len(match_fixes(p["notes"], p["id"], fixes)) for p in raw["parts"])
    conf = []
    for k, b in enumerate(bars):
        ns = [n for n in versions.get("main", {"full": []})["full"] if n["bar"] == k]
        if still_ok(k, ns):
            conf.append(1.0)
        elif score0[k] is None or not ns:
            conf.append(None)
        else:
            c = 0.65 * score0[k] + 0.35 * float(np.mean([n["conf"] for n in ns]))
            c *= len(ns) / (len(ns) + low[k])                 # notes this setup cannot reach are missing from the tab
            conf.append(round(min(c, 0.45) if b.get("loose") else c, 3))
    y = [c for c in conf if c is not None]
    song_json = {
        "version": VERSION, "id": sid, "title": song.meta.get("title"), "artist": song.meta.get("artist"),
        "duration": song.meta.get("duration"), "youtube": song.meta.get("youtube"), "bpm": rh["bpm"], "meter": rh["meter"],
        "sub": sub, "key": key, "tuning": {"name": tn, "strings": tun, "cents": raw.get("cents", 0)}, "capo": capo,
        "setup_open": not fixes.get("setup") and len(ranked) > 1 and ranked[0]["score"] - ranked[1]["score"] < 0.2,
        "setups": [r for r in ranked if r["score"] > ranked[0]["score"] - 0.6][:5], "tunings": TUNINGS,
        "video": {k: v for k, v in seen.items() if k not in ("hand", "left", "strokes", "style")} if seen else None,
        "video_on": bool(looks or video.get("used_right")),
        "bars": bars, "sections": secs, "chords": chart, "lyrics": ly["lines"], "lyrics_source": ly["source"],
        "parts": info, "versions": versions, "hands": hands, "bar_conf": conf,
        "confidence": round(float(np.mean(y)), 3) if y else 0, "fixes": sum(len(v) for k, v in fixes.items() if k != "setup" and hasattr(v, "__len__")), "lost_fixes": lost, "unplaced": unplaced, "too_low": sum(low.values()),
    }
    return song_json


def old(d):
    """Was this song's tab written by an older Woodshed? Only the start of the file is read."""
    try:
        with (d / "song.json").open("rb") as f:
            m = re.match(rb'\s*{\s*"version":\s*(\d+)', f.read(60))
        return (not m or int(m[1]) < VERSION) and (d / "cache" / "notes.json").exists()
    except OSError:
        return False


def freshen():
    """Bring every song up to date while nobody is waiting for it, so none is slow to open after an update."""
    for d in sorted(LIBRARY.iterdir()):
        if old(d) and jload(d / "status.json", {}).get("state") not in ("working", "queued", "fetching"):
            try:
                finish(d.name)
            except Exception:
                traceback.print_exc()               # the old tab still opens


if __name__ == "__main__":
    sid = sys.argv[1]
    if sid == "--freshen":
        freshen()
        sys.exit()
    try:
        s = jload(LIBRARY / sid / "status.json", {})
        add_sides(sid) if s.get("sides") else analyse(sid)
    except Exception as e:
        traceback.print_exc()
        Song(sid).status("failed", "failed", why(e))
        sys.exit(1)
