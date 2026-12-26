"""Thin wrappers around ffmpeg: the one in the bin folder, or else the installed one."""
import getpass
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import numpy as np

from .config import ROOT

FFMPEG = next((str(p) for p in (ROOT / "bin" / "ffmpeg.exe", ROOT / "bin" / "ffmpeg") if p.is_file()), "ffmpeg")
FONTS = ROOT / "assets" / "fonts"
SR = 16000


def there():
    return bool(shutil.which(FFMPEG))


def subtitles():
    return " subtitles " in subprocess.run([FFMPEG, "-hide_banner", "-filters"], capture_output=True, text=True, encoding="utf8", errors="replace").stdout


@lru_cache
def encoder():
    """h264_nvenc where an NVIDIA card really does it, else libx264."""
    p = subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=s=640x640:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True)
    return "libx264" if p.returncode else "h264_nvenc"


def run(args, cwd=None):
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, args)],
                       capture_output=True, cwd=cwd)
    if p.returncode:
        raise RuntimeError("ffmpeg failed: " + p.stderr.decode("utf8", "replace")[-1500:])
    return p.stdout


_one = threading.Lock()
_stuck = False
STALL = 60                             # seconds without a byte written


@contextmanager
def _alone():
    """One encoder at a time: two at once can hang the driver of a small graphics card. The lock file also keeps the check
    page and a running batch apart; the system lets go of it when a program ends, however it ends."""
    with _one, open(Path(tempfile.gettempdir()) / f"reel-maker-{getpass.getuser()}.lock", "ab") as f:
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.3)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def _watched(args, target, cwd):
    """ffmpeg with an eye on its output -> True when it finished, False when it failed or got stuck."""
    p = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, args)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cwd)
    size, since = -1, time.monotonic()
    try:
        while True:
            try:
                return p.wait(1) == 0
            except subprocess.TimeoutExpired:
                now = target.stat().st_size if target.exists() else 0
                if now != size:
                    size, since = now, time.monotonic()
                elif time.monotonic() - since > STALL:
                    return False
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def encode(args, nvenc, x264, more, target, cwd=None):
    """Write a video, one at a time: on the graphics card where that works, else on the processor."""
    global _stuck
    with _alone():
        if encoder() == "h264_nvenc" and not _stuck:
            if _watched([*args, "-c:v", "h264_nvenc", *nvenc, *more, target], Path(cwd or ".") / target, cwd):
                return
            _stuck = True
            print("The graphics card could not finish a video. Going on with the processor, which is slower.", flush=True)
        run([*args, "-c:v", "libx264", *x264, *more, target], cwd)


def probe(path):
    err = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True).stderr.decode("utf8", "replace")
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    v = re.search(r"Video:.*?(\d{3,5})x(\d{3,5})", err)
    c = re.search(r"Video: (\w+)", err)
    f = re.search(r"([\d.]+) fps", err)
    if not d or not v:
        raise RuntimeError(f"not a readable video: {path}")
    r = re.search(r"rotation of (-?[\d.]+)", err)                      # phones store portrait clips sideways, with a note to turn them
    side = bool(r) and round(float(r[1])) % 180 != 0
    w, h = (int(v[2]), int(v[1])) if side else (int(v[1]), int(v[2]))
    return {"duration": int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]), "width": w, "height": h, "rotated": side,
            "fps": float(f[1]) if f else 30.0, "audio": "Audio:" in err, "codec": c[1] if c else ""}


def audio(path, sr=SR):
    return np.frombuffer(run(["-i", path, "-vn", "-ac", 1, "-ar", sr, "-f", "f32le", "-"]), np.float32)


def frames(path, fps, width, height, start=0.0, end=None):
    """Frames at `fps` between start and end, as an (n, height, width, 3) uint8 array."""
    raw = run(["-ss", start, *(["-t", end - start] if end else []), "-i", path, "-an", "-vf", f"fps={fps},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, height, width, 3)
