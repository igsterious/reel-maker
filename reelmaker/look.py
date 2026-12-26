"""Picture fix for dark or milky clips: lift dusk, cut the milky haze. Night clips and good clips are left alone."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import ff

SAT, MOST = 1.15, 1.5              # colour: a little more, but never more than half again


def sample(path, duration, n=10):
    """n small frames spread over the clip."""
    def one(t):
        raw = ff.run(["-threads", 2, "-noaccurate_seek", "-ss", round(t, 2), "-i", path, "-frames:v", 1, "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        return np.frombuffer(raw, np.uint8) if len(raw) == 108 * 192 * 3 else None
    with ThreadPoolExecutor(4) as ex:
        got = [f for f in ex.map(one, np.linspace(0.02, 0.95, n) * duration) if f is not None]
    return np.stack(got).reshape(-1, 192, 108, 3)


def measure(frames):
    """-> (fix, needed). fix = {"black", "white" (0..1), "gamma"} for a full correction."""
    y = frames.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    lit = y[(y.max(axis=(1, 2)) > 24)]                                # skip frames that are entirely black
    if not lit.size:
        return {"black": 0.0, "white": 1.0, "gamma": 1.0}, False
    lit = lit[:, (lit > 6).any(axis=(0, 2))]                           # and black bars
    lo, mid, hi = np.percentile(lit, [1, 50, 99]) / 255
    night = float((lit < 22).mean()) > 0.22                           # mostly black on purpose
    black, white = float(np.clip(lo - 0.024, 0, 0.15)), float(np.clip(hi + 0.016, 0.84, 1.0))
    m = float(np.clip((mid - black) / (white - black), 0.02, 0.98))
    gamma = float(np.clip(np.log(m) / np.log(0.44), 1.0, 1.55))       # bring the middle to about 0.44
    return {"black": round(black, 3), "white": round(white, 3), "gamma": round(gamma, 2)}, bool(not night and (black > 0.09 or gamma > 1.3))


def chain(look):
    """ffmpeg filter for {"fix": ..., "strength": 0..1.5}, '' when off. Works on brightness and colour directly, so nothing else shifts."""
    k = float((look or {}).get("strength") or 0)
    if k <= 0:
        return ""
    f = look["fix"]
    b, w = min(0.3, f["black"] * k), max(0.6, 1 - (1 - f["white"]) * k)
    g, s = 1 + (f["gamma"] - 1) * k, min(MOST, (1 + (SAT - 1) * k) / (w - b))
    c = f"clip((val-128)*{s:.4f}+128,minval,maxval)"
    return (f"format=yuv420p,lutyuv=y='minval+(maxval-minval)*pow(clip(((val-minval)/(maxval-minval)-{b:.4f})/{w - b:.4f},0,1),{1 / g:.4f})'"
            f":u='{c}':v='{c}'")
