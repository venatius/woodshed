"""Turn Guitar-Analyzer's Neck-Keypoints.pt (a YOLO26 model) into the OpenVINO file Woodshed uses, without running any
code that is inside it: only the layer types listed here can be loaded, and anything else is refused.
python tools/convert_neck.py <data>/models/neck/src/Neck-Keypoints.pt,neck,640,640     writes <data>/models/neck/neck.xml"""
import collections, pickle, sys, torch, torch.nn as nn
from pathlib import Path
mk = {}
def reg(c): mk[c.__name__] = c; return c
@reg
class Conv(nn.Module):
    def forward(s, x): return s.act(s.bn(s.conv(x))) if hasattr(s, "bn") else s.act(s.conv(x))
@reg
class DWConv(Conv): pass
@reg
class Bottleneck(nn.Module):
    def forward(s, x): return x + s.cv2(s.cv1(x)) if s.add else s.cv2(s.cv1(x))
@reg
class C3k2(nn.Module):
    def forward(s, x):
        y = list(s.cv1(x).chunk(2, 1))
        for m in s.m: y.append(m(y[-1]))
        return s.cv2(torch.cat(y, 1))
@reg
class C3k(nn.Module):
    def forward(s, x): return s.cv3(torch.cat((s.m(s.cv1(x)), s.cv2(x)), 1))
@reg
class SPPF(nn.Module):
    def forward(s, x):
        y = [s.cv1(x)]
        for _ in range(getattr(s, "n", 3)): y.append(s.m(y[-1]))
        y = s.cv2(torch.cat(y, 1))
        return y + x if getattr(s, "add", False) else y
@reg
class Attention(nn.Module):
    def forward(s, x):
        B, C, H, W = x.shape; N = H * W
        q, k, v = s.qkv(x).view(B, s.num_heads, s.key_dim * 2 + s.head_dim, N).split([s.key_dim, s.key_dim, s.head_dim], 2)
        a = ((q.transpose(-2, -1) @ k) * s.scale).softmax(-1)
        return s.proj((v @ a.transpose(-2, -1)).view(B, C, H, W) + s.pe(v.reshape(B, C, H, W)))
@reg
class PSABlock(nn.Module):
    def forward(s, x):
        x = x + s.attn(x) if s.add else s.attn(x)
        return x + s.ffn(x) if s.add else s.ffn(x)
@reg
class C2PSA(nn.Module):
    def forward(s, x):
        a, b = s.cv1(x).split((s.c, s.c), 1)
        return s.cv2(torch.cat((a, s.m(b)), 1))
@reg
class Concat(nn.Module):
    def forward(s, x): return torch.cat(x, s.d)
@reg
class RealNVP(nn.Module): pass
class Head(nn.Module):
    def forward(s, xs):
        out = []
        for i, x in enumerate(xs):
            b, _, h, w = x.shape; st = (8., 16., 32.)[i]
            gy, gx = torch.meshgrid(torch.arange(h) + .5, torch.arange(w) + .5, indexing="ij")
            box, cls = s.one2one_cv2[i](x), s.one2one_cv3[i](x).sigmoid()
            parts = [(gx - box[:, 0:1]) * st, (gy - box[:, 1:2]) * st, (gx + box[:, 2:3]) * st, (gy + box[:, 3:4]) * st, cls]
            if hasattr(s, "one2one_cv4_kpts"):
                k = s.one2one_cv4_kpts[i](s.one2one_cv4[i](x)); nk, nd = s.kpt_shape
                for j in range(nk):
                    parts += [(k[:, j*nd:j*nd+1] + gx) * st, (k[:, j*nd+1:j*nd+2] + gy) * st]
                    if nd == 3: parts.append(k[:, j*nd+2:j*nd+3].sigmoid())
            out.append(torch.cat([p.expand(b, -1, h, w) for p in parts], 1).flatten(2))
        return torch.cat(out, 2).transpose(1, 2)
class Net(nn.Module):
    def forward(s, x):
        y = []
        for m in s.model:
            if m.f != -1: x = y[m.f] if isinstance(m.f, int) else [x if j == -1 else y[j] for j in m.f]
            x = m(x); y.append(x)
        return x
for n in ("Pose26", "Detect", "OBB26"): mk[n] = type(n, (Head,), {})
for n in ("PoseModel", "DetectionModel", "OBBModel"): mk[n] = type(n, (Net,), {})
class U(pickle.Unpickler):
    def find_class(s, mod, name):
        if mod.startswith("ultralytics.") and name in mk: return mk[name]
        if mod.startswith("torch.nn.modules."): return getattr(nn, name)
        if (mod, name) in {("torch._utils", "_rebuild_parameter"), ("torch._utils", "_rebuild_tensor_v2")}: return getattr(torch._utils, name)
        if mod == "torch" and name in ("FloatStorage", "HalfStorage", "LongStorage", "Size"): return getattr(torch, name)
        if (mod, name) == ("collections", "OrderedDict"): return collections.OrderedDict
        if (mod, name) == ("__builtin__", "set"): return set
        raise pickle.UnpicklingError(f"refused {mod}.{name}")
class P: Unpickler = U; load = staticmethod(lambda f, **k: U(f, **k).load()); __name__ = "P"
def load(p):
    c = torch.load(p, map_location="cpu", pickle_module=P, weights_only=False)
    m = c.get("ema") or c["model"]
    return m.float().eval(), c
if __name__ == "__main__":
    import openvino as ov
    for p, name, hw in ((a.split(",")[0], a.split(",")[1], tuple(map(int, a.split(",")[2:]))) for a in sys.argv[1:]):
        m, c = load(p); h = m.model[-1]
        print(name, h.nc, getattr(h, "kpt_shape", None), h.stride, h.reg_max, m.names, c["train_args"].get("imgsz"), c.get("train_metrics"))
        print([k for k in h._modules], getattr(m.model[9],'n',None), getattr(m.model[9],'add',None))
        with torch.no_grad(): print(m(torch.zeros(1, 3, *hw)).shape)
        o = ov.convert_model(torch.export.export(m, (torch.zeros(1, 3, *hw),)))
        ov.save_model(o, f"{Path(p).parent.parent}/{name}.xml", compress_to_fp16=True)
