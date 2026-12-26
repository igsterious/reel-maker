"""Settings from config.toml, with a default for everything that is left out."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {"out": "reels", "channel": "short trick-shot videos", "spoken": "en", "posts_in": "English", "hashtags": [], "most_hashtags": 5, "vocabulary": "",
            "speed": 8, "logo": "assets/logo.png", "highlight": "#57B030", "whisper": "large-v3", "claude_model": "sonnet"}


def load(path=ROOT / "config.toml"):
    given = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    odd = set(given) - set(DEFAULTS)
    if odd:
        raise SystemExit(f"config.toml: unknown setting {', '.join(sorted(odd))}")
    c = {**DEFAULTS, **given}
    if not (isinstance(c["highlight"], str) and len(c["highlight"]) == 7 and c["highlight"][0] == "#"):
        raise SystemExit('config.toml: highlight must look like "#57B030"')
    if not 1 < float(c["speed"]) <= 10:
        raise SystemExit("config.toml: speed must be above 1 and at most 10")
    c["hashtags"] = ["#" + t.strip().lstrip("#") for t in c["hashtags"] if t.strip("# ")]
    c["out"], c["logo"] = ROOT / Path(c["out"]).expanduser(), ROOT / Path(c["logo"]).expanduser()
    return c


C = load()


def device():
    """"cuda" with an NVIDIA card, else "cpu"."""
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"
