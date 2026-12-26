"""Decide what to speed up: the walks, never the speech and never a shot."""
import numpy as np

from .config import C

SPEED = float(C["speed"])
SHOT_DB = 24.0          # a hit is this much louder than its surroundings
SPEECH_PAD = 0.25
SHOT_BEFORE, SHOT_AFTER = 1.7, 1.2      # seconds at normal speed around a shot
MIN_PIECE = 0.8
GAP = 3.0


def silences(words, duration, longer_than=GAP):
    """Stretches without speech between the first and the last word."""
    return [(a["end"], b["start"]) for a, b in zip(words, words[1:]) if b["start"] - a["end"] > longer_than]


def subtract(spans, holes):
    for hs, he in holes:
        nxt = []
        for s, e in spans:
            if he <= s or hs >= e:
                nxt.append((s, e))
                continue
            if hs > s:
                nxt.append((s, hs))
            if he < e:
                nxt.append((he, e))
        spans = nxt
    return spans


def smooth(track):
    """Median-filtered person height; NaN where nobody is seen."""
    h = np.where(track[:, 1] > 0, track[:, 1], np.nan)
    out = np.full(len(h), np.nan)
    for i in range(len(h)):
        w = h[max(0, i - 2):i + 3]
        if np.isfinite(w).sum() >= 2:
            out[i] = np.nanmedian(w)
    return out


def settle(s, t, i, step, stop, look=3.0, reach=6.0):
    """From i, move (forwards or backwards in time) while the person still gets clearly smaller within the next `look` seconds."""
    begin = t[i]
    while i != stop and abs(t[i] - begin) < reach:
        ahead = s[(t - t[i]) * step > 0.01]
        ahead = ahead[:int(look * 2.5)] if step > 0 else ahead[-int(look * 2.5):]
        ahead = ahead[np.isfinite(ahead)]
        if np.isfinite(s[i]) and (len(ahead) < 3 or s[i] <= np.percentile(ahead, 20) * 1.05 + 0.002):
            break
        i += step
    return i


def find_shots(transients, quiet):
    """Loud clicks outside speech, grouped (release + impact) into (start, end)."""
    hits = [t for t, d in transients if d >= SHOT_DB and any(s + 0.3 < t < e - 0.3 for s, e in quiet)]
    groups = []
    for t in hits:
        if groups and t - groups[-1][1] < 0.8:
            groups[-1][1] = t
        else:
            groups.append([t, t])
    return [tuple(g) for g in groups]


def find_walks(track, words, transients, duration, talk=()):
    """-> dict(walks=[(start, end, 'away'|'back')], shots=[(start, end)], notes=[...]). talk = speech without words."""
    quiet = silences(words, duration)
    notes = []
    if not words:
        return {"walks": [], "shots": find_shots(transients, [(0.0, duration)]), "notes": ["Nobody talks, so nothing was sped up."]}
    if not quiet:
        return {"walks": [], "shots": [], "notes": ["No long pause in the talking, so nothing was sped up."]}
    t, s = track[:, 0], smooth(track)
    mid = (t >= quiet[0][0]) & (t <= quiet[-1][1])
    if np.isfinite(s[mid]).sum() < 4:
        return {"walks": [], "shots": find_shots(transients, quiet),
                "notes": ["The person was not found in the frame, so nothing was sped up. Set the speed-ups by hand."]}
    before, after = s[t < quiet[0][0] + 0.5], s[t > quiet[-1][1] - 0.5]
    far = np.nanpercentile(s[mid], 15)
    near_out = np.nanmedian(before) if np.isfinite(before).any() else np.nanmax(s)
    near_in = np.nanmedian(after) if np.isfinite(after).any() else near_out
    if far > 0.6 * max(near_out, near_in):
        return {"walks": [], "shots": find_shots(transients, quiet), "notes": ["Nobody walks away in this clip, so nothing was sped up."]}

    lim = lambda near: far + max(0.02, 0.07 * (near - far))
    is_far = lambda i, near: np.isfinite(s[i]) and s[i] <= lim(near)
    n = len(s)
    first_far = next((i for i in range(n - 2) if mid[i] and all(is_far(j, near_out) for j in (i, i + 1, i + 2))), None)
    last_far = next((i for i in range(n - 1, 1, -1) if mid[i] and all(is_far(j, near_in) for j in (i, i - 1, i - 2))), None)
    if first_far is None or last_far is None or last_far <= first_far:
        return {"walks": [], "shots": find_shots(transients, quiet), "notes": ["The walk could not be placed. Set the speed-ups by hand."]}
    first_far, last_far = settle(s, t, first_far, +1, last_far), settle(s, t, last_far, -1, first_far)
    # A step or a bump while they walk close to the phone is not a shot.
    shots = [g for g in find_shots(transients, quiet) if t[first_far] - 0.5 <= g[0] <= t[last_far] + 1.0]

    # Out of the frame after the last shot means they are already on their way back.
    after_shot = (shots[-1][1] if shots else t[first_far]) + SHOT_AFTER
    gone = next((i for i in range(first_far, last_far) if t[i] > after_shot and np.isnan(s[i:i + 2]).all()), None)
    if gone is not None and shots:
        last_far = gone

    out_start = next((t[i] for i in range(first_far, -1, -1) if np.isfinite(s[i]) and s[i] >= near_out - 0.1 * (near_out - far)), t[0])
    in_end = next((t[i] for i in range(last_far, n) if np.isfinite(s[i]) and s[i] >= near_in - 0.1 * (near_in - far)), t[-1])
    raw = [(out_start, t[first_far], "away"), (t[last_far], in_end, "back")]
    if not shots:
        notes.append("No shot was heard, so the waiting was not sped up. Check that the sped-up walk back does not cover the hit.")
    elif t[last_far] - shots[-1][1] > 6:
        notes.append(f"There are {t[last_far] - shots[-1][1]:.0f} s between the last shot heard ({shots[-1][1]:.0f} s) and the walk back. Check that no quieter hit is sped up there.")
    holes = [(w["start"] - SPEECH_PAD, w["end"] + SPEECH_PAD) for w in words] + list(talk) + [(a - SHOT_BEFORE, b + SHOT_AFTER) for a, b in shots]
    walks = [(round(float(a), 2), round(float(b), 2), kind) for s0, e0, kind in raw
             for a, b in subtract([(s0, e0)], holes) if b - a >= MIN_PIECE]
    return {"walks": walks, "shots": [(round(a, 2), round(b, 2)) for a, b in shots], "notes": notes,
            "waits": [(round(float(a), 2), round(float(b), 2)) for a, b in subtract([(t[first_far], t[last_far])], holes) if b - a >= MIN_PIECE]}


def speed_ups(found):
    """Walks and waiting, joined where they touch. Without a shot the waiting stays as it is: the hit must be somewhere in it."""
    spans = sorted([*found["walks"], *((s, e, "wait") for s, e in (found.get("waits", []) if found["shots"] else []))])
    out = []
    for s, e, k in spans:
        if out and s - out[-1]["end"] < 0.05:
            out[-1].update(end=e, kind=out[-1]["kind"] + "+" + k)
        else:
            out.append({"start": s, "end": e, "speed": SPEED, "kind": k})
    return out


def segments(speeds, duration):
    """Cover 0..duration with (start, end, speed), in order."""
    out, at = [], 0.0
    for r in sorted(speeds, key=lambda r: r["start"]):
        s, e = max(at, float(r["start"])), min(duration, float(r["end"]))
        if e - s < 0.05 or float(r["speed"]) <= 1:
            continue
        if s > at:
            out.append((at, s, 1.0))
        out.append((s, e, float(r["speed"])))
        at = e
    if duration - at > 0.02:
        out.append((at, duration, 1.0))
    return out


def slow_times(speeds, duration, n=10):
    """n moments spread over what the reel shows at normal speed."""
    parts = [(s, e) for s, e, k in segments(speeds, duration) if k <= 1] or [(0.0, duration)]
    at, total, out = 0.0, sum(e - s for s, e in parts), []
    for s, e in parts:
        out += [round(s + (x - at), 2) for x in (np.arange(n) + 0.5) * total / n if at <= x < at + e - s]
        at += e - s
    return out


def to_edited(t, segs):
    """Original time -> time in the finished reel (without the cover)."""
    out = 0.0
    for s, e, k in segs:
        if t <= s:
            break
        out += (min(t, e) - s) / k
    return out
