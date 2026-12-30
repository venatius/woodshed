"""Local web server. Listens on this computer only."""
from __future__ import annotations
import contextlib
import ctypes
import gzip
import hashlib
import json
import math
import mimetypes
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import imports, ingest, learn, shapes
from .config import DATA, LIBRARY, PLAYING, TUNINGS, Plain, playing, why
from .pipeline import AFTER, VERSION, Song, build, finish, is_draft, old, jload, jsave, lock, save, start_over

# Windows can have the wrong types registered, and browsers then refuse to run the scripts.
for _t, _e in (("text/javascript", ".js"), ("text/javascript", ".mjs"), ("font/woff2", ".woff2"), ("image/svg+xml", ".svg")):
    mimetypes.add_type(_t, _e)

ROOT = Path(__file__).parents[1]
PORT = 4777
app = FastAPI(title="Woodshed", docs_url=None, redoc_url=None, openapi_url=None)
jobs: "queue.Queue[str]" = queue.Queue()
running: dict = {}
gate = threading.Lock()             # two requests at once must not both start the same work
gone: set = set()                   # songs deleted while something was still working on them


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Other websites open in the browser must not be able to use this server."""
    host = (request.headers.get("host") or "").split(":")[0]
    origin = request.headers.get("origin")
    if host not in ("127.0.0.1", "localhost", "testserver"):
        return JSONResponse({"detail": "Local use only."}, 403)
    if origin and not re.match(rf"^http://(127\.0\.0\.1|localhost):{PORT}$", origin):
        return JSONResponse({"detail": "Local use only."}, 403)
    if int(request.headers.get("content-length") or 0) > 5_000_000 and request.url.path != "/api/upload":
        return JSONResponse({"detail": "That is too much to send at once."}, 413)
    r = await call_next(request)
    r.headers["X-Frame-Options"] = "DENY"           # no other page may show this one inside itself
    r.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/audio"):
        r.headers["Cache-Control"] = "no-cache"
    return r


class Leash:
    """One Windows job object around all background work: every program started inside it, and whatever that starts.

    While a song is playing they may only use the processor's small cores, and go last in line for those. How many
    threads they use never changes, so what they work out stays the same. They also stop when Woodshed stops,
    however it stops, so a half-done job cannot go on beside its own restart."""
    class Limits(ctypes.Structure):                       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("memory", ctypes.c_size_t * 2),
                    ("count", ctypes.c_uint32), ("cores", ctypes.c_size_t), ("priority", ctypes.c_uint32),
                    ("schedule", ctypes.c_uint32), ("rest", ctypes.c_size_t * 10)]

    def __init__(self):
        self.k = k = ctypes.WinDLL("kernel32")
        k.CreateJobObjectW.restype = ctypes.c_void_p
        self.job, self.easy, self.turn = ctypes.c_void_p(k.CreateJobObjectW(None, None)), None, threading.Lock()
        n = ctypes.c_uint32()
        k.GetSystemCpuSetInformation(None, 0, ctypes.byref(n), None, 0)
        b = ctypes.create_string_buffer(max(32, n.value))
        k.GetSystemCpuSetInformation(b, n, ctypes.byref(n), None, 0)
        cpus = [b.raw[i:i + 32] for i in range(0, n.value, 32) if b.raw[i + 12:i + 14] == b"\0\0"]   # the first 64
        least = min((c[18] for c in cpus), default=0)
        small = [c[14] for c in cpus if c[18] == least]
        if len(small) == len(cpus):                       # all cores alike: take half
            small = small[len(small) // 2:]
        self.all, self.small = (sum(1 << i for i in x) for x in ([c[14] for c in cpus], small))
        # Set by hand because the usual count follows the cores allowed at that moment.
        self.env = {**{f"{x}_NUM_THREADS": str(len({c[15] for c in cpus}) or 4) for x in ("OMP", "MKL")},
                    "OPENBLAS_NUM_THREADS": str(len(cpus) or 4)}
        self.pace()

    def pace(self):
        """Follow the page: easy while it plays, full speed otherwise."""
        with self.turn:
            if (easy := playing()) != self.easy:
                self.easy = easy
                x = self.Limits(flags=0x2030, cores=self.small if easy else self.all, priority=0x4000 if easy else 0x20)
                self.k.SetInformationJobObject(self.job, 9, ctypes.byref(x), ctypes.sizeof(x))

    def hold(self, p):
        self.k.AssignProcessToJobObject(self.job, ctypes.c_void_p(int(p._handle)))

    def start(self, cmd, **kw):
        """Held before its first instruction, so nothing it starts can slip out."""
        p = subprocess.Popen(cmd, creationflags=4, env={**self.env, **os.environ}, **kw)
        self.hold(p)
        ctypes.WinDLL("ntdll").NtResumeProcess(ctypes.c_void_p(int(p._handle)))
        return p

    def wait(self, p):
        while True:
            self.pace()
            try:
                return p.wait(1)
            except subprocess.TimeoutExpired:
                pass


leash = Leash()


@app.post("/api/playing")
def still_playing():
    """The page says this every few seconds while a song plays, and background work goes easy until it stops saying so."""
    PLAYING.touch()
    leash.pace()
    return {"ok": True}


def folder(sid):
    if not re.fullmatch(r"[\w-]{6,40}", sid) or not (LIBRARY / sid).is_dir():
        raise HTTPException(404, "That song is not in your library.")
    return LIBRARY / sid


def tracked(sid, part):
    """Remember downloads started by this thread, and stop them if the song has been deleted."""
    def started(p):
        running[sid + part] = p
        leash.hold(p)
        if sid in gone:
            p.kill()
    ingest.watcher.started = started


def worker():
    while True:
        sid = jobs.get()
        d = LIBRARY / sid
        try:
            if sid in gone or not d.is_dir():
                continue
            tracked(sid, "")
            if not (d / "song.wav").exists():
                Song(sid).status("separate", "fetching")
                meta = jload(d / "meta.json", {})
                if not meta.get("youtube"):
                    raise Plain("The recording of this song is missing. Remove the song, then add the file again.")
                got = ingest.fetch(meta["youtube"], d)
                if sid in gone:
                    continue
                meta.update({k: v for k, v in got.items() if v})
                jsave(d / "meta.json", meta)
            run([sys.executable, "-W", "ignore", "-m", "engine.pipeline", sid], d, sid)
        except Exception as e:
            try:
                if sid not in gone:
                    Song(sid).status("failed", "failed", why(e, "The song could not be downloaded. Check your internet connection, then try again."))
            except Exception:                       # keep the queue alive whatever happens
                pass
        finally:
            running.pop(sid, None)
            if sid in gone:                         # a stopped download can leave an empty folder behind
                sweep(sid)
            jobs.task_done()


def sweep(sid):
    d = LIBRARY / sid
    if d.is_dir() and not (d / "meta.json").exists():
        shutil.rmtree(d, ignore_errors=True)


WATCH = [sys.executable, "-X", "utf8", "-W", "ignore", "-m", "engine.watch"]


def run(cmd, d, sid, part=""):
    with open(d / "log.txt", "a", encoding="utf8") as log:
        p = leash.start(cmd, cwd=ROOT, stdout=log, stderr=log)
        running[sid + part] = p
        leash.wait(p)
    if sid in gone:
        return
    if part:
        running.pop(sid + part, None)
        if p.returncode and jload(d / part / "status.json", {}).get("state") != "failed":
            jsave(d / part / "status.json", {"state": "failed", "error": "Watching the video stopped early. Try again."})
        return
    s = jload(d / "status.json", {})
    if s.get("state") == "ready" and s.get("sides"):    # only the left and right guitars were lost. The next start tries them again
        return
    if p.returncode and s.get("state") != "failed":
        Song(sid).status("failed", "failed", "Processing stopped early. Try again.")


def busy(d):
    return jload(d / "status.json", {}).get("state") in ("working", "queued", "fetching")


def again(sid, *stages):
    """Listen again. The finished song stays playable and fixable until the new version is ready."""
    d = folder(sid)
    with gate:
        if busy(d):
            raise HTTPException(409, "This song is already being processed.")
        if (d / "cache").is_dir():
            with lock(sid):
                start_over(sid, stages)
        enqueue(sid)
    return {"ok": True}


def enqueue(sid):
    gone.discard(sid)
    (LIBRARY / sid).mkdir(parents=True, exist_ok=True)
    old = jload(LIBRARY / sid / "status.json", {})
    jsave(LIBRARY / sid / "status.json", {**old, "state": "queued", "error": None, "sides": False, "at": time.time()})
    jobs.put(sid)


@app.on_event("startup")
def boot():
    shutil.rmtree(DATA / "incoming", ignore_errors=True)
    for p in (DATA / "learned.json", DATA / "corrections.json"):
        mend(p)
    for d in list(LIBRARY.iterdir()):           # anything left half done when the app was closed
        if not d.is_dir():
            continue
        try:
            repair(d)
            s, ready = jload(d / "status.json", {}), (d / "song.json").exists()
            if s.get("state") in ("working", "queued", "fetching"):
                Song(d.name).status("failed", "ready" if ready else "failed",
                                    "Stopped when Woodshed was closed. Finished steps are kept.")
            elif not ready and s.get("state") != "failed":      # without this the page would offer no way on
                Song(d.name).status("failed", "failed", "A saved file was damaged. Try again to rebuild this song.")
            elif ready and s.get("sides"):       # only the left and right guitars were still being written
                jobs.put(d.name)
            if video_busy(d):
                jsave(d / "video" / "status.json", {"state": "failed", "error": "Stopped when Woodshed was closed."})
        except Exception:                       # one song in trouble must not stop the app
            traceback.print_exc()
    threading.Thread(target=worker, daemon=True).start()
    if any(old(d) for d in LIBRARY.iterdir() if d.is_dir()):
        leash.start([sys.executable, "-W", "ignore", "-m", "engine.pipeline", "--freshen"], cwd=ROOT)


def mend(p, quick=True):
    """A power cut can leave a saved file full of zeros. Set it aside, so it cannot stop the app or hide the library.
    Says whether it had to."""
    try:
        with p.open("rb") as f:                          # for a big file its two ends tell, so starting stays quick
            whole = quick and p.stat().st_size > 100_000 and f.read(1) in b"{[" and f.seek(-1, 2) and f.read(1) in b"}]"
        whole or jload(p)
    except ValueError:
        try:
            p.replace(p.with_name(p.name + ".broken"))
            return True
        except OSError:                                  # another program has it open: next time
            pass
    except OSError:
        pass
    return False


def recall(d):
    """After damage to the saved fixes, go back to the ones before the latest. They are kept for undo."""
    hist = jload(d / "undo.json", [])
    if hist:
        jsave(d / "fixes.json", hist.pop()["fixes"])
        jsave(d / "undo.json", hist)


def repair(d):
    """Put back a damaged tab or song details from what is left."""
    hurt = [p for q in ("", "video/", "cache*/") for p in d.glob(q + "*.json") if mend(p)]
    if d / "fixes.json" in hurt:
        recall(d)
    if (d / "meta.json").exists() and not (d / "song.json.broken").exists():
        return
    s = jload(d / "song.json")
    if not s and (d / "cache" / "notes.json").exists():
        try:
            s = finish(d.name)
            (d / "song.json.broken").unlink(missing_ok=True)
        except Exception:
            traceback.print_exc()
            Song(d.name).status("failed", "failed", "A saved file was damaged. Try again to rebuild this song.")
    if not (d / "meta.json").exists() and (s or (d / "song.wav").exists()):
        yt = d.name[3:] if d.name.startswith("yt-") else None
        jsave(d / "meta.json", {"title": "Unnamed song", "artist": "", "youtube": yt, "added": time.time(),
                                **{k: s[k] for k in ("title", "artist", "duration") if s and s.get(k)}})


def progress_of(d):
    """status.json plus the separator's own progress, with seconds left as of now."""
    s = jload(d / "status.json", {})
    if s.get("state") != "working":
        return {**s, "draft_ready": is_draft(d), "eta": None}
    sep = jload(d / "cache-new" / "separating.json") or jload(d / "cache" / "separating.json", {})
    eta = max(3, (s.get("eta") or 0) - (time.time() - s.get("at", 0)))
    if s.get("stage") == "separate" and "left" in sep:
        eta = sep["left"] + AFTER["rhythm"]
    return {**s, **sep, "draft_ready": is_draft(d), "eta": round(eta)}


@app.get("/api/songs")
def songs():
    out = []
    for d in LIBRARY.iterdir():
        try:
            m, sm, s = jload(d / "meta.json"), jload(d / "summary.json"), progress_of(d)
        except ValueError:                          # one damaged song must not hide the others
            repair(d)
            continue
        if not m:
            continue
        row = {"id": d.name, **{k: m.get(k) for k in ("title", "artist", "duration", "youtube", "added")},
               "status": s, "ready": (d / "song.json").exists(), "draft": is_draft(d)}
        if sm:
            row.update(sm)
        out.append(row)
    return sorted(out, key=lambda r: -(r.get("added") or 0))


@app.post("/api/resolve")
def resolve(text: str = Body(embed=True)):
    try:
        return ingest.resolve(text)
    except Plain as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(502, "Could not reach the site. Check your internet connection and try again.")


@app.post("/api/songs")
def add(youtube: str = Body(embed=True), title: str = Body("", embed=True)):
    vid = youtube if re.fullmatch(r"[\w-]{11}", youtube) else None
    if not vid:
        raise HTTPException(400, "That is not a YouTube video.")
    sid = "yt-" + vid
    d = LIBRARY / sid
    t, a = ingest.split_title(title[:300])
    with gate:
        if r := there(sid):
            return r
        d.mkdir(parents=True, exist_ok=True)
        jsave(d / "meta.json", {**{"title": t or "New song", "artist": a}, **jload(d / "meta.json", {}), "youtube": vid,
                                "added": time.time()})
        enqueue(sid)
    return {"id": sid}


def there(sid):
    """The answer for a song that is already in the library or on its way."""
    d = LIBRARY / sid
    if (d / "song.json").exists() and (busy(d) or not is_draft(d)):   # an unfinished draft carries on instead
        return {"id": sid, "existing": True}
    return {"id": sid} if busy(d) else None


@app.post("/api/upload")
def upload(file: UploadFile = File(...)):
    data = file.file.read(200_000_001)
    if len(data) > 200_000_000:
        raise HTTPException(413, "That file is over 200 MB.")
    sid = "file-" + hashlib.sha1(data).hexdigest()[:12]
    d = LIBRARY / sid
    if r := there(sid):
        return r
    (DATA / "incoming").mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=DATA / "incoming"))       # aside, so a bad or repeated file cannot harm a song
    try:
        (tmp / "source.bin").write_bytes(data)
        ingest.to_wav(tmp / "source.bin", tmp / "song.wav")
        long = ingest.check(tmp / "song.wav")
        t, a = ingest.split_title(Path(file.filename or "").stem.replace("_", " ")[:300])
        with gate:
            if r := there(sid):
                return r
            d.mkdir(parents=True, exist_ok=True)
            (tmp / "song.wav").replace(d / "song.wav")
            jsave(d / "meta.json", {"title": t or "New song", "artist": a, "added": time.time(), "duration": long})
            enqueue(sid)
    except Plain as e:
        raise HTTPException(400, str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"id": sid}


packed: dict = {}                   # the last few songs opened, ready to send


def stamp(d):
    """Changes whenever the song or its draft state does."""
    try:
        s = (d / "song.json").stat()
    except OSError:
        return None
    return s.st_mtime_ns, s.st_size, is_draft(d), (d / "fixes.json.broken").exists(), VERSION


def pack(x):
    """A song is several megabytes. FastAPI checks every value in it again before sending, which took over a second."""
    return gzip.compress(json.dumps(x, ensure_ascii=False, separators=(",", ":"), default=lambda o: o.item()).encode("utf8", "replace"), 3)


def send(body, request):
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(body, media_type="application/json", headers={"Content-Encoding": "gzip"})
    return Response(gzip.decompress(body), media_type="application/json")


@app.get("/api/songs/{sid}")
def song(sid: str, request: Request):
    d = folder(sid)
    was = stamp(d)
    if was and (had := packed.get(sid)) and had[0] == was:
        return send(had[1], request)
    s = opened(sid, d)
    body = pack(s)
    # Not kept if it changed meanwhile, carries a one-time notice, or could still be brought up to date.
    if was and was == stamp(d) and "notice" not in s and s.get("version", 0) >= VERSION:
        packed.pop(sid, None)
        packed[sid] = (was, body)
        while len(packed) > 8:
            packed.pop(next(iter(packed)), None)
    return send(body, request)


def opened(sid, d):
    try:
        s = jload(d / "song.json")
    except ValueError:                                  # damaged in the middle, which the quick look at the start misses
        with lock(sid):
            mend(d / "song.json", quick=False)
        repair(d)
        s = jload(d / "song.json")
    if not s:
        raise HTTPException(409, "This song is still being worked out.")
    if s.get("version", 0) < VERSION:                   # perhaps being brought up to date right now
        with contextlib.suppress(Exception), lock(sid):
            s = jload(d / "song.json") or s
    if s.get("version", 0) < VERSION and not busy(d) and (d / "cache" / "notes.json").exists():
        try:
            s = finish(sid)                             # made by an older Woodshed: a few seconds bring it up to date
        except Exception:
            traceback.print_exc()                       # the old tab still opens
    lost = d / "fixes.json.broken"
    if lost.exists():                                   # said once
        with contextlib.suppress(OSError):
            lost.replace(d / "fixes.json.damaged")
        s = {**s, "notice": "Your saved fixes were damaged. Check this song: at least the latest fix may be missing."}
    return {**s, "draft": is_draft(d)}


@app.get("/api/songs/{sid}/status")
def status(sid: str):
    d = folder(sid)
    return progress_of(d)


@app.post("/api/songs/{sid}/retry")
def retry(sid: str):
    d = folder(sid)
    with gate:
        if not busy(d):
            enqueue(sid)
    return {"ok": True}


@app.post("/api/songs/{sid}/redo")
def redo(sid: str):
    """Listen again with the current version of the app. Separated instruments and the user's fixes are kept."""
    return again(sid, "rhythm", "chords", "harm", "notes", "lyrics", "form")


@app.patch("/api/songs/{sid}/meta")
def meta(sid: str, title: str = Body(embed=True), artist: str = Body(embed=True)):
    """Fix the name, then look the lyrics up again."""
    d = folder(sid)
    if busy(d):
        raise HTTPException(409, "Wait until this song is finished, then rename it.")
    m = jload(d / "meta.json", {})
    m.update(title=title.strip()[:200] or m.get("title"), artist=artist.strip()[:200])
    jsave(d / "meta.json", m)
    return again(sid, "lyrics", "form")


@app.post("/api/songs/{sid}/fix")
def fix(sid: str, request: Request, body: dict = Body(...)):
    """Save one correction and rebuild the tab. The last 200 states are kept for undo."""
    d = folder(sid)
    if not (d / "song.json").exists():
        raise HTTPException(409, "This song is still being worked out.")
    with lock(sid):
        old = jload(d / "fixes.json", {})
        hist = jload(d / "undo.json", [])
        back = {}
        if body.get("kind") == "undo":
            if not hist:
                raise HTTPException(400, "Nothing to undo.")
            last = hist.pop()
            learn.forget(last["back"])
            fx = last["fixes"]
            out = build(sid, fx)
        else:
            try:                                        # invalid numbers or letters would make the song unreadable
                body = json.loads(json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf8", "replace"))
            except ValueError:
                raise HTTPException(400, "That could not be saved: one of its numbers is not valid.")
            fx = json.loads(json.dumps(old))
            now = jload(d / "song.json")
            # Keep the tuning and capo on screen, so an update to the app cannot change them under a small fix.
            fx.setdefault("setup", {"tuning": now["tuning"]["name"], "capo": now["capo"], "auto": True})
            try:
                back = learn.apply(fx, body, now)
                out = build(sid, fx)
                check_placed(body, out)
                if body.get("kind") in ("note", "add") and set(out["unplaced"]) - set(now.get("unplaced", [])):
                    raise Plain("it would push out another note you fixed on the same string")
            except (KeyError, ValueError, TypeError, StopIteration, IndexError, AttributeError, OverflowError) as e:
                learn.forget(back)
                raise HTTPException(400, f"That could not be saved: {why(e, 'it does not match this song')}.")
            hist = (hist + [{"fixes": old, "back": back}])[-200:]
        jsave(d / "undo.json", hist)
        jsave(d / "fixes.json", fx)
        save(sid, out)
    return send(pack(out), request)


def check_placed(body, out):
    """Say so when a chosen string and fret cannot be played with the notes around it."""
    if body.get("kind") not in ("note", "add") or "string" not in body:
        return
    t = float(body["t"] if body["kind"] == "add" else body["key"].split(":")[1])
    if not any(n["string"] == int(body["string"]) and n["fret"] == int(body["fret"]) and abs(n["t"] - t) < 0.08
               for v in out["versions"].values() for n in v["full"]):
        raise Plain("another note is already on that string at the same moment")


@app.get("/api/shapes")
def chord_shapes(label: str, tuning: str = "Standard", capo: int = 0):
    p = shapes.parse(label, strict=True)
    if not p or tuning not in TUNINGS or not 0 <= capo <= 11:
        raise HTTPException(400, "I do not know that chord. Try names like Am7, F#m or Gsus4.")
    v = shapes.voicings(*p, tuple(TUNINGS[tuning]), capo, 8)
    return {"name": shapes.name(*p), "shapes": [shapes.shape_info(x, capo) for x in v]}


@app.post("/api/songs/{sid}/compare")
def compare(sid: str, text: str = Body(embed=True)):
    """Check the song against a tab or chord sheet the user pasted."""
    d = folder(sid)
    song = jload(d / "song.json")
    if not song:
        raise HTTPException(409, "This song is still being worked out.")
    try:
        return imports.compare_text(text, song)
    except ValueError as e:
        raise HTTPException(400, str(e))


def video_busy(d):
    return jload(d / "video" / "status.json", {}).get("state") == "working"


@app.get("/api/songs/{sid}/video")
def video_status(sid: str):
    d = folder(sid) / "video"
    return {**jload(d / "status.json", {"state": "none"}), "about": jload(d / "about.json")}


@app.post("/api/songs/{sid}/video")
def video_get(sid: str, link: str = Body("", embed=True)):
    """Download a lesson or performance so the user can mark the neck in it. Empty link: the song's own video."""
    d = folder(sid)
    vid = ingest.youtube_id(link) if link.strip() else jload(d / "meta.json", {}).get("youtube")
    if not vid:
        raise HTTPException(400, "Paste a YouTube link to a video that shows the guitar neck.")
    if not (d / "song.json").exists():
        raise HTTPException(409, "Wait until the song is ready, then add a video.")
    with gate:
        if video_busy(d):
            raise HTTPException(409, "A video is already being worked on for this song.")
        (d / "video").mkdir(exist_ok=True)
        jsave(d / "video" / "status.json", {"state": "working", "label": "Downloading the video"})

    def go():
        from . import watch
        tracked(sid, "video")
        try:
            watch.fetch(sid, vid)
            (d / "video" / "marks.json").unlink(missing_ok=True)                  # corners from an earlier video
            jsave(d / "video" / "status.json", {"state": "working", "label": "Finding the neck"})
            run(WATCH + [sid], d, sid, "video")
            state = None
        except Exception as e:
            state = {"state": "failed", "error": why(e, "The video could not be downloaded. Check your internet connection, then try again.")[:300]}
        running.pop(sid + "video", None)
        if sid in gone:
            sweep(sid)
        elif state:
            jsave(d / "video" / "status.json", state)
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True}


@app.get("/api/songs/{sid}/video/frame")
def video_frame(sid: str, t: float = 0, corners: str = ""):
    from . import watch
    import cv2
    p = folder(sid) / "video" / "clip.mp4"
    if not p.exists():
        raise HTTPException(404, "The video is not ready.")
    try:
        im = watch.frame_at(p, max(0.0, t))
        if corners:
            v = [float(x) for x in corners.split(",")]
            if len(v) != 8 or not all(-1 < x < 2 for x in v):
                raise Plain("Mark all four corners.")
            watch.draw_frets(im, list(zip(v[::2], v[1::2])))
    except ValueError as e:
        raise HTTPException(400, why(e, "Mark all four corners."))
    return Response(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes(), media_type="image/jpeg")


def area(c):
    return abs(sum(x * v - u * y for (x, y), (u, v) in zip(c, c[1:] + c[:1]))) / 2


@app.post("/api/songs/{sid}/video/marks")
def video_marks(sid: str, marks: list = Body(embed=True)):
    d = folder(sid)
    if video_busy(d) or not all((d / f).exists() for f in ("song.json", "video/clip.mp4")):
        raise HTTPException(409, "The video is not ready.")
    try:
        clean = [{"t": float(m["t"]), "corners": [[min(1.0, max(0.0, float(x))), min(1.0, max(0.0, float(y)))]
                                                  for x, y in m["corners"]]} for m in marks[:6]]
        assert clean and all(len(m["corners"]) == 4 and 0 <= m["t"] < math.inf and area(m["corners"]) > 1e-4 for m in clean)
    except (AssertionError, KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(400, "Mark all four corners.")
    with gate:
        if video_busy(d):
            raise HTTPException(409, "The video is not ready.")
        jsave(d / "video" / "marks.json", clean)
        jsave(d / "video" / "status.json", {"state": "working", "label": "Matching the video to the song"})
    threading.Thread(target=run, args=(WATCH + [sid], d, sid, "video"),
                     daemon=True).start()
    return {"ok": True}


@app.delete("/api/songs/{sid}")
def remove(sid: str):
    """Moves the song to the app's trash folder, so it can be brought back."""
    d = folder(sid)
    gone.add(sid)
    for p in [running[k] for k in (sid, sid + "video") if k in running]:   # stop each job and its helpers
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            pass
    trash = DATA / "trash"
    trash.mkdir(exist_ok=True)
    for _ in range(30):                             # all or nothing: a file still open must not leave half a song
        try:
            d.rename(trash / f"{sid}-{int(time.time())}")
            return {"ok": True}
        except FileNotFoundError:                   # a second click got here first
            return {"ok": True}
        except OSError:
            time.sleep(0.2)
    gone.discard(sid)
    raise HTTPException(409, "Something is still using this song. Wait a moment, then remove it again.")


@app.get("/api/progress")
def progress():
    return learn.report()


@app.get("/audio/{sid}/{stem}.ogg")
def audio(sid: str, stem: str):
    if stem not in ("guitar", "vocals", "bass", "drums", "rest"):
        raise HTTPException(404)
    p = folder(sid) / "web" / f"{stem}.ogg"
    if not p.exists():
        raise HTTPException(404, "Audio not ready.")
    return FileResponse(p, media_type="audio/ogg", headers={"Cache-Control": "no-cache"})


STEMS = ("guitar", "vocals", "bass", "drums", "rest")
unpack = ThreadPoolExecutor(5)


def cut(path, at, n, width):
    """n frames from frame `at`, silence past the end. Opus needs a short run-up to sound the same as in one go."""
    import soundfile as sf
    with sf.SoundFile(str(path)) as f:
        run = min(at, 9600)
        got = np.zeros((0, f.channels), "float32")
        if at < f.frames:
            f.seek(at - run)
            got = f.read(n + run, dtype="float32", always_2d=True)[run:]
        y = np.zeros((width, n), "int16")
        k = len(got)
        y[:, :k] = np.clip((got.T[[0, -1]] if width == 2 else got.mean(1)[None]) * 16384, -32768, 32767)      # half level: loud mixes go past full scale
        return y


@app.get("/audio/{sid}/piece")
def piece(sid: str, at: float = 0, seconds: float = 12, only: str = ""):
    """A few seconds of every instrument, already unpacked, so the page can play without reading whole files first."""
    import soundfile as sf
    web = folder(sid) / "web"
    want = STEMS if not only else (only,)
    if not set(want) <= set(STEMS) or not (0 <= at < 36000 and 0 < seconds <= 30):
        raise HTTPException(404)
    if not all((web / f"{s}.ogg").exists() for s in want):
        raise HTTPException(404, "Audio not ready.")
    long = min(i.frames for i in (sf.info(str(web / f"{s}.ogg")) for s in want))
    a = round(at * 48000)
    n = max(0, min(round(seconds * 48000), long - a))
    got = list(unpack.map(lambda s: cut(web / f"{s}.ogg", a, n, 2 if s in ("guitar", "rest") else 1), want))
    y = np.concatenate(got)
    return Response(y.tobytes(), media_type="application/octet-stream",
                    headers={"X-Channels": str(len(y)), "X-Seconds": f"{long / 48000:.4f}", "Cache-Control": "no-store"})


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")


def sockets():
    """Windows looks for "localhost" at ::1 first and waits a fifth of a second before trying 127.0.0.1, so answer at both."""
    out = []
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        s = None
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
            s.bind((host, PORT))
            out.append(s)
        except OSError:
            if s:
                s.close()
            if family == socket.AF_INET:
                raise
    return out


def main():
    import uvicorn
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=sockets())


if __name__ == "__main__":
    main()
