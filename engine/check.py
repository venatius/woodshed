"""The app checks its own work: does the tab explain the sound of the guitar, bar by bar?"""
from __future__ import annotations
import numpy as np

SR, HOP, LOW, N = 22050, 512, 36, 60
HARM = ((0, 1.0), (12, 0.6), (19, 0.4), (24, 0.3), (28, 0.18), (31, 0.15))


def spectrum(y, sr):
    import librosa
    if sr != SR:
        y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    C = np.abs(librosa.cqt(y, sr=SR, hop_length=HOP, fmin=librosa.midi_to_hz(LOW), n_bins=N, bins_per_octave=12))
    return C.astype(np.float32)


def predicted(notes, frames):
    P = np.zeros((N, frames), np.float32)
    for n in notes:
        a = max(0, int(n["t"] * SR / HOP))
        b = min(frames, max(a + 2, int((n["t"] + n["d"]) * SR / HOP)))
        if a >= frames:
            continue
        env = np.exp(-np.arange(b - a) * HOP / SR * 1.2)
        for h, g in HARM:
            k = n["midi"] + n.get("bend", 0) + h - LOW
            if 0 <= k < N:
                P[k, a:b] = np.maximum(P[k, a:b], g * env)
    return P


def bar_scores(notes, C, bars):
    """0 to 1 per bar. None means the guitar is silent there."""
    P = predicted(notes, C.shape[1])
    loud = np.percentile(C.sum(0), 90) + 1e-9
    out = []
    for b in bars:
        i = max(0, int(b["start"] * SR / HOP))
        j = max(i + 2, int(b["end"] * SR / HOP))
        X = C[:, i:j]
        if X.shape[1] < 2 or X.sum(0).mean() < 0.06 * loud:
            out.append(None)
            continue
        q = max(1, X.shape[1] // 8)
        f = lambda Z: np.stack([Z[:, k:k + q].mean(1) for k in range(0, Z.shape[1], q)], 1)
        x, p = f(X), f(P[:, i:j])
        x = np.where(x > 0.18 * x.max(), x, 0)
        cos = float((x * p).sum() / (np.linalg.norm(x) * np.linalg.norm(p) + 1e-9))
        out.append(round(cos, 3))
    return out


def best_per_bar(versions, C, bars):
    """Several transcriptions in, the best explained one for each bar out."""
    scores = [bar_scores(v, C, bars) for v in versions]
    pick, notes = [], []
    for k, b in enumerate(bars):
        s = [(x[k] if x[k] is not None else -1) for x in scores]
        w = int(np.argmax([v - 0.015 * (i > 0) for i, v in enumerate(s)]))
        pick.append(w)
        lo = b["start"] - 0.03 if k else -1
        hi = bars[k + 1]["start"] - 0.03 if k + 1 < len(bars) else 1e9
        notes += [n for n in versions[w] if lo <= n["t"] < hi] if s[w] >= 0 else []
    return sorted(notes, key=lambda n: (n["t"], n["midi"])), pick
