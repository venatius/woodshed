"""BS-Roformer-SW on the Intel graphics chip through OpenVINO.

Only the network runs there. The Fourier transforms stay in PyTorch on the processor.
"""
from __future__ import annotations
import gc
import time
from pathlib import Path

import numpy as np
import torch
import yaml

from .config import MODELS, breathe

CKPT = MODELS / "separation" / "BS-Roformer-SW.ckpt"
ORDER = ("bass", "drums", "other", "vocals", "guitar", "piano")


def _config():
    class L(yaml.SafeLoader):
        pass
    L.add_constructor("tag:yaml.org,2002:python/tuple", lambda l, n: tuple(l.construct_sequence(n)))
    return yaml.load(CKPT.with_suffix(".yaml").read_text(), L)


class Core(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, x):                                  # batch, time, freq * channels * 2
        m = self.m
        x = m.band_split(x)
        for t_, f_ in m.layers:
            b, t, f, d = x.shape
            x = x.permute(0, 2, 1, 3).reshape(-1, t, d)
            x = t_(x).reshape(b, f, t, d).permute(0, 2, 1, 3).reshape(-1, f, d)
            x = f_(x).reshape(b, t, f, d)
        x = m.final_norm(x)
        return torch.stack([e(x) for e in m.mask_estimators], 1)


def frames(chunk, hop):
    return chunk // hop + 1


def convert(chunk):
    out = MODELS / "separation" / f"bsr-sw-{chunk}.xml"
    if out.exists():
        return out
    import openvino as ov
    from audio_separator.separator.uvr_lib_v5.roformer.bs_roformer import BSRoformer
    c = _config()["model"]
    keys = BSRoformer.__init__.__wrapped__.__code__.co_varnames if hasattr(BSRoformer.__init__, "__wrapped__") else BSRoformer.__init__.__code__.co_varnames
    m = BSRoformer(**{k: v for k, v in c.items() if k in keys}).eval()
    sd = torch.load(CKPT, map_location="cpu", weights_only=True, mmap=True)
    m.load_state_dict(sd.get("state", sd) if isinstance(sd, dict) else sd)
    ex = torch.zeros(1, frames(chunk, c.get("stft_hop_length", 512)), 1025 * 4)
    with torch.no_grad():
        o = ov.convert_model(torch.export.export(Core(m).eval(), (ex,)))
    ov.save_model(o, str(out), compress_to_fp16=True)
    del m, sd, o
    gc.collect()
    return out


class Runner:
    def __init__(self, chunk, device="GPU"):
        import openvino as ov
        self.hop = _config()["model"].get("stft_hop_length", 512)
        self.chunk, core = chunk, ov.Core()
        core.set_property({"CACHE_DIR": str(MODELS / "ov-cache")})
        self.net = core.compile_model(str(convert(chunk)), device, {"PERFORMANCE_HINT": "LATENCY"})
        self.win = torch.hann_window(2048)

    def __call__(self, x):
        """The graphics chip works in half precision, and a rare passage overflows it into invalid numbers.
        A trace of noise or a lower level avoids that, so try again rather than write silence or garbage."""
        rng = np.random.default_rng(0)
        for gain, noise in ((1.0, 0.0), (1.0, 1e-4), (0.5, 1e-4), (0.25, 1e-4)):
            y = self.once((x * gain + rng.normal(0, noise, x.shape)).astype(np.float32) if noise else x)
            if np.isfinite(y).all():
                return y / gain
        raise RuntimeError("the graphics chip returned invalid numbers")

    def once(self, x):                                     # 2, chunk  ->  6, 2, chunk
        k = dict(n_fft=2048, hop_length=self.hop, win_length=2048, window=self.win)
        S = torch.stft(torch.from_numpy(x), return_complex=True, **k)          # 2 f t
        r = torch.view_as_real(S).permute(2, 1, 0, 3)                            # t f s c
        inp = r.reshape(1, r.shape[0], -1).numpy()
        M = torch.from_numpy(self.net(inp)[0][0].copy())                         # n t (f s c)
        M = torch.view_as_complex(M.reshape(6, r.shape[0], 1025, 2, 2).contiguous()).permute(0, 3, 2, 1)
        Y = S[None] * M
        return torch.istft(Y.reshape(12, 1025, -1), length=self.chunk, **k).reshape(6, 2, -1).numpy()


CHUNK = 589312   # 1152 frames. The model was trained on 1151, but the graphics chip is over twice as slow unless frames x 62 bands divides by 8


def separate(wav, device="GPU", chunk=CHUNK, overlap=0.125, progress=None):
    """wav: 2 x samples at 44.1 kHz. Returns {stem: 2 x samples}. An overlap of 0.25 took longer and scored no better (tests/bench_band.py)."""
    run = Runner(chunk, device)
    n = wav.shape[1]
    step = int(chunk * (1 - overlap))
    fade = chunk - step
    w = np.ones(chunk, np.float32)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)
    w[:fade], w[-fade:] = ramp, ramp[::-1]
    w = np.maximum(w, 1e-3)
    pad = np.pad(wav, ((0, 0), (fade, fade + chunk)), mode="constant").astype(np.float32)
    starts = list(range(0, n + fade, step))
    out, norm = np.zeros((6, 2, pad.shape[1]), np.float32), np.zeros(pad.shape[1], np.float32)
    t = time.time()
    for i, s in enumerate(starts):
        t1 = time.time()
        out[:, :, s:s + chunk] += run(pad[:, s:s + chunk]) * w
        norm[s:s + chunk] += w
        if progress:
            progress(i + 1, len(starts), time.time() - t)
        breathe(time.time() - t1)
    out = out[:, :, fade:fade + n] / np.maximum(norm[fade:fade + n], 1e-3)
    return dict(zip(ORDER, out))
