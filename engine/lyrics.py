"""Synced lyrics from LRCLIB, matched to this recording; speech recognition when none exist."""
from __future__ import annotations
import difflib
import re
import urllib.parse

import numpy as np

from .config import MODELS
from .ingest import get_json

API = "https://lrclib.net/api"


def _norm(s):
    return re.sub(r"[^\w ]", "", (s or "").lower()).strip()


def find(title, artist, duration):
    q = urllib.parse.urlencode({"track_name": title, "artist_name": artist})
    rows = get_json(f"{API}/search?{q}") or []
    if not rows:
        rows = get_json(f"{API}/search?{urllib.parse.urlencode({'q': f'{title} {artist}'})}") or []
    best = None
    for r in rows:
        if r.get("instrumental") or not (r.get("syncedLyrics") or r.get("plainLyrics")):
            continue
        who, them = _norm(artist), _norm(r["artistName"])
        if who and who not in them and them not in who and difflib.SequenceMatcher(None, who, them).ratio() < 0.6:
            continue                             # same title, different band
        s = 2 * difflib.SequenceMatcher(None, _norm(title), _norm(r["trackName"])).ratio()
        s += difflib.SequenceMatcher(None, _norm(artist), _norm(r["artistName"])).ratio()
        s -= min(3, abs((r.get("duration") or 0) - duration) / 4)
        s += 1.5 * bool(r.get("syncedLyrics")) + 0.4 * bool(r.get("hasWordSync"))
        if best is None or s > best[0]:
            best = (s, r)
    if not best or best[0] < 1.8:
        return None
    r = best[1]
    if r.get("hasWordSync"):
        r = get_json(f"{API}/get/{r['id']}")
    return r


def _lines(rec):
    lf = rec.get("lyricsfile")
    if rec.get("hasWordSync") and lf:
        import yaml
        d = yaml.safe_load(lf) if isinstance(lf, str) else lf
        out = []
        for l in d.get("lines", []):
            ws = [{"w": w["text"].strip(), "t": w["start_ms"] / 1000} for w in l.get("words") or [] if w["text"].strip()]
            out.append({"t": l["start_ms"] / 1000, "end": (l.get("end_ms") or 0) / 1000 or None,
                        "text": l["text"].strip(), "words": ws})
        if out:
            return out
    out = []
    for raw in (rec.get("syncedLyrics") or "").splitlines():
        tags = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
        text = re.sub(r"\[[^\]]*\]|<[^>]*>", "", raw).strip()
        out += [{"t": int(m) * 60 + float(s), "end": None, "text": text, "words": []} for m, s in tags]
    return sorted(out, key=lambda l: l["t"])


def voice_activity(vox, sr, hop=0.02):
    n = int(sr * hop)
    e = np.sqrt(np.mean(vox[:len(vox) // n * n].reshape(-1, n) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(e / (np.percentile(e, 98) + 1e-9) + 1e-6)
    return np.clip((db + 32) / 20, 0, 1)


def best_offset(lines, act, hop=0.02, span=25.0):
    """Shift that puts line starts on the moments the singer comes in."""
    ts = np.array([l["t"] for l in lines if l["text"]])
    if len(ts) < 3:
        return 0.0, 0.0
    w = int(0.6 / hop)
    c = np.concatenate([[0], np.cumsum(act)])
    k = np.arange(len(act))
    aft = (c[np.minimum(k + w, len(act))] - c[k]) / w
    bef = (c[k] - c[np.maximum(k - w // 2, 0)]) / (w // 2)
    rise = aft - 0.8 * bef
    best = (-9, 0.0)
    zero = -9
    for off in np.arange(-span, span, hop):
        i = ((ts + off) / hop).astype(int)
        ok = (i >= 0) & (i < len(rise))
        if ok.mean() < 0.9:
            continue
        s = float(rise[i[ok]].mean()) - 0.002 * abs(off)
        if abs(off) < hop:
            zero = s
        if s > best[0]:
            best = (s, float(off))
    return best[1], best[0] - zero


def hear(vox16):
    from faster_whisper import WhisperModel
    m = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=10, download_root=str(MODELS / "whisper"))
    segs, _ = m.transcribe(vox16, word_timestamps=True, vad_filter=True, condition_on_previous_text=False)
    return [[{"w": w.word.strip(), "t": round(w.start, 3), "e": round(w.end, 3), "p": w.probability} for w in s.words or []]
            for s in segs]


def spread(line, end):
    """Give words even times by syllable when nothing better is known."""
    ws = line["text"].split()
    syl = [max(1, len(re.findall(r"[aeiouy]+", w.lower()))) for w in ws]
    end = min(end, line["t"] + 0.32 * sum(syl) + 0.6)
    t, tot = line["t"], sum(syl) or 1
    out = []
    for w, s in zip(ws, syl):
        out.append({"w": w, "t": round(t, 3)})
        t += (end - line["t"]) * s / tot
    return out


def attach_words(lines, heard):
    """Copy heard word times onto the known text, line by line."""
    flat = [w for seg in heard for w in seg]
    for i, l in enumerate(lines):
        if not l["text"]:
            continue
        nxt = lines[i + 1]["t"] if i + 1 < len(lines) else l["t"] + 6
        base = spread(l, nxt)
        near = [w for w in flat if l["t"] - 0.7 <= w["t"] < nxt + 0.3]
        a, b = [_norm(w["w"]) for w in base], [_norm(w["w"]) for w in near]
        hit = {}
        for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
            for k in range(m.size):
                hit[m.a + k] = near[m.b + k]["t"]
        if hit:
            keys = sorted(hit)
            for j, w in enumerate(base):
                if j in hit:
                    w["t"] = hit[j]
                else:
                    lo = max((k for k in keys if k < j), default=None)
                    hi = min((k for k in keys if k > j), default=None)
                    if lo is not None and hi is not None:
                        w["t"] = round(hit[lo] + (hit[hi] - hit[lo]) * (j - lo) / (hi - lo), 3)
                    elif lo is not None:
                        w["t"] = round(hit[lo] + 0.28 * (j - lo), 3)
                    else:
                        w["t"] = round(max(l["t"] - 0.5, hit[hi] - 0.28 * (hi - j)), 3)
        l["words"] = base
    return lines


def is_silent(stem, mix, db=-30.0):
    """True when a separated instrument is only leakage: far quieter than the whole recording."""
    lvl = lambda y: np.percentile(np.sqrt(np.mean(y[:len(y) // 2048 * 2048].reshape(-1, 2048) ** 2, axis=1)), 95) + 1e-9
    return 20 * np.log10(lvl(stem) / lvl(mix)) < db


def build(title, artist, duration, vox, sr, listen=True, mix=None):
    import librosa
    if mix is not None and is_silent(vox, mix):
        return [], {"from": "none", "words": "none", "note": "No vocals found."}
    lines, note = [], ""
    try:
        rec = find(title, artist, duration)
        lines = _lines(rec) if rec else []
    except Exception as e:                       # offline, service down or an odd record: fall back to listening
        note = f"Lyrics lookup failed ({e.__class__.__name__})."
    v16 = lambda: librosa.resample(vox, orig_sr=sr, target_sr=16000)
    act = voice_activity(vox, sr)
    if [l for l in lines if l["text"]]:
        off, gain = best_offset(lines, act)
        if gain < 0.06:
            off = 0.0
        for l in lines:
            l["t"] = max(0.0, l["t"] + off)
            l["end"] = l["end"] + off if l["end"] else None
            for w in l["words"]:
                w["t"] = max(0.0, w["t"] + off)
        words = "exact"
        if not any(l["words"] for l in lines):
            words = "estimated"
            if listen:
                attach_words(lines, hear(v16()))
                words = "heard"
            else:
                for i, l in enumerate(lines):
                    l["words"] = spread(l, lines[i + 1]["t"] if i + 1 < len(lines) else l["t"] + 5)
        src = {"from": "LRCLIB", "words": words, "offset": round(off, 2)}
    else:
        if not listen or act.mean() < 0.05:
            return [], {"from": "none", "words": "none", "note": note or "No vocals found."}
        lines = [{"t": s[0]["t"], "end": s[-1]["e"], "text": " ".join(w["w"] for w in s),
                  "words": [{"w": w["w"], "t": w["t"]} for w in s]} for s in hear(v16()) if s]
        src = {"from": "heard", "words": "heard", "offset": 0, "note": note}
    out = []
    for i, l in enumerate(lines):
        if not l["text"]:
            continue
        nxt = lines[i + 1]["t"] if i + 1 < len(lines) else duration
        lw = l["words"][-1]["t"] if l["words"] else l["t"]
        end = min(l["end"] or max(lw + 0.8, l["t"] + 1), nxt)
        out.append({"start": round(l["t"], 3), "end": round(max(end, l["t"] + 0.3), 3), "text": l["text"],
                    "words": [{"w": w["w"], "t": round(w["t"], 3)} for w in l["words"]]})
    return out, src
