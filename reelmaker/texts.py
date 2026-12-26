"""Fix misheard words and draft the cover text and post descriptions with Claude (it gets the transcript, the original post and your note, nothing else)."""
import json
import os
import re
import shutil
import subprocess

from .config import C, ROOT

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["word_fixes", "cover_text", "instagram", "tiktok", "youtube_title", "youtube_description"],
    "properties": {
        "word_fixes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["first", "last", "text"],
            "properties": {"first": {"type": "integer"}, "last": {"type": "integer"}, "text": {"type": "string"}}}},
        **{k: {"type": "string"} for k in ["cover_text", "instagram", "tiktok", "youtube_title", "youtube_description"]}},
}

HOUSE = C["hashtags"]              # on every post, first
MOST = int(C["most_hashtags"])


def tagged(text, gap="\n\n"):
    """The text with our own hashtags first in the closing row, and never more than the apps allow."""
    row = re.search(r"(?:\s*#\w+)+\s*$", text)
    body = (text[:row.start()] if row else text).strip()
    used, tags = {t.lower() for t in re.findall(r"#\w+", body)}, []
    for t in HOUSE + (re.findall(r"#\w+", row[0]) if row else []):
        if t.lower() not in used:
            used.add(t.lower())
            tags.append(t)
    inside = len(re.findall(r"#\w+", body))
    return (body + gap + " ".join(tags[:max(1, MOST - inside)])).strip()


def fill(values):
    """The prompt from prompts/post-texts.md with the {{names}} filled in, in one go: what is filled in is never searched again."""
    text = (ROOT / "prompts" / "post-texts.md").read_text(encoding="utf-8-sig")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m[1], m[0]), text)


def fallback(post):
    line = re.sub(r"#\S+|[^\w\s',.!?&-]", "", (post or "").split("\n")[0]).strip(" .,")
    return {"word_fixes": [], "cover_text": line[:40], "instagram": post, "tiktok": " ".join(post.split()),
            "youtube_title": line[:70], "youtube_description": post}


def draft(post, words, about="", model=C["claude_model"]):
    """-> (texts, note or None). Never fails: without Claude the original post text is used."""
    got, note = _draft(post, words, about, model)
    return {**got, "instagram": tagged(got["instagram"]), "tiktok": tagged(got["tiktok"], " "), "youtube_description": tagged(got["youtube_description"])}, note


def _draft(post, words, about, model):
    exe = shutil.which("claude")
    if not exe:
        return fallback(post or about), "Claude was not available, so write the cover and post texts yourself (the original post is filled in if there was one)."
    prompt = fill({"channel": C["channel"], "language": C["posts_in"], "hashtags": ", starting with " + " ".join(HOUSE) if HOUSE else "", "post": post or "(none)", "about": about or "(none)",
                   "words": " ".join(f"[{i}]{w['text']}" for i, w in enumerate(words)) or "(no speech)"})
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDECODE")}
    try:
        p = subprocess.run([exe, "-p", "--safe-mode", "--strict-mcp-config", "--tools", "", "--no-session-persistence", "--model", model,
                            "--output-format", "json", "--json-schema", json.dumps(SCHEMA)],
                           input=prompt, capture_output=True, text=True, encoding="utf8", timeout=150, env=env)
        r = json.loads(p.stdout)
        got = r.get("structured_output") or json.loads(re.search(r"\{.*\}", r["result"], re.S)[0])
        return {k: got[k] for k in SCHEMA["required"]}, None
    except Exception as e:  # the reel must still come out
        return fallback(post or about), f"Claude could not write the texts ({type(e).__name__}), so write them yourself (the original post is filled in if there was one)."


def apply_fixes(words, fixes):
    """Replace word ranges, keeping the timing. A changed word is marked `fixed` with what was heard."""
    out = [dict(w) for w in words]
    for f in sorted(fixes, key=lambda f: -f["first"]):
        a, b, new = f["first"], f["last"], f["text"].split()
        if not (0 <= a <= b < len(out)) or b - a > 5 or not new:
            continue
        heard = " ".join(w["text"] for w in out[a:b + 1])
        if heard == " ".join(new):
            continue
        if heard[-1] in ".,!?" and new[-1][-1] not in ".,!?":
            new[-1] += heard[-1]
        s, e = out[a]["start"], out[b]["end"]
        if len(new) == b - a + 1:
            rep = [{**out[a + i], "text": t} for i, t in enumerate(new)]
        else:
            step = (e - s) / len(new)
            rep = [{"text": t, "start": round(s + i * step, 2), "end": round(s + (i + 1) * step, 2), "p": 1.0} for i, t in enumerate(new)]
        for r in rep:
            r["fixed"] = heard
        out[a:b + 1] = rep
    return out
