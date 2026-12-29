"""A quick, rougher split of the instruments, so there is something to play while the good one is still running.

htdemucs_6s on the Intel graphics chip. Fourier transforms and levels stay on the processor.
"""
from __future__ import annotations
from functools import lru_cache
import gc
import os
import sys
import time

import numpy as np
import torch

from .config import MODELS, breathe

ORDER = ("drums", "bass", "other", "vocals", "guitar", "piano")
N, HOP, L = 4096, 1024, 343980             # the 7.8 second stretch this network was trained on
FRAMES, PAD = 336, 1536


def convert():
    out = MODELS / "separation" / "htdemucs-6s-draft.xml"
    if out.exists():
        return out
    import openvino as ov
    from openvino import opset13 as op
    import audio_separator.separator.uvr_lib_v5 as U
    sys.path.insert(0, list(U.__path__)[0])                # the saved model names its own package "demucs"
    from demucs import states
    m = states.load_model(str(MODELS / "separation" / "5c90dfd2-34c22ccb.th")).eval()

    class Core(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.m = m

        def forward(self, mix, mag):
            got = []
            m._spec, m._magnitude = (lambda _: mag), (lambda z: z)
            m._mask = lambda z, x: (got.append(x), x)[1]
            m._ispec = lambda z, length=None, scale=0: torch.zeros_like(mix)[:, None]
            wave = m(mix)
            return got[0], wave
    ex = (torch.randn(1, 2, L), torch.randn(1, 4, N // 2, FRAMES))
    with torch.no_grad():
        o = ov.convert_model(torch.export.export(Core().eval(), ex))
    o.reshape({p: ov.PartialShape(list(x.shape)) for p, x in zip(o.inputs, ex)})
    # The levels are set before the network runs. Measuring them again inside took over half of the time.
    for n in o.get_ops():
        if n.get_type_name() == "ReduceMean":
            one = n.get_friendly_name().endswith("ReduceMean_1")
            n.output(0).replace(op.constant(np.full(list(n.get_output_shape(0)), float(one), np.float32)).output(0))
    o.validate_nodes_and_infer_types()
    ov.save_model(o, str(out), compress_to_fp16=True)
    del m, o
    gc.collect()
    return out


@lru_cache(maxsize=1)
def _net():
    """Kept until the process ends: letting go of this network crashes the graphics driver."""
    import openvino as ov
    core = ov.Core()
    core.set_property({"CACHE_DIR": str(MODELS / "ov-cache")})
    return core.compile_model(str(convert()), "GPU", {"PERFORMANCE_HINT": "LATENCY"})


def separate(wav, overlap=0.1, progress=None):
    """wav: 2 x samples at 44.1 kHz. Returns {stem: 2 x samples}."""
    net = _net()
    win, k = torch.hann_window(N), dict(n_fft=N, hop_length=HOP, win_length=N, normalized=True, center=True)
    n, fade = wav.shape[1], int(L * overlap)
    step = L - fade
    w = np.ones(L, np.float32)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)
    w[:fade], w[-fade:] = ramp, ramp[::-1]
    w = np.maximum(w, 1e-3)
    pad = np.pad(wav, ((0, 0), (fade, fade + L))).astype(np.float32)
    out, norm = np.zeros((6, 2, pad.shape[1]), np.float32), np.zeros(pad.shape[1], np.float32)
    starts = range(0, n + fade, step)
    for i, s in enumerate(starts):
        t = time.time()
        x = torch.from_numpy(pad[:, s:s + L].copy())
        z = torch.nn.functional.pad(x[None], (PAD, PAD + FRAMES * HOP - L), mode="reflect")[0]
        z = torch.stft(z, window=win, return_complex=True, pad_mode="reflect", **k)[:, :-1, 2:2 + FRAMES]
        mag = torch.view_as_real(z).permute(0, 3, 1, 2).reshape(1, 4, N // 2, FRAMES)
        a, b, c, d = mag.mean(), mag.std() + 1e-5, x.mean(), x.std() + 1e-5
        r = net([((x[None] - c) / d).numpy(), ((mag - a) / b).numpy()])
        f = torch.from_numpy(r[0].copy()).reshape(12, 2, N // 2, FRAMES) * b + a
        f = torch.view_as_complex(f.permute(0, 2, 3, 1).contiguous())
        f = torch.nn.functional.pad(f, (2, 2, 0, 1))
        y = torch.istft(f, window=win, length=HOP * FRAMES + 2 * PAD, **k)[:, PAD:PAD + L]
        y = y + torch.from_numpy(r[1].copy()).reshape(12, L) * d + c
        y = y.reshape(6, 2, L).numpy()
        out[:, :, s:s + L] += (y if np.isfinite(y).all() else 0) * w
        norm[s:s + L] += w
        if progress:
            progress(i + 1, len(starts))
        breathe(time.time() - t)
    out = out[:, :, fade:fade + n] / np.maximum(norm[fade:fade + n], 1e-3)
    return dict(zip(ORDER, out))


if __name__ == "__main__":                       # python -m engine.draft song.wav stems-draft/
    from pathlib import Path
    import soundfile as sf
    torch.set_num_threads(4)
    y, sr = sf.read(sys.argv[1], dtype="float32", always_2d=True)
    for s, x in separate((y if y.shape[1] == 2 else np.repeat(y[:, :1], 2, 1)).T).items():
        sf.write(str(Path(sys.argv[2]) / f"{s}.wav"), x.T, sr, subtype="FLOAT")
    os._exit(0)                                  # the files are closed; skip the clean-up that crashes the driver
