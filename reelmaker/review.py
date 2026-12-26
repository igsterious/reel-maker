"""Local page to check and fix the reels. Listens on this computer only."""
import hashlib
import http.client
import json
import os
import re
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import cover, ff, logo, look, render

PAGE = Path(__file__).with_name("review.html")


def page_version():
    return hashlib.sha1(PAGE.read_bytes()).hexdigest()[:10]


VERSION = hashlib.sha1(b"".join(f.read_bytes() for f in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()[:10]
TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska", ".jpg": "image/jpeg"}
TEXT_KEYS = ["instagram", "tiktok", "youtube_title", "youtube_description"]


def clean(edit, plan):
    """Take only the editable fields from the page, checked."""
    dur, p = plan["duration"], dict(plan)
    num = lambda v, lo, hi: min(hi, max(lo, float(v)))
    p["words"] = [{**{k: w[k] for k in ("p", "fixed") if k in w}, "text": str(w["text"]).strip()[:80],
                   "start": num(w["start"], 0, dur), "end": num(w["end"], 0, dur)} for w in edit["words"][:3000] if str(w["text"]).strip()]
    sp = [{"start": num(s["start"], 0, dur), "end": num(s["end"], 0, dur), "speed": num(s["speed"], 1, 10), "kind": str(s.get("kind", "hand"))[:20]}
          for s in edit["speeds"][:100]]
    p["speeds"] = sorted((s for s in sp if s["end"] - s["start"] >= 0.1), key=lambda s: s["start"])
    c = edit["cover"]
    p["cover"] = {"time": num(c["time"], 0, max(0, dur - 0.1)), "text": str(c["text"])[:120],
                  "face_y": plan["cover"].get("face_y"), "y": None if c.get("y") is None else num(c["y"], 0.05, 0.95),
                  "size": None if c.get("size") is None else int(num(c["size"], 40, 260))}
    p["look"] = {**plan["look"], "strength": round(num(edit["look"]["strength"], 0, 1.5), 2)}
    g = edit["logo"]
    p["logo"] = {"at": g["at"] if g["at"] in logo.SPOTS else None, "color": "white" if g["color"] == "white" else "black", "width": int(num(g["width"], 120, 420)), "y": int(num(g.get("y") if g.get("y") is not None else logo.TOP, 30, 600))}
    h = edit["hook"]
    p["hook"] = {**plan["hook"], "on": False}
    if h.get("end") is not None:
        s = num(h["start"], 0, dur - 0.5)
        p["hook"].update(start=round(s, 2), end=round(num(h["end"], s + 0.5, min(dur, s + 3)), 2), on=bool(h["on"]))
    p["texts"] = {k: str(edit["texts"][k])[:5000] for k in TEXT_KEYS}
    p["approved"] = bool(edit.get("approved"))
    return p


class Store:
    def __init__(self, out):
        self.out, self.busy, self.errors, self.lock, self.gpu = out, set(), {}, threading.Lock(), threading.Semaphore(1)

    def folder(self, name):
        d = self.out / name
        if not re.fullmatch(r"[\w-]+", name) or not (d / "plan.json").is_file():
            raise KeyError(name)
        return d

    def plan(self, name):
        p = json.loads((self.folder(name) / "plan.json").read_text(encoding="utf8"))
        p.setdefault("hook", {"start": None, "end": None, "on": False, "twice": False})
        p.setdefault("logo", {"at": None, "color": "black", "width": logo.WIDTH, "y": logo.TOP})
        if "look" not in p:                              # made before the picture fix existed
            fix, needed = look.measure(look.sample(render.video(p), p["duration"]))
            p["look"] = {"fix": fix, "strength": 0.0, "needed": needed}
            self.save(name, p)
        return p

    def save(self, name, plan):
        f = self.folder(name) / "plan.json"
        t = f.with_suffix(".json.tmp")
        t.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf8")
        t.replace(f)

    def listing(self):
        r = []
        for f in sorted(self.out.glob("*/plan.json")):
            p = json.loads(f.read_text(encoding="utf8"))
            v = f.parent / "reel.mp4"
            r.append({"name": f.parent.name, "approved": p.get("approved", False), "notes": len(p["notes"]), "length": p.get("length"),
                      "busy": f.parent.name in self.busy, "error": self.errors.get(f.parent.name), "v": v.stat().st_mtime_ns // 1000000 if v.exists() else 0})
        return r

    def rerender(self, name, plan):
        with self.lock:
            if name in self.busy:
                return False
            self.busy.add(name)
        self.errors.pop(name, None)

        def work():
            try:
                with self.gpu:
                    plan["length"] = round(render.make(plan, self.folder(name)), 2)
                self.save(name, plan)
            except Exception as e:
                self.errors[name] = str(e)[-400:]
            finally:
                self.busy.discard(name)
        threading.Thread(target=work, daemon=True).start()
        return True


def handler(store, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def reply(self, code, body=b"", kind="application/json", extra=()):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in [("Content-Type", kind), ("Content-Length", len(body)), ("Cache-Control", "no-store"), *extra]:
                self.send_header(k, str(v))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def file(self, path):
            size, a, b = path.stat().st_size, 0, None
            m = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if m:
                a, b = int(m[1]), int(m[2]) if m[2] else None
            b = min(size - 1, b if b is not None else size - 1)
            if a > b:
                return self.reply(416, extra=[("Content-Range", f"bytes */{size}")])
            self.send_response(206 if m else 200)
            for k, v in [("Content-Type", TYPES.get(path.suffix.lower(), "application/octet-stream")), ("Accept-Ranges", "bytes"),
                         ("Content-Length", b - a + 1), ("Cache-Control", "no-store")] + ([("Content-Range", f"bytes {a}-{b}/{size}")] if m else []):
                self.send_header(k, str(v))
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(a)
                left = b - a + 1
                while left > 0 and (chunk := f.read(min(1 << 18, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_GET(self):
            self.route(self.get)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2_000_000:
                self.close_connection = True
                return self.reply(413, {"error": "too large"})
            self.body = self.rfile.read(n)              # always read it, or it would be taken for the next request
            self.route(self.post)

        def route(self, fn):
            if self.headers.get("Host") not in hosts:
                return self.reply(403, {"error": "local use only"})
            try:
                u = urlparse(self.path)
                fn([unquote(x) for x in u.path.strip("/").split("/")], parse_qs(u.query))
            except KeyError as e:
                self.reply(404, {"error": f"not found: {e}"})
            except (ConnectionError, TimeoutError):
                self.close_connection = True
            except Exception as e:
                self.reply(400, {"error": str(e)[-400:]})

        def get(self, p, q):
            if p == [""]:
                return self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if p == ["api", "reels"]:
                return self.reply(200, {"version": VERSION, "page": page_version(), "api": 4, "reels": store.listing()})
            if len(p) == 3 and p[:2] == ["api", "reel"]:
                pl = store.plan(p[2])
                pl["text_size"] = cover.text_size(pl["cover"]["text"], pl["cover"].get("size"))
                return self.reply(200, pl)
            if len(p) == 3 and p[0] == "media" and p[2] in ("reel.mp4", "cover.jpg"):
                return self.file(store.folder(p[1]) / p[2])
            if len(p) == 2 and p[0] == "source":
                return self.file(Path(render.video(store.plan(p[1]))))
            strength = lambda pl: {**pl["look"], "strength": min(1.5, max(0, float(q["k"][0])))}
            mark = lambda: logo.place({"at": q.get("at", [""])[0], "color": q["color"][0], "width": min(420, max(120, float(q["w"][0]))), "y": min(600, max(30, float(q.get("ly", [logo.TOP])[0])))})
            if len(p) == 2 and p[0] == "logopreview":
                pl = store.plan(p[1])
                im = cover.render(render.video(pl), min(max(0, float(q["t"][0])), pl["duration"] - 0.1), "", look=strength(pl), logo=mark())
                b = BytesIO()
                im.resize((405, 720)).save(b, "JPEG", quality=88)
                return self.reply(200, b.getvalue(), "image/jpeg")
            if len(p) == 2 and p[0] == "lookpreview":
                pl = store.plan(p[1])
                chain = look.chain(strength(pl))
                jpg = ff.run(["-ss", round(min(max(0, float(q["t"][0])), pl["duration"] - 0.1), 2), "-i", render.video(pl), "-frames:v", 1, "-filter_complex",
                              f"scale=360:640,format=yuv420p,split[a][b];[b]{chain or 'null'}[c];[a][c]hstack", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", 3, "-"])
                return self.reply(200, jpg, "image/jpeg")
            if len(p) == 2 and p[0] == "coverpreview":
                pl = store.plan(p[1])
                y, text = q.get("y", [""])[0], q.get("text", [""])[0][:120]
                size = int(min(260, max(40, float(q["size"][0])))) if q.get("size", [""])[0] else None
                im = cover.render(render.video(pl), min(max(0, float(q["t"][0])), pl["duration"] - 0.1), text,
                                  pl["cover"].get("face_y"), float(y) if y else None, size, strength(pl), mark())
                b = BytesIO()
                im.resize((540, 960)).save(b, "JPEG", quality=85)
                return self.reply(200, b.getvalue(), "image/jpeg", [("X-Text-Size", cover.text_size(text, size))])
            raise KeyError("/".join(p))

        def post(self, p, q):
            if self.headers.get("Origin", "").removeprefix("http://") not in hosts:
                return self.reply(403, {"error": "local use only"})
            if p == ["api", "quit"]:
                if store.busy:
                    return self.reply(409, {"error": "A reel is being made."})
                self.reply(200, {"ok": True})
                self.close_connection = True
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            body = json.loads(self.body)
            if len(p) == 3 and p[:2] == ["api", "reel"]:
                name, old = p[2], store.plan(p[2])
                if name in store.busy:
                    return self.reply(409, {"error": "This reel is still being made."})
                new = clean(body, old)
                changed = any(new[k] != old[k] for k in ("words", "speeds", "cover", "look", "hook", "logo"))
                store.save(name, {**new, "length": old.get("length")})
                if changed:
                    store.rerender(name, new)
                else:
                    t = new["texts"]
                    render.write_texts(t, store.folder(name))
                return self.reply(200, {"rendering": changed})
            raise KeyError("/".join(p))

    return H


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"          # on Windows, True would let two copies share the port
    daemon_threads = True


def take_port(out, port):
    """Start the server. An older copy of this page that is still open is asked to stop first."""
    for attempt in range(30):
        try:
            return Server(("127.0.0.1", port), handler(Store(out), port))
        except OSError:
            if attempt == 0:
                try:
                    host = f"localhost:{port}"
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    c.request("POST", "/api/quit", b"{}", {"Host": host, "Origin": f"http://{host}"})
                    if c.getresponse().status == 409:
                        print("An older check page is still making a reel. Try again when it is done.")
                        return None
                except OSError:
                    pass
            time.sleep(0.2)
    print(f"Port {port} is in use. Close the other check window, or use --port.")
    return None


def serve(out, port, browser=True):
    srv = take_port(out, port)
    if srv is None:
        return 1
    url = f"http://localhost:{port}"
    print(f"Review page: {url}  (Ctrl+C stops it)", flush=True)
    if browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
