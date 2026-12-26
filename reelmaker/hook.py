"""The hit first: about a second of the shot in front of the whole clip."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import ff

BEFORE, AFTER = 0.7, 0.6           # the target flies off slightly before the bang is heard
LONGEST = 3.0
QUIET_DB, CLEARLY = 18.0, 60.0


def _still(path, t):
    """What does not move around t: the median of three frames."""
    raw = ff.run(["-threads", 2, "-ss", round(max(0, t), 2), "-i", path, "-t", 0.5, "-an", "-vf", "fps=10,scale=216:384", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    f = np.frombuffer(raw, np.uint8).reshape(-1, 384, 216, 3).astype(np.float32)
    return (np.median(f, 0), f.max(0) - f.min(0)) if len(f) else None


def _blocks(before, after):
    """Per spot of 12 x 12 (of 216 x 384): how much it differs, beyond what was moving anyway."""
    (a, ra), (b, rb) = before, after
    d = np.clip(np.abs(a - b) - ra - rb, 0, None).max(2)
    return d.reshape(32, 12, 18, 12).mean((1, 3))


def changed(before, after):
    return float(_blocks(before, after).max())


def where(path, opening):
    """The spots (boxes in 1080 x 1920) where the target was or went, for the piece that opens the reel."""
    x, y = _still(path, opening[0] - 0.3), _still(path, opening[1] - 0.1)
    if not x or not y:
        return []
    d = _blocks(x, y)
    return [(c * 60, r * 60, c * 60 + 60, r * 60 + 60) for r, c in zip(*np.where(d > max(5, 0.4 * d.max())))]


def quiet_shot(path, transients, waits, duration):
    """A shot drowned out by a running drill: a faint click in the waiting after which something is clearly gone. -> time or None"""
    at = [t for t, d in transients if d >= QUIET_DB and any(s < t < e for s, e in waits)]
    if not at:
        return None
    with ThreadPoolExecutor(3) as ex:
        seen = list(ex.map(lambda t: _still(path, t), [x for t in at for x in (t - 1.0, min(t + 0.5, duration - 0.6))]))
    score = [changed(x, y) if x and y else 0.0 for x, y in zip(seen[::2], seen[1::2])]
    k = int(np.argmax(score))
    return at[k] if score[k] > CLEARLY else None


def pick(path, shots, duration):
    """-> [start, end] around the shot after which something is visibly gone or moved, or None without a shot."""
    if not shots:
        return None
    best = shots[-1]
    if len(shots) > 1:
        with ThreadPoolExecutor(3) as ex:
            seen = list(ex.map(lambda t: _still(path, t), [t for a, b in shots for t in (a - 1.0, min(b + 0.5, duration - 0.6))]))
        score = [changed(x, y) if x and y else 0.0 for x, y in zip(seen[::2], seen[1::2])]
        best = shots[int(np.argmax(score))]
    s, e = best
    return [round(max(0.0, s - BEFORE), 2), round(min(duration, min(e, s + 1.0) + AFTER), 2)]


def repeats(audio, sr=ff.SR):
    """Is the sound of the opening heard again later? -> (how alike 0..1, seconds)"""
    from scipy.signal import fftconvolve
    a = np.diff(audio[::2].astype(np.float64))
    sr, best = sr // 2, (0.0, 0.0)
    for length in (0.6, 1.2):
        o, n = int(0.15 * sr), int(length * sr)
        q, r = a[o:o + n], a[o + n + sr // 2:]
        if len(r) < n or q.std() < 1e-6:
            continue
        q = q - q.mean()
        e = np.sqrt(np.maximum(fftconvolve(r * r, np.ones(n), "valid"), 1e-12) * (q * q).sum())
        k = fftconvolve(r, q[::-1], "valid") / e
        j = int(k.argmax())
        if k[j] > best[0]:
            best = (float(k[j]), j / sr + 0.65 + length)
    return best


def jump(path):
    """The biggest change from one picture to the next in the first seconds."""
    f = ff.frames(path, 10, 54, 96, 0.3, 3.5).astype(float)
    return float(np.abs(np.diff(f, axis=0)).mean((1, 2, 3)).max())


def already_there(path, audio):
    """The clip already opens with a copy of a later moment: it must sound the same, look the same, and end in a hard cut
    (where the camera never moves, every moment looks the same)."""
    alike, at = repeats(audio)
    if alike < 0.3:
        return False
    pic = lambda t: ff.frames(path, 5, 54, 96, t, t + 0.3)[0].astype(float)
    return bool(np.abs(pic(0.3) - pic(at + 0.15)).mean() < 3 and jump(path) > 12)
