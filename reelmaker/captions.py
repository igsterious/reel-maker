"""Word-by-word subtitles as an ASS script, kept clear of the TikTok/Reels/Shorts buttons."""
from functools import lru_cache

from fontTools.ttLib import TTFont
from PIL import ImageFont

from .config import C
from .ff import FONTS
from .plan import to_edited

W, H = 1080, 1920
FONT_FILE = FONTS / "Montserrat-ExtraBold.ttf"
FONT_NAME = "Montserrat ExtraBold"
SIZE = 78                          # em size in px
PAD_X, PAD_Y, RADIUS = 16, 14, 12
BOTTOM = int(H * 0.65)             # lowest edge of the subtitles
MAX_W = W - 2 * 192                # keep out of the button column (and symmetric)
GAP = 34                           # space between words, wide enough for the highlight box
MAX_WORDS, MAX_GAP, MAX_LEN, HOLD = 3, 0.6, 2.5, 0.35
SHRINK = 0.86                      # a phrase may get this much smaller before it is split
BOX = "&H{2}{1}{0}&".format(*(C["highlight"][i:i + 2].upper() for i in (1, 3, 5)))      # ASS wants blue, green, red


@lru_cache
def _metrics():
    f = TTFont(FONT_FILE)
    em, os2 = f["head"].unitsPerEm, f["OS/2"]
    return os2.usWinAscent / em, os2.usWinDescent / em, os2.sCapHeight / em


@lru_cache(maxsize=4096)
def width(text, size=SIZE):
    return ImageFont.truetype(str(FONT_FILE), 200).getlength(text) * size / 200


def line_width(texts, size=SIZE):
    return sum(width(t, size) for t in texts) + GAP * size / SIZE * (len(texts) - 1)


HANGING = set("a an the at by for from in into of on onto over per through to toward towards under upon with without between behind across against around near".split())


def hangs(word):
    """An article or a preposition: it belongs to what follows, so no line may end with it. "from?" ends a sentence and is fine."""
    return word.lower().lstrip("\"'“‘(") in HANGING


def _split(run):
    """Cut one spoken stretch into lines: no article or preposition at the end, few lines, no lonely words, breaks after commas."""
    best = [(0.0, 0)] + [None] * len(run)
    for j in range(1, len(run) + 1):
        for i in range(max(0, j - MAX_WORDS), j):
            c = run[i:j]
            need = MAX_W / (line_width([w["text"] for w in c]) + 2 * PAD_X)
            if len(c) > 1 and (need < SHRINK or c[-1]["end"] - c[0]["start"] > MAX_LEN):
                continue
            cost = best[i][0] + 1 + (0.7 if len(c) == 1 else 0) + max(0, 1 - need) * 2
            if j < len(run) and c[-1]["text"][-1] not in ",;:":
                cost += 5 if hangs(c[-1]["text"]) else 0.3
            cost += 1.2 * sum(w["text"][-1] in ",;:" for w in c[:-1])
            if best[j] is None or cost < best[j][0]:
                best[j] = (cost, i)
    out, j = [], len(run)
    while j:
        out.append(run[best[j][1]:j])
        j = best[j][1]
    return out[::-1]


def cues(words, segs):
    ws = [{"text": w["text"], "start": to_edited(w["start"], segs), "end": to_edited(w["end"], segs)} for w in words if w["text"].strip()]
    out, cur = [], []
    for w in ws:
        if cur:
            if w["start"] - cur[-1]["end"] > MAX_GAP or cur[-1]["text"][-1] in ".!?…":
                rest = []
                while len(cur) > 1 and hangs(cur[-1]["text"]) and w["start"] - cur[-1]["start"] < MAX_LEN - 0.5:
                    rest.insert(0, cur.pop())          # "from ... 20 steps": the pause comes after the preposition
                out += _split(cur)
                cur = rest
        cur.append(w)
    if cur:
        out += _split(cur)
    res = []
    for i, c in enumerate(out):
        nxt = out[i + 1][0]["start"] if i + 1 < len(out) else 1e9
        res.append({"start": c[0]["start"], "end": min(c[-1]["end"] + HOLD, nxt), "words": c})
    return res


def _ts(t):
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _round_rect(w, h, r):
    k = r * 0.448
    p = lambda *a: " ".join(f"{v:.0f}" for v in a)
    return (f"m {p(r, 0)} l {p(w - r, 0)} b {p(w - k, 0, w, k, w, r)} l {p(w, h - r)} b {p(w, h - k, w - k, h, w - r, h)} "
            f"l {p(r, h)} b {p(k, h, 0, h - k, 0, h - r)} l {p(0, r)} b {p(0, k, k, 0, r, 0)}")


def build_ass(words, segs, offset=0.0):
    asc, desc, cap = _metrics()
    lines = []
    for c in cues(words, segs):
        texts = [w["text"] for w in c["words"]]
        full = line_width(texts) + 2 * PAD_X
        k = min(1.0, MAX_W / full)
        size = SIZE * k
        base = BOTTOM - PAD_Y * k                      # text baseline
        centre = base - (asc - desc) / 2 * size        # middle of the ASS line box
        x = W / 2 - line_width(texts, size) / 2
        for i, w in enumerate(c["words"]):
            ww = width(w["text"], size)
            t0 = c["start"] if i == 0 else w["start"]
            t1 = c["words"][i + 1]["start"] if i + 1 < len(texts) else c["end"]
            bw, bh = ww + 2 * PAD_X * k, (cap * size) + 2 * PAD_Y * k
            if t1 > t0:
                lines.append(f"Dialogue: 0,{_ts(t0 + offset)},{_ts(t1 + offset)},Box,,0,0,0,,"
                             f"{{\\an7\\pos({x - PAD_X * k:.1f},{BOTTOM - bh:.1f})\\p1}}{_round_rect(bw, bh, RADIUS * k)}")
            clean = w["text"].replace("\\", "").replace("{", "(").replace("}", ")")
            lines.append(f"Dialogue: 1,{_ts(c['start'] + offset)},{_ts(c['end'] + offset)},Word,,0,0,0,,"
                         f"{{\\an5\\pos({x + ww / 2:.1f},{centre:.1f})\\fs{size * (asc + desc):.1f}}}{clean}")
            x += ww + GAP * k
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,{FONT_NAME},{SIZE},&H00FFFFFF,&H00FFFFFF,&H64000000,&H64000000,0,0,0,0,100,100,0,0,1,2.5,2,5,0,0,0,1
Style: Box,{FONT_NAME},{SIZE},{BOX[:2]}00{BOX[2:-1]},&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(lines) + "\n"
