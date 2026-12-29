"""Links and files in, a clean WAV and song details out."""
from __future__ import annotations
import difflib
import json
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from .config import Plain

UA = {"User-Agent": "Mozilla/5.0 (compatible; local-practice-app/0.1)"}
NOISE = re.compile(r"\s*[\(\[][^)\]]*(official|video|audio|lyrics?|remaster(ed)?|hd|hq|4k|visuali[sz]er|music)[^)\]]*[\)\]]"
                   r"|\s*[-|]\s*(official.*|lyrics?|remastered.*|\d{4} remaster.*)$", re.I)


def get_json(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf8"))


watcher = threading.local()         # the server sets .started here, so deleting a song can stop its download


def ytdlp(*args, timeout=300):
    exe = Path(sys.executable).with_name("yt-dlp.exe")
    cmd = [str(exe) if exe.exists() else "yt-dlp", "--no-warnings", "--js-runtimes", "node", *args]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf8", errors="replace")
    started = getattr(watcher, "started", None)
    if started:
        started(p)
    try:
        stdout, stderr = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        raise Plain("YouTube took too long to answer. Try again.")
    if p.returncode:
        err = (stderr.strip().splitlines() or ["unknown error"])[-1]
        raise Plain(re.sub(r"^ERROR:\s*", "", err))
    return stdout


def youtube_id(text):
    m = re.search(r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:[^ ]*&)?v=|shorts/|live/|embed/))([\w-]{11})", text)
    return m[1] if m else None


def split_title(title, channel=""):
    t = NOISE.sub("", title or "").strip()
    channel = re.sub(r"\s*-\s*Topic$|VEVO$", "", channel or "").strip()
    m = re.match(r"^(.+?)\s+(?:-{1,2}|–|—)\s+(.+)$", t)
    if m:
        a, b = m[1].strip(' "'), m[2].strip(' "')
        if channel and difflib.SequenceMatcher(None, b.lower(), channel.lower()).ratio() > 0.8:
            a, b = b, a
        return b, a
    return t.strip(' "'), channel


def search(query, n=6, duration=None):
    out = []
    for line in ytdlp("--flat-playlist", "-j", f"ytsearch{n}:{query}", timeout=60).splitlines():
        d = json.loads(line)
        if not d.get("duration"):
            continue
        title, ch = d.get("title") or "", d.get("channel") or d.get("uploader") or ""
        s = 0.0
        low = title.lower()
        s += 2 if ch.endswith(" - Topic") else 0
        s += 1 if "remaster" in low or "official audio" in low else 0
        s += 0.5 if d.get("channel_is_verified") else 0
        q = query.lower()
        for bad in ("live", "cover", "remix", "sped up", "slowed", "karaoke", "lesson", "tutorial", "reaction", "8d", "nightcore", "acoustic"):
            if re.search(rf"\b{bad}\b", low) and bad not in q:
                s -= 3
        if duration:
            s -= min(4, abs(d["duration"] - duration) / 4)
        s += 2 * difflib.SequenceMatcher(None, q, f"{title} {ch}".lower()).ratio()
        out.append({"id": d["id"], "title": title, "channel": ch, "duration": int(d["duration"]),
                    "thumb": f"https://i.ytimg.com/vi/{d['id']}/mqdefault.jpg", "score": round(s, 2)})
    return sorted(out, key=lambda x: -x["score"])


def resolve(text):
    """What the user pasted -> {'kind': 'youtube', 'id'} or {'kind': 'choose', 'options'}."""
    text = re.sub(r"[\x00-\x1f\ud800-\udfff]+", " ", text).strip().strip('"')
    if not text:
        raise Plain("Paste a link or type a song name.")
    if len(text) > 1000:
        raise Plain("That is too long. Paste one link or type one song name.")
    vid = youtube_id(text)
    if vid:
        return {"kind": "youtube", "id": vid}
    if "open.spotify.com" in text or text.startswith("spotify:"):
        if text.startswith("spotify:"):
            text = "https://open.spotify.com/" + "/".join(text.split(":")[1:3])
        if "/track/" not in text:
            raise Plain("That Spotify link is not a single song. Open the song and copy its link.")
        # Only the public title is used. Audio comes from the YouTube upload the user picks.
        d = get_json("https://open.spotify.com/oembed?url=" + urllib.parse.quote(text, safe=""))
        return {"kind": "choose", "query": d["title"], "options": search(d["title"]), "from": "spotify"}
    if re.match(r"^https?://", text):
        raise Plain("Use a YouTube link, a Spotify song link, a song name, or drop in an audio file.")
    p = Path(text)
    if re.match(r"^[A-Za-z]:\\", text) and p.is_file():
        return {"kind": "file", "path": str(p)}
    return {"kind": "choose", "query": text, "options": search(text), "from": "search"}


def to_wav(src, dst):
    p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ar", "44100", "-ac", "2", str(dst)],
                       capture_output=True)
    if p.returncode:
        raise Plain("That file has no audio I can read.")


def check(wav):
    """Seconds of sound in a converted recording. Refuses what cannot be a song, before minutes are spent on it."""
    import soundfile as sf
    with sf.SoundFile(str(wav)) as f:
        long = f.frames / f.samplerate
        if long > 901:
            raise Plain("That recording is longer than 15 minutes. Cut out the song you want first.")
        if long < 1:
            raise Plain("That recording is less than a second long.")
        if not any(abs(b).max() > 1e-3 for b in f.blocks(f.samplerate, dtype="float32")):
            raise Plain("That recording is silent.")
    return long


def fetch(vid, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    info = json.loads(ytdlp("-j", "--skip-download", f"https://www.youtube.com/watch?v={vid}"))
    if (info.get("duration") or 0) > 900:
        raise Plain("That video is longer than 15 minutes. Pick a single song.")
    wav = folder / "song.wav"
    if not wav.exists():
        ytdlp("-q", "--no-progress", "-f", "ba[ext=m4a]/ba", "-o", str(folder / "source.%(ext)s"),
              f"https://www.youtube.com/watch?v={vid}")
        src = next(p for p in folder.glob("source.*") if p.suffix != ".part")
        half = folder / "half.wav"
        to_wav(src, half)
        check(half)
        half.replace(wav)                            # a cut-off conversion must not pass for a whole song
        src.unlink()
    title, artist = split_title(info.get("track") or info.get("title"), info.get("artist") or info.get("channel"))
    if info.get("track"):
        title, artist = NOISE.sub("", info["track"]).strip(), (info.get("artist") or artist).split(",")[0]
    return {"title": title, "artist": artist, "duration": info.get("duration"), "youtube": vid,
            "video_title": info.get("title")}
