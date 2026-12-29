"""How well does it hear one guitar inside a full band? Real GuitarSet playing (players 04 and 05, right notes known) is
mixed with the drums, bass, singing and other parts of songs in the library, split again, and written down.
The band plays another song in another key, so this is harder than real music in one way and easier in another.
python tests/bench_band.py [overlap ...]      splits once for each overlap between chunks, then scores each one
The mix and the splits stay in <data>/bench/band. Delete that folder to start again.
"""
import json
import sys
import time
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]
import numpy as np
import soundfile as sf
from bench_fretting import load
from bench_speed import matches
from engine import config

# The notes written for this one start 0.4 s before the sound (the dataset's mistake), so it cannot be scored.
BAD = {"04_BN3-154-E_comp"}
HOME, SECONDS, SR = config.BENCH / "band", 20, 44100


def picks():
    from bench_full import SET
    names = sorted(p.stem[:-4] for p in (config.BENCH / "guitarset" / "mic").glob("0[45]_*_mic.wav"))
    names = [n for n in names if n not in SET]        # the other benchmarks' recordings are left out
    return names[::len(names) // 12][:12]


def mix():
    """One long file: every recording for 20 seconds, over a band 'as loud as on a record'."""
    import librosa
    HOME.mkdir(parents=True, exist_ok=True)
    if (HOME / "ref.json").exists():
        return json.loads((HOME / "ref.json").read_text())
    songs = [d / "stems" for d in sorted(config.LIBRARY.iterdir()) if (d / "stems" / "drums.wav").exists()]
    ref, whole, clean = [], [], []
    for k, name in enumerate(picks()):
        g, _ = librosa.load(config.BENCH / "guitarset" / "mic" / f"{name}_mic.wav", sr=SR, duration=SECONDS)
        g = np.pad(g, (0, SECONDS * SR - len(g)))
        g *= 0.08 / np.sqrt(np.mean(g ** 2))
        src, at = songs[k % len(songs)], 60 + 7 * k
        band = np.zeros((SECONDS * SR, 2), "float32")
        for s, loud in (("drums", .08), ("bass", .07), ("vocals", .08), ("other", .03)):
            y, _ = sf.read(str(src / f"{s}.wav"), start=at * SR, frames=SECONDS * SR, dtype="float32", always_2d=True)
            y = np.pad(y, ((0, SECONDS * SR - len(y)), (0, 0)))
            band += y * min(4, loud / (np.sqrt(np.mean(y ** 2)) + 1e-4))
        whole.append(band + g[:, None])
        clean.append(g)
        ref += [{"t": n["t"] + k * SECONDS, "d": n["d"], "midi": n["midi"], "k": k, "solo": "solo" in name} for n in load(name)[0] if n["t"] < SECONDS - .1]
    y = np.concatenate(whole)
    sf.write(str(HOME / "mix.wav"), y * (0.95 / np.abs(y).max()), SR, subtype="PCM_16")
    sf.write(str(HOME / "clean.wav"), np.concatenate(clean), SR, subtype="PCM_16")
    (HOME / "ref.json").write_text(json.dumps(ref))
    return ref


def score(wav, ref):
    import librosa
    from engine import notes as N
    y, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    y = y.mean(1)
    y = y / (np.percentile(np.abs(y), 99.9) + 1e-6) * 0.7
    est = N.decode(N.activations(librosa.resample(y, orig_sr=sr, target_sr=16000), "guitar-fl"), onset=0.4)
    est = [n for n in est if 36 <= n["midi"] <= 88]
    skip = {k for k, n in enumerate(picks()) if n in BAD}
    ref = [r for r in ref if r["k"] not in skip]
    est = [n for n in est if int(n["t"] // SECONDS) not in skip]
    f = []
    for k in set(range(12)) - skip:
        a, b = [r for r in ref if r["k"] == k], [n for n in est if k * SECONDS <= n["t"] < (k + 1) * SECONDS]
        f.append(2 * len(matches(a, b)) / max(1, len(a) + len(b)))
    m = len(matches(ref, est))
    return "right notes F1 %.3f (precision %.3f, recall %.3f), average of the recordings %.3f, worst %.2f" % (
        2 * m / (len(ref) + len(est)), m / len(est), m / len(ref), np.mean(f), min(f))


def main(overlaps):
    from engine import roformer_ov as R
    ref = mix()
    print("guitar alone:  ", score(HOME / "clean.wav", ref), flush=True)
    y = sf.read(str(HOME / "mix.wav"), dtype="float32")[0].T
    for o in overlaps:
        out = HOME / f"guitar-{o}.wav"
        t, made = time.time(), out.exists()
        if not made:
            sf.write(str(out), R.separate(y, overlap=float(o))["guitar"].T, SR, subtype="FLOAT")
        print(f"overlap {o}: {score(out, ref)}" + ("" if made else f", split in {time.time() - t:.0f}s of {y.shape[1] / SR:.0f}s"), flush=True)
        if float(o) != .25 and (HOME / "guitar-0.25.wav").exists():
            a, b = (sf.read(str(p), dtype="float32")[0] for p in (HOME / "guitar-0.25.wav", out))
            print("   against 0.25: %.1f dB alike" % (10 * np.log10((a ** 2).sum() / (((a - b) ** 2).sum() + 1e-12))))


if __name__ == "__main__":
    main(sys.argv[1:] or ["0.25"])
