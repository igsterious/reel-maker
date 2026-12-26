"""Your logo in a quiet corner: never on a face, on the target, under the app buttons or on the subtitles."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
from PIL import Image, ImageFilter

from . import cover, ff, hook, look as looks
from .config import C, device

W, H = 1080, 1920
FILE = C["logo"]
WIDTH, HALO = 230, 14
SIDE, TOP = 48, 110                # right in the corner; the lettering starts below the thin row of icons the apps show there
SPOTS = ("top left", "top right")


@lru_cache(maxsize=16)
def art(white=False, width=WIDTH):
    """The logo with a soft edge around it. white = the black and grey parts turned white, for dark footage; colours stay."""
    im = Image.open(FILE).convert("RGBA")
    im = im.crop(im.getchannel("A").getbbox())
    im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    a = np.array(im).astype(np.float32)
    if white:
        rgb = a[..., :3]
        colour = np.clip((rgb.max(-1) - rgb.min(-1)) / 60, 0, 1)[..., None]
        a[..., :3] = rgb * colour + 255 * (1 - colour)
        im = Image.fromarray(a.astype(np.uint8), "RGBA")
    out = Image.new("RGBA", (im.width + 2 * HALO, im.height + 2 * HALO))
    alpha = Image.new("L", out.size)
    alpha.paste(im.getchannel("A"), (HALO, HALO))
    soft = alpha.filter(ImageFilter.GaussianBlur(5)).point(lambda v: min(255, int(v * (0.75 if white else 0.6))))
    halo = Image.new("RGBA", out.size, (0, 0, 0, 0) if white else (255, 255, 255, 0))
    halo.putalpha(soft)
    out.alpha_composite(halo)
    out.alpha_composite(im, (HALO, HALO))
    return out


def box(spot, width=WIDTH, y=TOP):
    """(left, top, right, bottom) of the logo itself."""
    h = art(False, width).height - 2 * HALO
    x = SIDE if spot == "top left" else W - SIDE - width
    return x, y, x + width, y + h


def place(logo):
    """-> (picture, x, y) ready to lay over the reel, or None when it is off."""
    if not logo or logo.get("at") not in SPOTS or not FILE.exists():
        return None
    w = int(logo.get("width") or WIDTH)
    x, y, *_ = box(logo["at"], w, int(TOP if logo.get("y") is None else logo["y"]))
    return art(logo.get("color") == "white", w), x - HALO, y - HALO


def _share(a, b):
    """How much of box a is covered by box b, 0..1."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h) / ((a[2] - a[0]) * (a[3] - a[1]))


def _grow(b, m):
    return b[0] - m, b[1] - m, b[2] + m, b[3] + m


def decide(frames, faces, people, target, width=WIDTH):
    """frames: (n, h, w, 3); faces, people: boxes per frame, target: boxes, all in 1080 x 1920. -> (spot, colour)"""
    n, fh, fw, _ = frames.shape
    light = frames.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32) / 255
    best = None
    for spot in SPOTS:
        b = box(spot, width)
        x0, y0, x1, y1 = (round(v * k) for v, k in zip(b, (fw / W, fh / H, fw / W, fh / H)))
        patch = light[:, y0:y1, x0:x1].reshape(n, -1)
        near = _grow(b, 24)
        cost = (4 * np.mean([any(_share(near, f) > 0.02 for f in fs) for fs in faces])
                + 3 * max([_share(t, b) for t in target] or [0])        # only what it really hides; near is fine
                + 0.6 * np.mean([max([_share(b, p) for p in ps] or [0]) for ps in people])
                + patch.std(1).mean() + (0.1 if spot == "top right" else 0))
        if best is None or cost < best[0]:
            mean = patch.mean(1)
            black, white = np.percentile(mean, 25) + 0.08, 1 - np.percentile(mean, 75)      # how well each reads in the worse frames
            best = cost, spot, "black" if black >= white else "white"
    return best[1], best[2]


def choose(path, times, opening=None, fix=None):
    """Pick corner and colour from the frames at `times` (seconds of the original that are shown at normal speed)."""
    import torch
    chain = ",".join(x for x in ["scale=540:960:force_original_aspect_ratio=decrease,pad=540:960:-1:-1", looks.chain(fix)] if x)
    def one(t):
        raw = ff.run(["-threads", 2, "-ss", round(t, 2), "-i", path, "-frames:v", 1, "-vf", chain, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        return np.frombuffer(raw, np.uint8).reshape(960, 540, 3) if len(raw) == 540 * 960 * 3 else None
    with ThreadPoolExecutor(3) as ex:
        fr = [f for f in ex.map(one, times) if f is not None]
    if not fr:
        return "top left", "white"
    fr, faces, people = np.stack(fr), [], []
    with torch.inference_mode():
        for f in fr:
            r = cover._keypoints()([torch.from_numpy(f.copy()).to(device()).permute(2, 0, 1).float() / 255])[0]
            k, s = r["keypoints"].cpu().numpy(), r["keypoints_scores"].cpu().numpy()
            fs = []
            for q, c in zip(k, s):
                p = q[:5, :2][c[:5] > 2] * 2                    # nose, eyes, ears
                if len(p) >= 2:
                    m = max(60, 0.9 * float(np.ptp(p[:, 0])))
                    fs.append(_grow((*p.min(0), *p.max(0)), m))
            faces.append(fs)
            people.append([tuple(b * 2) for b in r["boxes"].cpu().numpy()])
    return decide(fr, faces, people, hook.where(path, opening) if opening else [])
