"""Reel maker: raw clip in, finished reel + cover + descriptions out.

  python reel.py make clip.mp4 folder/ ...   make reels (skips clips already made; --redo starts them over)
  python reel.py make --list clips.txt       the same for a list: clip, folder name, what it shows, 12.5-60 (tabs between; only the clip is needed)
  python reel.py review                      open the page to check and fix them
  python reel.py doctor                      check that everything it needs is installed
"""
import argparse
import datetime
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reelmaker import config, cover, ff, hook, logo, look, motion, plan as planner, prep, render, speech, texts

VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}


def original_post(path):
    """The text it was posted with before, if there is one: a .txt beside the clip, with the clip's name."""
    side = path.with_suffix(".txt")
    return side.read_text(encoding="utf-8-sig").strip() if side.exists() else ""


def slug(path):
    return re.sub(r"[^\w-]+", "-", path.stem).strip("-")[:80] or "clip"


def save(plan, folder):
    tmp = folder / "plan.json.tmp"
    tmp.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf8")
    tmp.replace(folder / "plan.json")


def analyse(path, folder, keep=None):
    """Everything that needs the models. keep = (start, end) of the part to use, found from the talking when not given."""
    info, original = ff.probe(path), path
    ws, lost = speech.words(path) if info["audio"] else ([], [])
    start, end = keep or prep.ends(ws, info["duration"])
    if prep.needed(info, start, end):
        path = folder / "cut.mp4"
        prep.copy(original, info, start, end, path)
        (ws, lost), info = prep.shift(ws, lost, start, end), ff.probe(path)
    a = ff.audio(path) if info["audio"] else None
    q = planner.silences(ws, info["duration"])
    if q:
        tr = motion.track_person(path, max(0, q[0][0] - 2), min(info["duration"], q[-1][1] + 2))
        clicks = motion.transients(a)
        found = planner.find_walks(tr, ws, clicks, info["duration"], lost)
        quiet = None if found["shots"] else hook.quiet_shot(path, clicks, found.get("waits", []), info["duration"])
        if quiet:
            found = planner.find_walks(tr, ws, [(quiet, 99.0)], info["duration"], lost)
            found["notes"].append(f"The shot at {quiet:.0f} s of the clip is hard to hear; it was found because something disappears there.")
    else:
        found = planner.find_walks(None, ws, motion.transients(a) if a is not None else [], info["duration"])
    open_with = hook.pick(path, found["shots"], info["duration"])
    twice = a is not None and hook.already_there(path, a)
    fix, needed = look.measure(look.sample(path, info["duration"]))
    t, face = cover.pick_frame(path, ws, info["duration"])
    speeds, style = planner.speed_ups(found), {"fix": fix, "strength": 1.0 if needed else 0.0, "needed": needed}
    at, color = logo.choose(path, planner.slow_times(speeds, info["duration"]), open_with, style) if logo.FILE.exists() else (None, "black")
    notes = found["notes"]
    if start > 0 or end < ff.probe(original)["duration"]:
        notes.append(f"Only {start:.0f}-{end:.0f} s of the original is used; the rest is before and after the talking." if keep is None else f"Only {start:.0f}-{end:.0f} s of the original is used.")
    for s, e in lost:
        notes.append(f"Something is said (or there is noise) at {s:.0f}-{e:.0f} s of the original that could not be understood, so it has no subtitles.")
    if not ws:
        notes.append("No speech was found, so there are no subtitles.")
    if face is None:
        notes.append("No face was clear enough for the cover. Check the cover picture.")
    if info["width"] >= info["height"]:
        notes.append("This clip is not portrait, so it has bars above and below.")
    return {"source": str(original.resolve()), **({"video": str(path.resolve())} if path != original else {}), "duration": info["duration"], "size": [info["width"], info["height"]], "words": ws,
            "speeds": speeds, "logo": {"at": at, "color": color, "width": logo.WIDTH, "y": logo.TOP},
            "hook": {"start": open_with[0] if open_with else None, "end": open_with[1] if open_with else None, "on": bool(open_with) and not twice, "twice": twice},
            "look": style,
            "shots": found["shots"], "waits": found.get("waits", []), "cover": {"time": t, "text": "", "face_y": face, "y": None},
            "intro": 0.1, "notes": notes, "approved": False}


def finish(plan, folder, post, about=""):
    """Texts and rendering; runs beside the next clip's analysis."""
    tx, note = texts.draft(post, plan["words"], about)
    plan["words"] = texts.apply_fixes(plan["words"], tx.pop("word_fixes"))
    plan["cover"]["text"] = tx.pop("cover_text")
    plan["texts"], plan["post"] = tx, post
    if note:
        plan["notes"].append(note)
    plan["length"] = round(render.make(plan, folder), 2)
    plan["made"] = datetime.datetime.now().isoformat(timespec="seconds")
    save(plan, folder)
    return plan


def read_list(path):
    """Lines of: clip, folder name, what it shows, start-end. Tabs between them."""
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            c, name, about, keep = ([x.strip() for x in line.split("\t")] + [""] * 3)[:4]
            rows.append((Path(c), re.sub(r"[^\w-]+", "-", name).strip("-"), about, tuple(map(float, keep.split("-"))) if keep else None))
    return rows


def make(args):
    clips = []
    for p in map(Path, args.clips):
        clips += [(f, "", "", None) for f in (sorted(f for f in p.iterdir() if f.suffix.lower() in VIDEO) if p.is_dir() else [p])]
    if args.list:
        clips += read_list(Path(args.list))
    out, t0, jobs, bad = Path(args.out), time.time(), [], 0
    todo = []
    for c, name, about, keep in clips:
        name = name or slug(c)
        d = out / name
        if (d / "plan.json").exists():
            same = json.loads((d / "plan.json").read_text(encoding="utf8"))["source"] == str(c.resolve())
            if same and not args.redo:
                print(f"already made: {d.name}")
                continue
            if not same:
                d = out / f"{name}-{c.stem[-6:]}"
        todo.append((c, d, about, keep))
    todo = todo[:args.limit]
    with ThreadPoolExecutor(2) as pool:
        for c, d, about, keep in todo:
            t = time.time()
            d.mkdir(parents=True, exist_ok=True)
            try:
                p = analyse(c, d, keep)
            except Exception as e:
                bad += 1
                print(f"FAILED {c.name}: {e}", file=sys.stderr, flush=True)
                continue
            print(f"analysed {d.name} in {time.time() - t:.0f} s", flush=True)
            jobs.append((d, pool.submit(finish, p, d, original_post(c), about)))
        for d, j in jobs:
            try:
                p = j.result()
                print(f"done {d.name}: {p['duration']:.0f} s -> {p['length']:.0f} s" + "".join(f"\n   ! {n}" for n in p["notes"]), flush=True)
            except Exception as e:
                bad += 1
                print(f"FAILED {d.name}: {e}", file=sys.stderr, flush=True)
    print(f"{len(todo) - bad} reels in {time.time() - t0:.0f} s -> {out}")
    return 1 if bad else 0


def doctor():
    """Says what is there and what is missing, in words a person (or their Claude) can act on."""
    import importlib.util
    import shutil
    fine = True
    def line(ok, text, need=True):
        nonlocal fine
        fine &= bool(ok) or not need
        print(("ok       " if ok else "MISSING  " if need else "optional ") + text)
    line(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]} (3.11 or newer)")
    gone = [p for p, m in {"torch": "torch", "torchvision": "torchvision", "faster-whisper": "faster_whisper", "scipy": "scipy", "Pillow": "PIL", "fonttools": "fontTools", "numpy": "numpy"}.items() if not importlib.util.find_spec(m)]
    line(not gone, "Python packages" + (": pip install " + " ".join(gone) if gone else ""))
    has = ff.there()
    line(has, f"ffmpeg ({ff.FFMPEG})" if has else "ffmpeg: install it, or put it in the bin folder")
    if has:
        line(ff.subtitles(), "ffmpeg can draw subtitles" if ff.subtitles() else "this ffmpeg cannot draw subtitles: get a build with libass")
        print("         videos are encoded with", ff.encoder())
    if not gone:
        gpu = config.device() == "cuda"
        line(gpu, "NVIDIA graphics card, used for the models" if gpu else 'no NVIDIA graphics card: it works, only slowly. Set whisper = "small" in config.toml.', need=False)
    line(shutil.which("claude"), "Claude Code, for the texts" if shutil.which("claude") else "Claude Code is not installed: you write the cover and post texts yourself on the page", need=False)
    line(logo.FILE.exists(), f"logo ({logo.FILE})" if logo.FILE.exists() else "no logo file, so the reels have no logo", need=False)
    print("Ready." if fine else "Not ready yet.")
    return 0 if fine else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("clips", nargs="*")
    m.add_argument("--list")
    m.add_argument("--redo", action="store_true")
    m.add_argument("--limit", type=int)
    r = sub.add_parser("review")
    r.add_argument("--port", type=int, default=8766)
    r.add_argument("--no-browser", action="store_true")
    sub.add_parser("doctor")
    for s in (m, r):
        s.add_argument("--out", default=str(config.C["out"]))
    a = ap.parse_args()
    if a.cmd == "doctor":
        return doctor()
    if not ff.there():
        sys.exit("ffmpeg was not found. Run: python reel.py doctor")
    if a.cmd == "make":
        return make(a)
    from reelmaker import review
    return review.serve(Path(a.out), a.port, not a.no_browser)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8", errors="replace")
    sys.stderr.reconfigure(encoding="utf8", errors="replace")
    sys.exit(main())
