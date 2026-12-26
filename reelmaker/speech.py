"""Speech to words with timings (faster-whisper)."""
import re

from . import ff
from .config import C, device

PROMPT = C["vocabulary"]             # the words the clips keep using and Whisper keeps missing
_model = None


def load(name=C["whisper"]):
    global _model
    if _model is None:
        import torch  # noqa: F401  (its CUDA DLLs are what ctranslate2 needs on Windows)
        from faster_whisper import WhisperModel
        dev = device()
        _model = WhisperModel(name, device=dev, compute_type="int8_float16" if dev == "cuda" else "int8")
    return _model


# Seconds of audio kept before and after a stretch. The detector misses soft first words, so start wide;
# the others are second tries for when Whisper invents text.
PADS = [(1.2, 0.8), (0.3, 0.4), (0.7, 0.6)]
JUNK = re.compile(r"^\W*thank you\W*$|subtitles? by|amara|captions? by|transcri(bed|ption) by|thanks? (you )?for watching|subscribe|copyright|www\.|\.org|\.com", re.I)


def stretches(audio, gap=2.5):
    """Separate stretches of talking as (start, end) in seconds, split at pauses longer than `gap`."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    out = []
    for c in get_speech_timestamps(audio, VadOptions(threshold=0.3, min_silence_duration_ms=300, speech_pad_ms=100)):
        s, e = c["start"] / ff.SR, c["end"] / ff.SR
        if out and s - out[-1][1] <= gap:
            out[-1][1] = e
        else:
            out.append([s, e])
    return [tuple(x) for x in out]


def _hear(a, lo, hi, pad, prompt, name):
    off = max(0.0, lo - pad[0])
    segs, _ = load(name).transcribe(a[int(off * ff.SR):int((hi + pad[1]) * ff.SR)], language=C["spoken"], vad_filter=False, word_timestamps=True,
                                    beam_size=5, initial_prompt=prompt, condition_on_previous_text=False)
    out = []
    for s in segs:
        for w in s.words:
            t = re.sub(r"\s+", " ", w.word).strip()
            if t and w.end > w.start:
                out.append({"text": t, "start": round(off + float(w.start), 2), "end": round(off + float(w.end), 2), "p": round(float(w.probability), 2)})
    return out


def invented(ws):
    """Nothing, a phrase Whisper is known to make up, or a loop."""
    text = " ".join(w["text"] for w in ws)
    grams = [tuple(w["text"].lower() for w in ws[i:i + 3]) for i in range(len(ws) - 2)]
    return not ws or bool(JUNK.search(text)) or any(grams.count(g) >= 4 for g in set(grams))


def choose(tries):
    """The first confident try; else words that two tries agree on (they show as "not sure"); else None."""
    seen = set()
    for ws in tries:
        if invented(ws):
            continue
        text = re.sub(r"[^\w ]", "", " ".join(w["text"] for w in ws).lower())
        if sum(w["p"] for w in ws) / len(ws) >= 0.55 or text in seen:
            return ws
        seen.add(text)
    return None


def words(path, audio=None, name=C["whisper"]):
    """-> (words, stretches that could not be understood). Each stretch is transcribed on its own: in one go, Whisper
    pins the first word after a long pause ("Just" in "Just like that") to the end of the talking before the pause."""
    a = ff.audio(path) if audio is None else audio
    out, lost = [], []
    for lo, hi in stretches(a):
        said = " ".join(w["text"] for w in out[-30:])
        ws = choose([w for w in _hear(a, lo, hi, pad, f"{PROMPT} {said}".strip(), name) if not out or w["start"] >= out[-1]["end"] - 0.05]
                    for pad in PADS)
        if ws is None:
            lost.append((round(lo, 1), round(hi, 1)))
            continue
        # The first word tends to be stretched back into the silence before it.
        ws[0]["start"] = round(max(ws[0]["start"], min(lo - 0.1, ws[0]["end"] - 0.35)), 2)
        out += ws
    return out, lost
