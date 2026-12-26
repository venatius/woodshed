"""Guitar notes from audio. guitar-fl beat guitar-gaps and the two averaged (tests/bench_notes.py)."""
from __future__ import annotations
from functools import lru_cache
import contextlib
import io

import numpy as np

from .config import MODELS

SR = 16000
FPS = 100


@lru_cache(maxsize=2)
def _model(name):
    from piano_transcription_inference import PianoTranscription
    with contextlib.redirect_stdout(io.StringIO()):
        return PianoTranscription("Regress_onset_offset_frame_velocity_CRNN", device="cpu",
                                  checkpoint_path=str(MODELS / "amt" / f"{name}.pth"),
                                  segment_samples=10 * SR, batch_size=4)


@lru_cache(maxsize=1)
def _quick(name):
    try:
        from .notes_ov import Net
        return Net(name)
    except Exception as e:                       # no usable graphics chip: the original way is slower, not worse
        print(f"note finding on the processor ({e})", flush=True)


def activations(y16, name="guitar-gaps"):
    net = _quick(name)
    if net:
        got = net(y16)
        if all(np.isfinite(v).all() for v in got.values()):
            return got
    with contextlib.redirect_stdout(io.StringIO()):
        r = _model(name).transcribe(np.asarray(y16, dtype=np.float32), None)
    return r["output_dict"]


def decode(act, onset=0.3, offset=0.3, frame=0.1):
    """Activations to notes, with the onset strength kept as the confidence."""
    from piano_transcription_inference.utilities import RegressionPostProcessor
    pp = RegressionPostProcessor(FPS, 88, onset_threshold=onset, offset_threshold=offset, frame_threshold=frame,
                                 pedal_offset_threshold=0.2)
    ev, _ = pp.output_dict_to_midi_events(dict(act))
    on = act["reg_onset_output"]
    out = []
    for e in ev:
        t, m = float(e["onset_time"]), int(e["midi_note"])
        k = int(round(t * FPS))
        c = float(on[max(0, k - 2):k + 3, m - 21].max()) if 0 <= m - 21 < 88 and k < len(on) else 0.3
        out.append({"t": round(t, 4), "d": round(max(0.04, float(e["offset_time"]) - t), 4), "midi": m,
                    "vel": int(e["velocity"]), "conf": round(min(1.0, c), 3)})
    return sorted(out, key=lambda n: (n["t"], n["midi"]))


def transcribe(y16, models=("guitar-fl",), onset=0.4, frame=0.1):
    acts = [activations(y16, m) for m in models]
    n = min(len(a["reg_onset_output"]) for a in acts)
    mean = {k: np.mean([a[k][:n] for a in acts], axis=0) for k in acts[0] if hasattr(acts[0][k], "shape")}
    return decode(mean, onset=onset, frame=frame), mean
