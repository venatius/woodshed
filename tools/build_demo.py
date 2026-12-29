"""The online demo: a folder of plain files that plays a few recordings in the real player, with no server.
python tools/build_demo.py            writes <project>/demo, which is published from this project's gh-pages branch
Only GuitarSet recordings (CC BY 4.0) go in, never a song from the library. Working files are kept in <data>/bench/demo.
"""
import html
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
import soundfile as sf
from engine import config
MINE = config.DATA
config.DATA = config.BENCH / "demo"                 # so nothing learned from the owner's own songs is used
config.LIBRARY = config.DATA / "library"
from engine import pipeline as P
from engine import shapes

OUT = ROOT / "demo"
# GuitarSet name, name in the demo, title. The style is GuitarSet's own; the app shows the key it heard.
SONGS = [("05_Funk1-97-C", "funk-c", "Funk"), ("04_SS2-88-F", "songwriter-f-minor", "Singer-songwriter"),
         ("05_BN2-131-B", "bossa-b-minor", "Bossa nova"), ("04_Rock1-130-A", "rock-a-major", "Rock")]
SITE = "https://venatius.github.io/woodshed/"
START = {"tuning": "Standard", "capo": 0}           # how GuitarSet was played
FLAG = "<script>window.WOODSHED_DEMO=true</script>\n"
README = """# Woodshed demo

**[Open the demo](https://venatius.github.io/woodshed/)**

Woodshed listens to a song and writes one playable guitar part, with tab, chords, strumming and picking in time with the music. This is a demo: it plays {n} recordings that Woodshed has already listened to, in the real player. Adding your own songs needs the [full version](https://github.com/venatius/woodshed), which runs on a computer.

These files are made by a build step, so changes made here by hand are replaced by the next build.

## Recordings

They come from [GuitarSet](https://guitarset.weebly.com/) by Xi, Bittner, Pauwels, Ye and Bello, used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

{songs}

Changes made: each player's chords and solo were mixed together, cut to the same length, and passed through Woodshed's instrument separation. The tab was worked out by Woodshed and has mistakes.

## Other licences

The Instrument Sans font (OFL), Lucide icons (ISC) and Signalsmith Stretch (MIT) are in `licenses/`. There is no licence for reusing the rest of the code.
"""


def no_draft(song):
    raise RuntimeError("not needed here")


def listened(name):
    """The recording after the app's own pipeline. Reuses the benchmark's copy when there is one."""
    d, had = config.LIBRARY / name, config.BENCH / "app" / name
    if not (d / "cache" / "form.json").exists() or not (d / "stems" / "guitar.wav").exists():
        d.mkdir(parents=True, exist_ok=True)
        if (had / "cache" / "form.json").exists():
            shutil.copytree(had / "cache", d / "cache", dirs_exist_ok=True)
            shutil.copytree(had / "stems", d / "stems", dirs_exist_ok=True)
            shutil.copy2(had / "meta.json", d / "meta.json")
        else:                                       # slow: the whole pipeline on the graphics chip
            ys = [sf.read(str(config.BENCH / "guitarset" / "mic" / f"{name}_{p}_mic.wav"), dtype="float32", always_2d=True) for p in ("comp", "solo")]
            n = min(len(y) for y, _ in ys)
            y = sum(y[:n].mean(1) for y, _ in ys)
            sf.write(str(d / "song.wav"), np.stack([y, y], 1) * (0.9 / np.abs(y).max()), ys[0][1], subtype="PCM_16")
            P.jsave(d / "meta.json", {"title": "", "artist": "", "duration": n / ys[0][1]})
            P.draft_split = no_draft
            P.analyse(name)
    return d


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf8", newline="\n")


def pack(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False)


def song(name, sid, title, added):
    d = listened(name)
    first = P.build(name, {})
    setups = [{"tuning": s["tuning"], "capo": s["capo"]} for s in first["setups"]]
    if START not in setups:
        setups.append(START)
    known = {}
    for k, s in enumerate(setups):
        for sub in (3, 4):
            S = P.build(name, {"setup": s, "sub": sub})
            assert not S["lyrics"] and not S["youtube"] and not S["video"], "a GuitarSet recording has no words or video"
            S.update(id=sid, title=title, artist="GuitarSet recording", draft=False, tunings={t: config.TUNINGS[t] for t in config.TUNINGS if t in {q["tuning"] for q in setups}})
            put(OUT / "data" / sid / f"{k}-{sub}.json", pack(S))
            if s == START and sub == first["sub"]:
                mine = S
        for label in {c["label"] for c in S["chords"] if c["name"]}:
            v = shapes.voicings(*shapes.parse(label), tuple(config.TUNINGS[s["tuning"]]), s["capo"], 6)
            known[f"{s['tuning']}|{s['capo']}|{label}"] = [shapes.shape_info(x, s["capo"]) for x in v]
    put(OUT / "data" / sid / "shapes.json", pack(known))
    # Only the guitar: nothing else is in these recordings. Opus is a quarter of the size; FLAC is for browsers without it.
    y, sr = sf.read(str(d / "stems" / "guitar.wav"), dtype="float32", always_2d=True)
    a = OUT / "audio" / sid
    a.mkdir(parents=True, exist_ok=True)
    sf.write(str(a / "guitar.flac"), y.mean(1), sr, subtype="PCM_16")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a / "guitar.flac"), "-map_metadata", "-1", "-c:a", "libopus", "-b:a", "96k", str(a / "guitar.ogg")], check=True)
    heard = [c for c in mine["bar_conf"] if c is not None]
    return {"id": sid, "title": title, "artist": mine["artist"], "duration": mine["duration"], "youtube": None, "added": added, "status": {"state": "ready"},
            "ready": True, "draft": False, "unsure": sum(c < 0.5 for c in heard), "check": sum(n["conf"] < 0.5 for n in mine["versions"]["main"]["full"]), "bars": len(heard), "key": mine["key"]["name"], "bpm": mine["bpm"],
            **START, "sub": first["sub"], "setups": setups}


def private():
    """What must never be in a public file: this computer, its owner, and the songs in the library."""
    words = {Path.home().name: re.I, ".woodshed": re.I, "AppData": 0, "OneDrive": re.I}
    for p in (MINE / "library").glob("*/meta.json"):
        m = P.jload(p, {})
        for t in (m.get("title"), m.get("artist"), p.parent.name, m.get("youtube")):
            if t and len(t) > 2:
                words[t] = 0
    rules = [(w, re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", f)) for w, f in words.items()]
    return rules + [("a path on a computer", re.compile(r"\b[A-Za-z]:[\\/](?!/)\w|/Users/|/home/\w")), ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.I))]


def check():
    bad = []
    rules = private()
    for p in OUT.rglob("*"):
        if not p.is_file() or ".git" in p.relative_to(OUT).parts:
            continue
        text = p.name + "\n" + p.read_bytes().decode("latin1" if p.suffix in (".flac", ".ogg", ".woff2", ".png", ".jpg") else "utf8")
        if p.suffix in (".flac", ".ogg", ".woff2", ".png", ".jpg"):         # sound and font data hold any short word by chance
            text = p.name if p.suffix not in (".flac", ".ogg") else p.name + " " + str(sf.SoundFile(str(p)).copy_metadata())
        bad += [f"{p.relative_to(OUT)}: {w} ({m.group(0)})" for w, r in rules if (m := r.search(text))]
        if p.suffix in (".html", ".js", ".css") and p.name != "demo.js" and re.search(r"""(?:src|href)=["']/|url\(["']?/|from ['"]/""", text):
            bad.append(f"{p.relative_to(OUT)}: an address that starts at the root of the site")
    return bad


def main():
    OUT.mkdir(exist_ok=True)
    for p in OUT.iterdir():                         # a Git folder kept here survives a rebuild
        if p.name != ".git":
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    shutil.copytree(ROOT / "web", OUT, dirs_exist_ok=True)
    shutil.copytree(ROOT / "licenses", OUT / "licenses")
    lib = OUT / "vendor" / "SignalsmithStretch.mjs"     # some servers send .mjs as plain text, and then nothing loads
    lib.rename(lib.with_suffix(".js"))
    js = OUT / "js" / "player.js"
    put(js, js.read_text("utf8").replace("SignalsmithStretch.mjs", "SignalsmithStretch.js"))
    page = (OUT / "index.html").read_text("utf8")
    style = '<link rel="stylesheet" href="style.css">\n'
    assert style in page, "web/index.html has changed: the demo's own style has nowhere to go"
    says = "Woodshed listens to a song and writes a playable guitar part. A demo with four recordings from GuitarSet."
    from PIL import Image
    Image.open(ROOT / "docs" / "images" / "cover.png").convert("RGB").resize((1200, 540)).save(OUT / "cover.jpg", quality=88)
    card = {"og:type": "website", "og:url": SITE, "og:title": "Woodshed: give it a recording, get tab you can play", "og:description": says,
            "og:image": SITE + "cover.jpg", "og:image:width": "1200", "og:image:height": "540", "og:image:alt": "Woodshed's cover picture"}
    meta = "".join(f'<meta property="{k}" content="{html.escape(v)}">\n' for k, v in card.items()) + '<meta name="twitter:card" content="summary_large_image">\n'
    meta += '<link rel="modulepreload" href="js/demo.js">\n<link rel="preload" href="data/songs.json" as="fetch" crossorigin>\n'
    put(OUT / "index.html", page.replace(style, style + '<link rel="stylesheet" href="demo.css">\n' + FLAG + meta)
        .replace("<title>Woodshed</title>", f'<title>Woodshed demo</title>\n<meta name="description" content="{html.escape(says)}">'))
    with ProcessPoolExecutor(4) as ex:
        rows = list(ex.map(song, *zip(*SONGS), range(len(SONGS), 0, -1)))
    put(OUT / "data" / "songs.json", pack(rows))
    put(OUT / "data" / "progress.json", pack({"corrections": {}, "bench": P.jload(MINE / "bench.json", [])[-1:], "songs": [], "suggestions": []}))
    names = "\n".join(f"- {t}: `{n}_comp` and `{n}_solo`" for n, _, t in SONGS)
    put(OUT / "README.md", README.format(n=len(SONGS), songs=names))
    put(OUT / ".nojekyll", "")
    bad = check()
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file() and ".git" not in p.relative_to(OUT).parts)
    print(f"{OUT}: {size / 1e6:.1f} MB")
    if size > 25e6:
        bad.append("over 25 MB")
    if bad:
        sys.exit("Do not publish this yet:\n" + "\n".join(bad))
    print("Nothing private found.")


if __name__ == "__main__":
    main()
