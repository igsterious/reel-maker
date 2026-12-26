"""Pick a cover frame with the face visible, and set white Montserrat Bold text on it."""
import io

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import captions, ff, look as looks
from .config import device

W, H = 1080, 1920
FONT = str(ff.FONTS / "Montserrat-Bold.ttf")
TOP, BOTTOM = 288, 1248            # stay clear of the app buttons and captions
_net = None


def _keypoints():
    global _net
    if _net is None:
        from torchvision.models.detection import KeypointRCNN_ResNet50_FPN_Weights as Wt, keypointrcnn_resnet50_fpn as build
        _net = build(weights=Wt.DEFAULT, box_score_thresh=0.7, min_size=480, max_size=854).eval().to(device())
    return _net


def pick_frame(path, words, duration):
    """-> (time, face_y or None). Looks only at moments of talking, when the face is close."""
    import torch
    times = []
    for w in words:
        t = (w["start"] + w["end"]) / 2
        if t < duration - 0.1 and (not times or t - times[-1] >= 0.6):
            times.append(round(t, 2))
    if not times:
        times = [duration / 2]
    times = [times[i] for i in np.unique(np.linspace(0, len(times) - 1, min(12, len(times))).astype(int))]
    best = []
    for t in times:
        im = np.frombuffer(ff.run(["-ss", t, "-i", path, "-frames:v", 3, "-vf", "scale=540:960", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]), np.uint8)
        if im.size != 3 * 540 * 960 * 3:
            continue
        im = im.reshape(3, 960, 540, 3)
        moving = np.abs(im[2].astype(int) - im[0]).mean()       # fast hands blur the picture
        im = im[0]
        g = im.mean(2)
        sharp = np.abs(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]).mean()
        with torch.inference_mode():
            r = _keypoints()([torch.from_numpy(im.copy()).to(device()).permute(2, 0, 1).float() / 255])[0]
        face, fy, fx = 0.0, None, 0.5
        for k, s in zip(r["keypoints"].cpu().numpy(), r["keypoints_scores"].cpu().numpy()):
            head, y, x = float(np.mean(np.clip(s[:3], 0, 12))), float(k[:3, 1].mean()) / 960, float(k[:3, 0].mean()) / 540     # nose + eyes
            if head > face and 0.05 < y < 0.9 and 0.08 < x < 0.92:
                face, fy, fx = head, y, x
        best.append((face, sharp, t, fy, fx, moving))
    if not best:
        return times[0], None
    top, most = max(b[1] for b in best) or 1, max(b[5] for b in best) or 1
    b = max(best, key=lambda b: min(b[0], 8) / 8 * (1 - 0.8 * abs(b[4] - 0.5)) + 0.3 * b[1] / top - 0.3 * b[5] / most)
    return b[2], (round(b[3], 3) if b[0] > 3 else None)


def _wrap(text, font, width):
    lines = []
    for w in text.split():
        if lines and font.getlength(lines[-1] + " " + w) <= width:
            lines[-1] += " " + w
            continue
        keep = lines[-1].split() if lines else []
        moved = []
        while len(keep) > 1 and captions.hangs(keep[-1]) and font.getlength(" ".join([keep[-1], *moved, w])) <= width:
            moved.insert(0, keep.pop())                # no article or preposition at the end of a line
        if moved:
            lines[-1] = " ".join(keep)
        lines.append(" ".join([*moved, w]))
    return lines


def _fit(text, size=None):
    """-> (size, lines). Without a size: the biggest that gives at most 3 lines. A chosen size is only lowered when a word would not fit."""
    size, given, wide = size or 156, size is not None, 980 if size else 940
    while True:
        font = ImageFont.truetype(FONT, size)
        lines = [l for part in text.split("\n") for l in _wrap(part, font, wide)]      # typed line breaks are kept
        if size <= 40 or (max(font.getlength(l) for l in lines) <= wide and size * 1.12 * len(lines) <= H - 240 and (given or len(lines) <= 3 or size <= 64)):
            return size, lines
        size -= 4


def text_size(text, size=None):
    text = (text or "").strip().upper()
    return _fit(text, size)[0] if text else (size or 156)


def _stamp(im, logo, text=None):
    if logo:
        art, x, y = logo
        if not text or x >= text[2] or x + art.width <= text[0] or y >= text[3] or y + art.height <= text[1]:
            im.paste(art, (x, y), art)
    return im


def render(path, time, text, face_y=None, y=None, size=None, look=None, logo=None):
    """The cover as a 1080x1920 RGB image. y = centre of the text, 0..1; None picks a spot away from the face. size in px; None = automatic. look = the picture fix, logo = (picture, x, y), left out where the text is."""
    im = Image.open(io.BytesIO(ff.run(["-ss", time, "-i", path, "-frames:v", 1, "-vf",
                                       ",".join(x for x in [f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}", looks.chain(look)] if x),
                                       "-f", "image2pipe", "-c:v", "png", "-"]))).convert("RGB")
    text = (text or "").strip().upper()
    if not text:
        return _stamp(im, logo)
    size, lines = _fit(text, size)
    font = ImageFont.truetype(FONT, size)
    lh = size * 1.12
    block = lh * len(lines)
    if y is None:
        low, high = BOTTOM - block / 2, TOP + block / 2
        y = (high if face_y is not None and abs(low / H - face_y) < abs(high / H - face_y) else low) / H
    top = min(max(y * H - block / 2, 60), H - 60 - block)
    shadow = Image.new("L", im.size, 0)
    ds, spots = ImageDraw.Draw(shadow), []
    for i, l in enumerate(lines):
        spots.append((W / 2, top + lh * (i + 0.5)))
        ds.text((spots[-1][0], spots[-1][1] + 6), l, font=font, fill=255, anchor="mm", stroke_width=6)
    shadow = shadow.filter(ImageFilter.GaussianBlur(16)).point(lambda v: min(255, int(v * 1.1)) * 3 // 4)
    im.paste((0, 0, 0), (0, 0), shadow)
    d = ImageDraw.Draw(im)
    for l, p in zip(lines, spots):
        d.text(p, l, font=font, fill="white", anchor="mm")
    half = max(font.getlength(l) for l in lines) / 2
    return _stamp(im, logo, (W / 2 - half, top, W / 2 + half, top + block))
