"""Raw takes: cut the camera handling off both ends, and make a working copy of clips that are 4K or stored sideways."""
from . import ff

LEAD, TAIL = 0.6, 1.0       # seconds kept before the first and after the last word
WORTH = 2.0                 # less than this is not worth cutting
BIG = 1920


def ends(words, duration):
    """-> (start, end) of the part worth keeping."""
    if not words:
        return 0.0, duration
    s, e = words[0]["start"] - LEAD, words[-1]["end"] + TAIL
    return (round(s, 2) if s >= WORTH else 0.0), (round(e, 2) if duration - e >= WORTH else duration)


def needed(info, start, end):
    return start > 0 or end < info["duration"] or max(info["width"], info["height"]) > BIG or info.get("rotated", False)


def shift(words, lost, start, end):
    """Words and unclear stretches on the time line of the cut clip."""
    ws = [{**w, "start": round(max(0.0, w["start"] - start), 2), "end": round(min(end, w["end"]) - start, 2)} for w in words if w["end"] > start and w["start"] < end]
    return ws, [(round(max(0.0, a - start), 1), round(min(end, b) - start, 1)) for a, b in lost if b > start and a < end]


def steady(fps):
    """Phones wobble around 30 and 60 frames a second; use the round number."""
    return next((n for n in (24, 25, 30, 50) if abs(fps - n) < 0.6), 60 if fps > 45 else 30)


def copy(path, info, start, end, target):
    fps = steady(info["fps"])
    small = f",scale='if(gt(iw,ih),{BIG},-2)':'if(gt(iw,ih),-2,{BIG})':flags=lanczos" if max(info["width"], info["height"]) > BIG else ""
    ff.encode(["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", path, "-vf", f"fps={fps}{small},format=yuv420p", "-map", "0:v:0", "-map", "0:a:0?"],
              ["-preset", "p5", "-rc", "vbr", "-cq", 16, "-b:v", "0", "-maxrate", "40M", "-bufsize", "80M"], ["-preset", "fast", "-crf", 15],
              ["-g", fps, "-c:a", "aac", "-b:a", "256k", "-map_metadata", -1, "-movflags", "+faststart"], target)
