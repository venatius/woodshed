"""Bends, slides, hammer-ons, vibrato and palm mutes, heard in the guitar stem. These are suggestions."""
from __future__ import annotations
import numpy as np

SR, HOP, BPS = 22050, 256, 5            # five bins per semitone
FMIN_MIDI, SEMIS = 36, 60


class Ear:
    def __init__(self, y, sr, cents=0.0):
        import librosa
        if sr != SR:
            y = librosa.resample(y, orig_sr=sr, target_sr=SR)
        self.C = np.abs(librosa.cqt(y, sr=SR, hop_length=HOP, fmin=librosa.midi_to_hz(FMIN_MIDI + cents / 100),
                                    n_bins=SEMIS * BPS, bins_per_octave=12 * BPS)).astype(np.float32)
        S = np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP)).astype(np.float32)
        d = np.maximum(0, np.diff(np.log1p(20 * S), axis=1, prepend=0))
        self.flux = d[40:].mean(0)
        self.flux_ref = np.percentile(self.flux, 95) + 1e-6
        self.rms = librosa.feature.rms(S=S, frame_length=1024, hop_length=HOP)[0]
        self.cent = librosa.feature.spectral_centroid(S=S, sr=SR)[0]

    def f(self, t):
        return int(np.clip(round(t * SR / HOP), 0, self.C.shape[1] - 1))

    def attack(self, t):
        i = self.f(t)
        return float(self.flux[max(0, i - 3):i + 5].max() / self.flux_ref)

    def contour(self, lo, hi, t0, t1):
        """Strongest pitch between lo and hi (MIDI) over time."""
        a, b = int((lo - FMIN_MIDI) * BPS), int((hi - FMIN_MIDI) * BPS) + 1
        a, b = max(0, a), min(self.C.shape[0], b)
        X = self.C[a:b, self.f(t0):self.f(t1) + 1]
        if X.size == 0 or X.shape[0] < 3:
            return np.zeros(0)
        k = X.argmax(0)
        w = np.clip(k[None] + np.array([-1, 0, 1])[:, None], 0, X.shape[0] - 1)
        v = np.take_along_axis(X, w, 0) + 1e-9
        return FMIN_MIDI + (a + (w * v).sum(0) / v.sum(0)) / BPS


def tag(notes, ear):
    """Adds 'tech' (and 'bend' in semitones). Merges a bent note that was heard as two notes."""
    notes = sorted(notes, key=lambda n: (n["t"], n["midi"]))
    dt = HOP / SR
    gone = set()
    for i, a in enumerate(notes):
        if i in gone:
            continue
        crowd = [n for n in notes if n is not a and abs(n["midi"] - a["midi"]) <= 3
                 and n["t"] < a["t"] + a["d"] - 0.05 and n["t"] + n["d"] > a["t"] + 0.05]
        for j in range(i + 1, min(i + 6, len(notes))):
            b = notes[j]
            step = b["midi"] - a["midi"]
            gap = b["t"] - (a["t"] + a["d"])
            if not 0 < abs(step) <= 12 or gap > 0.06 or b["t"] - a["t"] < 0.05 or j in gone:
                continue
            if any(k["t"] == b["t"] for k in notes[j + 1:j + 2]) or gap < -0.12:
                continue                       # part of a chord, or the first note kept ringing
            hit = ear.attack(b["t"])
            if hit > 0.55:
                break
            lo, hi = min(a["midi"], b["midi"]), max(a["midi"], b["midi"])
            c = ear.contour(lo - 0.6, hi + 0.6, b["t"] - 0.14, b["t"] + 0.14)
            mid = float(np.sum((c > lo + 0.3) & (c < hi - 0.3))) * dt if len(c) else 0
            if step in (1, 2, 3) and mid > 0.045 and a["d"] < 0.6:
                a["tech"], a["bend"] = "bend", step
                a["d"] = round(b["t"] + b["d"] - a["t"], 4)
                gone.add(j)
            elif abs(step) >= 2 and mid > 0.03:
                b["tech"] = "slide"
            elif abs(step) <= 5:
                b["tech"] = "hammer" if step > 0 else "pull"
            break
        if "tech" not in a and not crowd and a["d"] > 0.3:
            c = ear.contour(a["midi"] - 0.7, a["midi"] + 2.5, a["t"] + 0.04, a["t"] + min(a["d"], 1.2))
            if len(c) > 20:
                n = len(c) // 4
                rise = np.median(c[-2 * n:-n]) - np.median(c[:max(3, n // 2)])
                x = c - np.convolve(np.pad(c, 8, "edge"), np.ones(17) / 17, "valid")[:len(c)]
                zc = np.sum(np.diff(np.sign(x)) != 0) / (2 * len(c) * dt)
                if 0.75 < rise < 2.4 and c[0] < a["midi"] + 0.5:
                    a["tech"], a["bend"] = "bend", int(round(rise))
                elif 0.12 < x.std() < 0.6 and 3.5 < zc < 8.5:
                    a["tech"] = "vibrato"
    out = [n for k, n in enumerate(notes) if k not in gone]
    for n in out:
        if "tech" not in n and n["midi"] < 57 and n["d"] < 0.3:
            i = ear.f(n["t"])
            pk = ear.rms[i:i + 6].max(initial=1e-6)
            tail = ear.rms[min(i + 11, len(ear.rms) - 1)]
            if tail < 0.22 * pk and ear.cent[i:i + 8].mean() < 1300:
                n["tech"] = "mute"
    return out
