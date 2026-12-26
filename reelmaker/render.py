"""plan -> reel.mp4 + cover.jpg + description.txt"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import captions, cover, ff, logo, look, plan as planner

W, H = 1080, 1920
FPS = 30                # the most; smoother phone footage is thinned out to this
LUFS, PEAK = -14, -3.0
MAX_GAIN = 26           # dB; more would only lift the wind


def _atempo(k):
    out = []
    while k > 2:
        out.append("atempo=2")
        k /= 2
    return ",".join(out + [f"atempo={k:.6g}"])


def _inputs(src, hook):
    """The clip, and a second time the piece that opens the reel."""
    src = Path(src).resolve()
    return ["-i", src, *(["-ss", f"{hook[0]:.3f}", "-t", f"{hook[1] - hook[0] + 0.2:.3f}", "-i", src] if hook else [])]


def _audio_graph(segs, intro, audio, opening=0.0):
    if not audio:
        return f"anullsrc=r=48000:cl=stereo,atrim=0:{intro + opening + sum((e - s) / k for s, e, k in segs):.3f}[mix]"
    n = len(segs)
    g = [f"[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit={n}" + "".join(f"[a{i}]" for i in range(n))]
    for i, (s, e, k) in enumerate(segs):
        g.append(f"[a{i}]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS" + (f",{_atempo(k)}" if k > 1 else "") + f"[b{i}]")
    if opening:
        g.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,apad,atrim=0:{opening:.4f},"
                 f"afade=t=in:d=0.02,afade=t=out:st={opening - 0.04:.3f}:d=0.04[h]")
    g.append(("[h]" if opening else "") + "".join(f"[b{i}]" for i in range(n)) + f"concat=n={n + bool(opening)}:v=0:a=1,adelay={round(intro * 1000)}:all=1[mix]")
    return ";".join(g)


def _loudness(inputs, graph, chain=""):
    p = subprocess.run([ff.FFMPEG, "-hide_banner", "-nostdin", *map(str, inputs), "-vn", "-filter_complex",
                        graph + f";[mix]{chain}loudnorm=I={LUFS}:print_format=json[o]", "-map", "[o]", "-f", "null", "-"], capture_output=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p.stderr.decode("utf8", "replace"))
    v = float(json.loads(m[0])["input_i"]) if m else float("-inf")
    return v if v > -70 else None


def _level(inputs, graph):
    """Gain to reach LUFS, with a limiter that catches the shots (they are far louder than the talking)."""
    got = _loudness(inputs, graph)
    if got is None:
        return "anull"
    # Limited at four times the rate, or a very sharp shot still peaks between the samples.
    chain = lambda g: f"volume={g:.2f}dB,aresample=192000,alimiter=limit={10 ** (PEAK / 20):.4f}:attack=1:release=60:level=false,aresample=48000"
    gain = min(MAX_GAIN, LUFS - got)
    for _ in range(4):                      # once the limiter holds the shots down, the talking can come up
        after = _loudness(inputs, graph, chain(gain) + ",")
        if after is None or abs(LUFS - after) < 0.5 or (gain >= MAX_GAIN and after < LUFS):
            break
        gain = min(MAX_GAIN, gain + LUFS - after)
    return chain(gain)


def video(plan):
    """The clip to work with: the working copy, if one was made."""
    return plan.get("video") or plan["source"]


def make(plan, out_dir):
    out, src = Path(out_dir), video(plan)
    info = ff.probe(src)
    segs = planner.segments(plan["speeds"], info["duration"])
    c, intro, fps = plan["cover"], float(plan.get("intro", 0.1)), min(info["fps"], FPS)
    intro = round(intro * fps) / fps
    h = plan.get("hook") or {}
    hook = (h["start"], h["end"]) if h.get("on") and h.get("end") else None
    opening = round((hook[1] - hook[0]) * fps) / fps if hook else 0.0
    inputs = _inputs(src, hook)
    mark = logo.place(plan.get("logo"))
    img = cover.render(src, c["time"], c["text"], c.get("face_y"), c.get("y"), c.get("size"), plan.get("look"), mark)
    img.save(out / "cover.jpg", quality=93)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        tmp = Path(tmp)
        (tmp / "subs.ass").write_text(captions.build_ass(plan["words"], segs, intro + opening), encoding="utf8")
        img.save(tmp / "cover.png")
        if mark:
            mark[0].save(tmp / "logo.png")
        (tmp / "font.ttf").write_bytes(captions.FONT_FILE.read_bytes())
        n = len(segs)
        fix = look.chain(plan.get("look"))
        frame = f"fps={fps:g},scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,{fix + ',' if fix else ''}pad={W}:{H}:-1:-1,setsar=1"
        g = [f"[0:v]{frame},split={n}" + "".join(f"[v{i}]" for i in range(n))]
        if hook:
            g.append(f"[1:v]setpts=PTS-STARTPTS,{frame},trim=end_frame={round(opening * fps)},setpts=PTS-STARTPTS[h]")
        for i, (s, e, k) in enumerate(segs):
            g.append(f"[v{i}]trim={s:.3f}:{e:.3f},setpts=(PTS-STARTPTS)/{k:g}[w{i}]")
        g.append(("[h]" if hook else "") + "".join(f"[w{i}]" for i in range(n)) + f"concat=n={n + bool(hook)}:v=1:a=0,fps={fps:g},tpad=start_duration={intro:.4f}:start_mode=clone,"
                 f"subtitles=filename=subs.ass:fontsdir=.[sub]")
        g.append(f"[sub][{1 + bool(hook)}:v]overlay=0:0:enable='lt(t,{intro:.4f})'"
                 + (f"[c];[c][{2 + bool(hook)}:v]overlay={mark[1]}:{mark[2]}:enable='gte(t,{intro:.4f})'" if mark else "") + ",format=yuv420p[vout]")
        ag = _audio_graph(segs, intro, info["audio"], opening)
        g.append(ag + f";[mix]{_level(inputs, ag) if info['audio'] else 'anull'}[aout]")
        ff.encode([*inputs, "-i", "cover.png", *(["-i", "logo.png"] if mark else []), "-filter_complex", ";".join(g), "-map", "[vout]", "-map", "[aout]"],
                  ["-preset", "p5", "-rc", "vbr", "-cq", 20, "-b:v", "0", "-maxrate", "16M", "-bufsize", "32M"], ["-preset", "medium", "-crf", 19],
                  ["-g", round(fps),      # a full picture every second, so the check page can jump quickly
                   "-c:a", "aac", "-b:a", "192k", "-map_metadata", -1,       # nothing from the clip's own tags, such as a place, gets published
                   "-movflags", "+faststart", "-shortest"], "reel.mp4", tmp)
        (tmp / "reel.mp4").replace(out / "reel.mp4")
    write_texts(plan["texts"], out)
    plan["rendered"] = {"speeds": [dict(s) for s in plan["speeds"]], "intro": round(intro, 4), "hook": [hook[0], round(hook[0] + opening, 4)] if hook else None}      # what reel.mp4 shows, while plan["speeds"] may be edited further
    return intro + opening + planner.to_edited(info["duration"], segs)


def write_texts(t, out):
    (Path(out) / "description.txt").write_text(
        f"INSTAGRAM\n{t['instagram']}\n\n\nTIKTOK\n{t['tiktok']}\n\n\nYOUTUBE TITLE\n{t['youtube_title']}\n\n"
        f"YOUTUBE DESCRIPTION\n{t['youtube_description']}\n", encoding="utf8")
