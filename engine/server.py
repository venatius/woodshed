"""Local web server. Listens on this computer only."""
from __future__ import annotations
import hashlib
import json
import mimetypes
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import imports, ingest, learn, shapes
from .config import DATA, LIBRARY, TUNINGS
from .pipeline import AFTER, VERSION, Song, build, finish, is_draft, jload, jsave, lock, save, start_over

# Windows can have the wrong types registered, and browsers then refuse to run the scripts.
for _t, _e in (("text/javascript", ".js"), ("text/javascript", ".mjs"), ("font/woff2", ".woff2"), ("image/svg+xml", ".svg")):
    mimetypes.add_type(_t, _e)

ROOT = Path(__file__).parents[1]
PORT = 4777
app = FastAPI(title="Woodshed", docs_url=None, redoc_url=None, openapi_url=None)
jobs: "queue.Queue[str]" = queue.Queue()
running: dict = {}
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
    r = await call_next(request)
    r.headers["X-Frame-Options"] = "DENY"           # no other page may show this one inside itself
    r.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/audio"):
        r.headers["Cache-Control"] = "no-cache"
    return r


def folder(sid):
    if not re.fullmatch(r"[\w-]{6,40}", sid) or not (LIBRARY / sid).is_dir():
        raise HTTPException(404, "That song is not in your library.")
    return LIBRARY / sid


def tracked(sid, part):
    """Remember downloads started by this thread, and stop them if the song has been deleted."""
    def started(p):
        running[sid + part] = p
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
                got = ingest.fetch(meta["youtube"], d)
                if sid in gone:
                    continue
                meta.update({k: v for k, v in got.items() if v})
                jsave(d / "meta.json", meta)
            run([sys.executable, "-W", "ignore", "-m", "engine.pipeline", sid], d, sid)
        except Exception as e:
            try:
                if sid not in gone:
                    Song(sid).status("failed", "failed", str(e))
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
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=log)
        running[sid + part] = p
        p.wait()
    if sid in gone:
        return
    if part:
        running.pop(sid + part, None)
        if p.returncode and jload(d / part / "status.json", {}).get("state") != "failed":
            jsave(d / part / "status.json", {"state": "failed", "error": "Watching the video stopped early. Try again."})
        return
    s = jload(d / "status.json", {})
    if p.returncode and s.get("state") != "failed":
        Song(sid).status("failed", "failed", "Processing stopped early. Try again.")


def busy(d):
    return jload(d / "status.json", {}).get("state") in ("working", "queued", "fetching")


def again(sid, *stages):
    """Listen again. The finished song stays playable and fixable until the new version is ready."""
    d = folder(sid)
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
    jsave(LIBRARY / sid / "status.json", {**old, "state": "queued", "error": None, "at": time.time()})
    jobs.put(sid)


@app.on_event("startup")
def boot():
    for d in list(LIBRARY.iterdir()):           # anything left half done when the app was closed
        s = jload(d / "status.json", {})
        if s.get("state") in ("working", "queued", "fetching"):
            Song(d.name).status("failed", "ready" if (d / "song.json").exists() else "failed",
                                "Stopped when Woodshed was closed. Finished steps are kept.")
        if video_busy(d):
            jsave(d / "video" / "status.json", {"state": "failed", "error": "Stopped when Woodshed was closed."})
    threading.Thread(target=worker, daemon=True).start()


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
        m = jload(d / "meta.json")
        if not m:
            continue
        s = progress_of(d)
        row = {"id": d.name, **{k: m.get(k) for k in ("title", "artist", "duration", "youtube", "added")},
               "status": s, "ready": (d / "song.json").exists(), "draft": is_draft(d)}
        sm = jload(d / "summary.json")
        if sm:
            row.update(sm)
        out.append(row)
    return sorted(out, key=lambda r: -(r.get("added") or 0))


@app.post("/api/resolve")
def resolve(text: str = Body(embed=True)):
    if not text.strip():
        raise HTTPException(400, "Paste a link or type a song name.")
    try:
        return ingest.resolve(text)
    except (ValueError, RuntimeError) as e:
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
    if (d / "song.json").exists() and (busy(d) or not is_draft(d)):   # an unfinished draft carries on instead
        return {"id": sid, "existing": True}
    if busy(d):
        return {"id": sid}
    d.mkdir(parents=True, exist_ok=True)
    t, a = ingest.split_title(title)
    jsave(d / "meta.json", {**{"title": t or "New song", "artist": a}, **jload(d / "meta.json", {}), "youtube": vid,
                            "added": time.time()})
    enqueue(sid)
    return {"id": sid}


@app.post("/api/upload")
def upload(file: UploadFile = File(...)):
    data = file.file.read(200_000_001)
    if len(data) > 200_000_000:
        raise HTTPException(413, "That file is over 200 MB.")
    sid = "file-" + hashlib.sha1(data).hexdigest()[:12]
    d = LIBRARY / sid
    if (d / "song.json").exists() and (busy(d) or not is_draft(d)):   # an unfinished draft carries on instead
        return {"id": sid, "existing": True}
    if busy(d):
        return {"id": sid}
    d.mkdir(parents=True, exist_ok=True)
    src = d / "source.bin"
    src.write_bytes(data)
    try:
        ingest.to_wav(src, d / "song.wav")
    except RuntimeError as e:
        shutil.rmtree(d)
        raise HTTPException(400, str(e))
    src.unlink()
    import soundfile as sf
    t, a = ingest.split_title(Path(file.filename or "Song").stem.replace("_", " "))
    long = sf.info(str(d / "song.wav")).duration
    if long > 900:
        shutil.rmtree(d)
        raise HTTPException(413, "That recording is longer than 15 minutes. Cut out the song you want first.")
    jsave(d / "meta.json", {"title": t, "artist": a, "added": time.time(), "duration": long})
    enqueue(sid)
    return {"id": sid}


@app.get("/api/songs/{sid}")
def song(sid: str):
    d = folder(sid)
    s = jload(d / "song.json")
    if not s:
        raise HTTPException(409, "This song is still being worked out.")
    if s.get("version", 0) < VERSION and not busy(d) and (d / "cache" / "notes.json").exists():
        try:
            s = finish(sid)                             # made by an older Woodshed: a few seconds bring it up to date
        except Exception:
            traceback.print_exc()                       # the old tab still opens
    return {**s, "draft": is_draft(d)}


@app.get("/api/songs/{sid}/status")
def status(sid: str):
    d = folder(sid)
    return progress_of(d)


@app.post("/api/songs/{sid}/retry")
def retry(sid: str):
    if busy(folder(sid)):
        return {"ok": True}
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
def fix(sid: str, body: dict = Body(...)):
    """Save one correction and rebuild the tab. The last 200 states are kept for undo."""
    d = folder(sid)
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
            fx = json.loads(json.dumps(old))
            now = jload(d / "song.json")
            # Keep the tuning and capo on screen, so an update to the app cannot change them under a small fix.
            fx.setdefault("setup", {"tuning": now["tuning"]["name"], "capo": now["capo"], "auto": True})
            try:
                back = learn.apply(fx, body, now)
                out = build(sid, fx)
                check_placed(body, out)
                if body.get("kind") in ("note", "add") and set(out["unplaced"]) - set(now.get("unplaced", [])):
                    raise ValueError("it would push out another note you fixed on the same string")
            except (KeyError, ValueError, TypeError, StopIteration, IndexError) as e:
                learn.forget(back)
                raise HTTPException(400, f"That could not be saved: {e or 'it no longer matches this song'}.")
            hist = (hist + [{"fixes": old, "back": back}])[-200:]
        jsave(d / "undo.json", hist)
        jsave(d / "fixes.json", fx)
        save(sid, out)
    return out


def check_placed(body, out):
    """Say so when a chosen string and fret cannot be played with the notes around it."""
    if body.get("kind") not in ("note", "add") or "string" not in body:
        return
    t = float(body["t"] if body["kind"] == "add" else body["key"].split(":")[1])
    if not any(n["string"] == int(body["string"]) and n["fret"] == int(body["fret"]) and abs(n["t"] - t) < 0.08
               for v in out["versions"].values() for n in v["full"]):
        raise ValueError("another note is already on that string at the same moment")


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
    try:
        return imports.compare_text(text, jload(d / "song.json"))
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
            state = {"state": "failed", "error": str(e)[:300]}
        running.pop(sid + "video", None)
        if sid in gone:
            sweep(sid)
        elif state:
            jsave(d / "video" / "status.json", state)
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True}


@app.get("/api/songs/{sid}/video/frame")
def video_frame(sid: str, t: float = 0, corners: str = ""):
    from fastapi import Response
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
                raise ValueError("Mark all four corners.")
            watch.draw_frets(im, list(zip(v[::2], v[1::2])))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes(), media_type="image/jpeg")


@app.post("/api/songs/{sid}/video/marks")
def video_marks(sid: str, marks: list = Body(embed=True)):
    d = folder(sid)
    if video_busy(d) or not (d / "video" / "clip.mp4").exists():
        raise HTTPException(409, "The video is not ready.")
    try:
        clean = [{"t": float(m["t"]), "corners": [[min(1.0, max(0.0, float(x))), min(1.0, max(0.0, float(y)))]
                                                  for x, y in m["corners"]]} for m in marks[:6]]
        assert clean and all(len(m["corners"]) == 4 for m in clean)
    except (AssertionError, KeyError, TypeError, ValueError):
        raise HTTPException(400, "Mark all four corners.")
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


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")


def main():
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
