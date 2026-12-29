"""The note network, split so each half runs where it is quickest.

The convolutions, nine tenths of the arithmetic, run on the Intel graphics chip. The recurrent layers have to go
step by step, so they stay on the processor, but every stretch of the song and all four sub-networks take each step
together in one multiplication instead of one after the other.
"""
from __future__ import annotations
from functools import lru_cache
import gc
import time

import numpy as np
import torch
import torch.nn.functional as F

from .config import MODELS, breathe

SR, FPS = 16000, 100
EDGE = 125                       # frames thrown away at each end of a stretch. The original's 250 scored no better
KEYS = ("reg_onset_output", "reg_offset_output", "frame_output", "velocity_output")


class Conv(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.bn0 = m.bn0
        self.parts = torch.nn.ModuleList([m.frame_model, m.reg_onset_model, m.reg_offset_model, m.velocity_model])

    def forward(self, x):                                  # stretch, 1, time, mel  ->  part, stretch, time, 768
        x = self.bn0(x.transpose(1, 3)).transpose(1, 3)
        out = []
        for a in self.parts:
            y = x
            for b in (a.conv_block1, a.conv_block2, a.conv_block3, a.conv_block4):
                y = b(y, pool_size=(1, 2), pool_type="avg")
            y = y.transpose(1, 2).flatten(2)
            out.append(F.relu(a.bn5(a.fc5(y).transpose(1, 2)).transpose(1, 2)))
        return torch.stack(out)


def gru(cells, x):
    """Several two-way GRU layers of one size side by side. x: layer, stretch, time, in  ->  ..., time, 512"""
    sides = [(g, layer, d) for g, layer in cells for d in ("", "_reverse")]
    get = lambda name: torch.stack([getattr(g, f"{name}_l{layer}{d}") for g, layer, d in sides])
    W, U, bw, bu = get("weight_ih"), get("weight_hh"), get("bias_ih"), get("bias_hh")
    L, B, T, D = x.shape
    n = len(sides)
    # What the input adds is known for every step in advance, so it is one large multiplication.
    I = torch.empty(n, T, B, 768)
    for k in range(n):
        y = F.linear(x[k // 2], W[k], bw[k]).transpose(0, 1)
        I[k] = y.flip(0) if k % 2 else y                   # the second of each pair reads the song backwards
    I = I.transpose(0, 1).contiguous()
    U, bu = U.transpose(1, 2).contiguous(), bu[:, None]
    h, out = torch.zeros(n, B, 256), torch.empty(T, n, B, 256)
    for t in range(T):
        s = torch.baddbmm(bu, h, U)
        a = I[t]
        gate = torch.sigmoid(a[..., :512] + s[..., :512])
        r, z = gate[..., :256], gate[..., 256:]
        new = torch.tanh(torch.addcmul(a[..., 512:], r, s[..., 512:]))
        h = torch.lerp(new, h, z)
        out[t] = h
    out = out.permute(1, 2, 0, 3)                          # side, stretch, time, 256
    return torch.cat([out[0::2], out[1::2].flip(2)], -1)


class Net:
    def __init__(self, name="guitar-fl", device="GPU", seconds=10, batch=4):
        from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN as Whole
        self.T, self.B = seconds * FPS + 1, batch
        self.m = m = Whole(frames_per_second=FPS, classes_num=88)
        m.load_state_dict(torch.load(MODELS / "amt" / f"{name}.pth", map_location="cpu", weights_only=False)["model"], strict=False)
        m.eval()
        self.net = self.compiled(name, device)
        self.parts = [m.frame_model, m.reg_onset_model, m.reg_offset_model, m.velocity_model]

    def compiled(self, name, device):
        import openvino as ov
        f = MODELS / "amt" / f"{name}-conv-{self.B}x{self.T}.xml"
        if not f.exists():
            with torch.no_grad():
                o = ov.convert_model(torch.export.export(Conv(self.m).eval(), (torch.zeros(self.B, 1, self.T, 229),)))
            tmp = f.with_name(f"part-{f.name}")            # the big file goes in place first, so half a model is never read
            ov.save_model(o, str(tmp), compress_to_fp16=True)
            tmp.with_suffix(".bin").replace(f.with_suffix(".bin"))
            tmp.replace(f)
            del o
            gc.collect()
        core = ov.Core()
        core.set_property({"CACHE_DIR": str(MODELS / "ov-cache")})
        return core.compile_model(str(f), device, {"PERFORMANCE_HINT": "LATENCY"})

    def mel(self, x):
        return self.m.logmel_extractor(self.m.spectrogram_extractor(torch.from_numpy(x)))

    def conv(self, x):
        k = len(x)
        mel = self.mel(x).numpy()
        if k < self.B:
            mel = np.concatenate([mel, np.repeat(mel[-1:], self.B - k, 0)])
        t = time.time()
        got = torch.from_numpy(self.net(mel)[0][:, :k].copy())
        breathe(time.time() - t)
        return got

    def rest(self, h):
        m, p = self.m, self.parts
        x = gru([(a.gru, 0) for a in p], h)
        x = gru([(a.gru, 1) for a in p], x)
        f, on, off, v = [torch.sigmoid(a.fc(x[i])) for i, a in enumerate(p)]
        on = torch.sigmoid(m.reg_onset_fc(gru([(m.reg_onset_gru, 0)], torch.cat((on, on ** 0.5 * v), 2)[None])[0]))
        f = torch.sigmoid(m.frame_fc(gru([(m.frame_gru, 0)], torch.cat((f, on, off), 2)[None])[0]))
        return on, off, f, v

    @torch.inference_mode()
    def __call__(self, y):
        """Audio at 16 kHz to how likely each key is to start, stop and sound, 100 times a second."""
        hop, size = SR // FPS, (self.T - 1) * SR // FPS
        step = size - 2 * EDGE * hop
        n = len(y)
        starts = [0]
        while starts[-1] + size < n:
            starts.append(starts[-1] + step)
        y = np.pad(np.asarray(y, np.float32), (0, starts[-1] + size - n))
        seg = np.stack([y[s:s + size] for s in starts])
        h = torch.cat([self.conv(seg[i:i + self.B]) for i in range(0, len(seg), self.B)], 1)
        got = [g.numpy() for g in self.rest(h)]
        out = {}
        for k, g in zip(KEYS, got):
            rows = [g[i, (EDGE if i else 0):(-1 - EDGE if i + 1 < len(g) else -1)] for i in range(len(g))]
            out[k] = np.concatenate(rows)
        return out
