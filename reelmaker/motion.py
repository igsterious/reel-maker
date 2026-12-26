"""Where the person is in the frame, and when the hits land."""
import numpy as np

from . import ff
from .config import device

FPS = 2.5
W, H = 540, 960


def _model():
    from torchvision.models.detection import (FasterRCNN_MobileNet_V3_Large_FPN_Weights as Wt,
                                              fasterrcnn_mobilenet_v3_large_fpn as build)
    dev = device()
    return build(weights=Wt.DEFAULT, box_score_thresh=0.3, min_size=640, max_size=1138).eval().to(dev), dev


_cache = None


def track_person(path, start=0.0, end=None):
    """Per frame at FPS: (time, height, x-centre, bottom, score) of the largest person, in 0..1; height 0 = none."""
    global _cache
    import torch
    if _cache is None:
        _cache = _model()
    net, dev = _cache
    fr = ff.frames(path, FPS, W, H, start, end)
    out = np.zeros((len(fr), 5))
    with torch.inference_mode():
        for i in range(0, len(fr), 4):
            b = torch.from_numpy(fr[i:i + 4].copy()).to(dev).permute(0, 3, 1, 2).float() / 255
            for k, r in enumerate(net(list(b))):
                m = r["labels"] == 1
                bx, sc = r["boxes"][m].cpu().numpy(), r["scores"][m].cpu().numpy()
                out[i + k, 0] = start + (i + k) / FPS
                if len(bx):
                    hgt = bx[:, 3] - bx[:, 1]
                    j = int(np.argmax(hgt * np.sqrt(sc)))
                    out[i + k, 1:] = hgt[j] / H, (bx[j, 0] + bx[j, 2]) / 2 / W, bx[j, 3] / H, sc[j]
    return out


def transients(audio, sr=ff.SR):
    """Sharp clicks (release, impact): times and strength in dB over the local level."""
    hop = sr // 100
    x = np.diff(audio, prepend=0.0)  # emphasise the highs, where a hit stands out from wind
    n = len(x) // hop
    e = 10 * np.log10((x[:n * hop].reshape(n, hop) ** 2).mean(1) + 1e-10)
    from scipy.ndimage import median_filter
    d = e - median_filter(e, 101)
    pk = [i for i in range(1, n - 1) if d[i] > 12 and d[i] >= d[max(0, i - 15):i + 16].max()]
    return [(i / 100, float(d[i])) for i in pk]
