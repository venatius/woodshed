"""Split a song into vocals, drums, bass, guitar, piano and other."""
from __future__ import annotations
import json
import sys
import time
from pathlib import Path

import numpy as np

from .config import MODELS

STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")


def on_graphics_chip(audio, out, progress):
    import soundfile as sf
    from . import roformer_ov as R
    y, sr = sf.read(str(audio), dtype="float32", always_2d=True)
    assert sr == 44100
    y = (y if y.shape[1] == 2 else np.repeat(y[:, :1], 2, 1)).T
    for s, x in R.separate(y, "GPU", progress=progress).items():
        sf.write(str(out / f"{s}.wav"), x.T, sr, subtype="PCM_16" if np.abs(x).max() < 1 else "FLOAT")


def on_processor(audio, out):
    """Older, weaker model for computers where the graphics chip cannot be used."""
    from audio_separator.separator import Separator
    sep = Separator(output_dir=str(out), model_file_dir=str(MODELS / "separation"), output_format="WAV",
                    normalization_threshold=1.0, log_level=30)
    sep.load_model(model_filename="htdemucs_6s.yaml")
    sep.separate(str(audio), {s.capitalize(): s for s in STEMS})


def separate(audio: Path, out: Path, progress=None):
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("heard2-*.npz"):               # what was heard in an earlier split no longer applies
        f.unlink()
    t = time.time()
    try:
        on_graphics_chip(audio, out, progress)
        how = "graphics chip"
    except Exception as e:
        print(f"graphics chip not usable ({e}); using the processor", file=sys.stderr)
        on_processor(audio, out)
        how = "processor"
    return {"how": how, "seconds": round(time.time() - t)}


if __name__ == "__main__":                       # python -m engine.separate song.wav stems/ progress.json
    from .pipeline import jsave
    prog = Path(sys.argv[3])
    r = separate(Path(sys.argv[1]), Path(sys.argv[2]),
                 lambda i, n, s: jsave(prog, {"done": i, "of": n, "left": round(s / i * (n - i))}))
    jsave(prog, r)
