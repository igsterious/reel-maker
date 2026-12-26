"""python -m unittest discover tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw  # noqa: E402

from reelmaker import captions, config, cover, hook, logo, look, plan, prep, render, review, speech, texts  # noqa: E402

plan.SPEED, texts.HOUSE, texts.MOST = 8.0, ["#ourchannel", "#ourshow"], 5            # the tests do not depend on your config.toml


def w(text, start, end):
    return {"text": text, "start": start, "end": end, "p": 1.0}


WORDS = [w("Hey", 0.2, 0.5), w("guys,", 0.5, 0.9), w("cap.", 1.0, 5.0), w("Just", 40.0, 40.3), w("like", 40.3, 40.5), w("that.", 40.5, 41.0)]


def track(gone=()):
    """Close until 6 s, away by 12 s, far until 30 s, back by 37 s."""
    t = np.arange(3, 42, 0.4)
    h = np.interp(t, [6, 12, 30, 37], [0.7, 0.1, 0.1, 0.7])
    for a, b in gone:
        h[(t >= a) & (t <= b)] = 0
    return np.stack([t, h, t * 0 + .5, h, t * 0 + 1], 1)


class Walks(unittest.TestCase):
    def test_walks_found_and_shot_kept(self):
        r = plan.find_walks(track(), WORDS, [(28.0, 40), (28.3, 26), (9.0, 14)], 42)
        self.assertEqual([k for *_, k in r["walks"]], ["away", "back"])
        (a0, a1, _), (b0, b1, _) = r["walks"]
        self.assertTrue(5.5 < a0 < 8 and 10.5 < a1 < 12.5, r)
        self.assertTrue(29.5 < b0 < 32 and 35 < b1 < 38, r)
        self.assertEqual(r["shots"], [(28.0, 28.3)])
        for s, e in r["waits"]:
            self.assertTrue(e <= 28.0 - 1.69 or s >= 28.3 + 1.19)

    def test_late_shot_is_never_sped_up(self):
        r = plan.find_walks(track(), WORDS, [(30.5, 40)], 42)
        for s, e, _ in r["walks"]:
            self.assertTrue(e <= 30.5 - 1.69 or s >= 30.5 + 1.19, r)

    def test_speech_is_never_sped_up(self):
        ws = WORDS[:3] + [w("windy", 8.0, 8.6)] + WORDS[3:]
        r = plan.find_walks(track(), ws, [(28.0, 40)], 42)
        for s, e, _ in r["walks"]:
            self.assertTrue(e <= 7.76 or s >= 8.84, r)

    def test_unclear_speech_is_never_sped_up(self):
        for s, e, _ in plan.find_walks(track(), WORDS, [(28.0, 40)], 42, [(8.0, 9.0)])["walks"]:
            self.assertTrue(e <= 8 or s >= 9)

    def test_invented_speech_is_dropped(self):
        p = lambda text, conf: [{**w(t, i, i + 1), "p": conf} for i, t in enumerate(text.split())]
        good, junk = p("With the quarter inch.", .9), p("Subtitles by Amara .org", .9)
        self.assertEqual(speech.choose([junk, good]), good)
        self.assertTrue(speech.invented(p("Thank you.", .9)))
        self.assertFalse(speech.invented(p("Thank you, guys.", .9)))
        self.assertEqual(speech.choose([p("With the", .3), p("Of a", .3), p("with the.", .3)]), p("with the.", .3))
        self.assertIsNone(speech.choose([junk, [], p("no no no no no no no no", .9), p("With the", .3)]))

    def test_walk_lasts_until_he_stops(self):
        """Slow last steps: 0.13 -> 0.10 between 12 and 14 s count as walking; so do the first steps back."""
        t = track()
        t[:, 1] = np.interp(t[:, 0], [6, 12, 14, 30, 32, 37], [0.7, 0.14, 0.1, 0.1, 0.14, 0.7])
        r = plan.find_walks(t, WORDS, [(25.0, 40)], 42)
        self.assertTrue(13 <= r["walks"][0][1] <= 14.8 and 29.4 <= r["walks"][1][0] <= 31, r)

    def test_nobody_walks(self):
        t = track()
        t[:, 1] = 0.7
        r = plan.find_walks(t, WORDS, [(28.0, 40)], 42)
        self.assertEqual(r["walks"], [])
        self.assertTrue(r["notes"])

    def test_out_of_frame_and_no_shot(self):
        self.assertEqual(len(plan.find_walks(track([(31, 33)]), WORDS, [(28.0, 40)], 42)["walks"]), 2)
        self.assertLess(plan.find_walks(track([(26.5, 28.5)]), WORDS, [(25.0, 40)], 42)["walks"][1][0], 27.5)
        self.assertIn("No shot", plan.find_walks(track(), WORDS, [], 42)["notes"][0])
        self.assertEqual(plan.find_walks(track([(0, 99)]), WORDS, [], 42)["walks"], [])
        self.assertEqual(plan.find_walks(None, [], [], 42)["walks"], [])

    def test_waiting_is_sped_up_but_not_the_shot(self):
        r = plan.find_walks(track(), WORDS, [(25.0, 40)], 42)
        sp = plan.speed_ups(r)
        self.assertEqual([s["kind"] for s in sp], ["away+wait", "wait+back"])
        self.assertTrue(all(s["speed"] == 8 and (s["end"] <= 23.31 or s["start"] >= 26.19) for s in sp), sp)
        self.assertTrue(all(a["end"] <= b["start"] for a, b in zip(sp, sp[1:])))
        self.assertEqual([s["kind"] for s in plan.speed_ups(plan.find_walks(track(), WORDS, [], 42))], ["away", "back"])
        self.assertIn("quieter hit", plan.find_walks(track(), WORDS, [(18.0, 40)], 42)["notes"][0])


class RawTakes(unittest.TestCase):
    def test_ends(self):
        self.assertEqual(prep.ends([w("Hey", 7.5, 8), w("guys.", 40, 41)], 50), (6.9, 42))
        self.assertEqual(prep.ends([w("Hey", 1.5, 2), w("guys.", 40, 41)], 43), (0.0, 43))      # nothing worth cutting
        self.assertEqual(prep.ends([], 43), (0.0, 43))

    def test_shift(self):
        ws, lost = prep.shift([w("a", 1, 2), w("Hey", 7.5, 8), w("guys.", 40, 41)], [(3, 4), (20, 21)], 6.9, 42)
        self.assertEqual([(x["text"], x["start"], x["end"]) for x in ws], [("Hey", .6, 1.1), ("guys.", 33.1, 34.1)])
        self.assertEqual(lost, [(13.1, 14.1)])

    def test_steady(self):
        self.assertEqual([prep.steady(x) for x in (30.01, 29.97, 57.9, 59.94, 25, 120)], [30, 30, 60, 60, 25, 60])

    def test_when_a_copy_is_needed(self):
        i = {"duration": 50, "width": 1080, "height": 1920, "rotated": False}
        self.assertFalse(prep.needed(i, 0.0, 50))
        for j, s in (({**i, "rotated": True}, 0.0), ({**i, "height": 3840}, 0.0), (i, 3.0)):
            self.assertTrue(prep.needed(j, s, 50))

    def test_shot_without_talking(self):
        r = plan.find_walks(None, [], [(6.8, 60)], 15)
        self.assertEqual((r["walks"], r["shots"]), ([], [(6.8, 6.8)]))


class Time(unittest.TestCase):
    def test_segments_and_mapping(self):
        s = plan.segments([{"start": 10, "end": 16, "speed": 3}, {"start": 2, "end": 4, "speed": 2}], 20)
        self.assertEqual(s, [(0, 2, 1), (2, 4, 2), (4, 10, 1), (10, 16, 3), (16, 20, 1)])
        self.assertAlmostEqual(plan.to_edited(20, s), 15)
        self.assertAlmostEqual(plan.to_edited(13, s), 10)

    def test_overlap_and_bounds(self):
        s = plan.segments([{"start": 1, "end": 5, "speed": 3}, {"start": 4, "end": 99, "speed": 2}], 10)
        self.assertEqual(s, [(0, 1, 1), (1, 5, 3), (5, 10, 2)])

    def test_atempo(self):
        self.assertEqual(render._atempo(3), "atempo=2,atempo=1.5")


class Captions(unittest.TestCase):
    def test_lines_stay_in_the_safe_width(self):
        ws = [w("We", 0, .2), w("don't", .2, .4), w("stop.", .4, .8), w("Extraordinarily", 1, 1.4), w("complicated", 1.4, 2)]
        cs = captions.cues(ws, [(0, 5, 1.0)])
        self.assertEqual([" ".join(x["text"] for x in c["words"]) for c in cs], ["We don't stop.", "Extraordinarily", "complicated"])
        say = lambda t: [" ".join(x["text"] for x in c["words"]) for c in captions.cues([w(x, i * .3, i * .3 + .3) for i, x in enumerate(t.split())], [(0, 60, 1.0)])]
        self.assertEqual(say("Hey guys, I'm gonna try this."), ["Hey guys,", "I'm gonna", "try this."])
        self.assertEqual(say("Take care, guys."), ["Take care, guys."])
        for a, b in zip(cs, cs[1:]):
            self.assertLessEqual(a["end"], b["start"])
        self.assertNotIn("{\\\\", captions.build_ass(ws, [(0, 5, 1.0)]))

    def test_no_article_or_preposition_at_the_end(self):
        say = lambda *ws: [" ".join(x["text"] for x in c["words"]) for c in captions.cues(list(ws), [(0, 60, 1.0)])]
        run = lambda t: say(*[w(x, i * .3, i * .3 + .3) for i, x in enumerate(t.split())])
        for t in ("I'm gonna try to hit a cap from the other side of the road with a marble.", "It is on the top of a very old wooden box in the middle of nowhere."):
            lines = run(t)
            self.assertEqual(" ".join(lines), t)
            self.assertFalse([l for l in lines[:-1] if captions.hangs(l.split()[-1])], lines)
        self.assertEqual(run("Where are you from?"), ["Where are", "you from?"])
        self.assertEqual(say(w("Shooting", 0, .4), w("from", .4, .7), w("twenty", 1.6, 2), w("steps.", 2, 2.4)), ["Shooting", "from twenty", "steps."])


class HitFirst(unittest.TestCase):
    def test_visible_change(self):
        rng, img = np.random.default_rng(0), np.full((384, 216, 3), 120, np.float32)
        still, trees = np.zeros_like(img), np.zeros_like(img)
        trees[:150] = 60
        gone, wind = img.copy(), img + rng.uniform(-25, 25, img.shape) * (trees > 0)
        gone[240:260, 100:120, 0] = 230
        self.assertGreater(hook.changed((img, still), (gone, still)), 5 * hook.changed((img, trees), (wind, trees)) + 5)

    def test_only_shot_and_none(self):
        self.assertEqual(hook.pick(None, [(20.0, 20.3)], 60), [19.3, 20.9])
        self.assertEqual(hook.pick(None, [(0.2, 9.0)], 60), [0.0, 1.8])
        self.assertIsNone(hook.pick(None, [], 60))

    def test_copied_opening(self):
        rng = np.random.default_rng(1)
        a = rng.normal(0, .1, 16000 * 20).astype(np.float32)
        self.assertLess(hook.repeats(a)[0], .2)
        a[16000 * 12:16000 * 14] = a[:16000 * 2]
        alike, at = hook.repeats(a)
        self.assertGreater(alike, .9)
        self.assertAlmostEqual(at, 12.15, 1)

    def test_page_edit_is_checked(self):
        p = {"duration": 30, "cover": {}, "look": {"fix": {"black": 0, "white": 1, "gamma": 1}, "strength": 0}, "hook": {"start": None, "end": None, "on": False, "twice": True}}
        e = {"words": [], "speeds": [], "cover": {"time": 1, "text": ""}, "texts": dict.fromkeys(review.TEXT_KEYS, ""), "look": {"strength": 9, "fix": "x"}, "logo": {"at": "nowhere", "color": "pink", "width": 9999}, "hook": {"start": 28, "end": 99, "on": True}}
        r = review.clean(e, p)
        self.assertEqual(r["look"], {**p["look"], "strength": 1.5})
        self.assertEqual(r["logo"], {"at": None, "color": "black", "width": 420, "y": 110})
        self.assertEqual(r["hook"], {"start": 28, "end": 30, "on": True, "twice": True})
        self.assertFalse(review.clean({**e, "hook": {"start": None, "end": None, "on": True}}, p)["hook"]["on"])


class Logo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """A made-up logo: black block, green ball."""
        cls.tmp = tempfile.TemporaryDirectory()
        im = Image.new("RGBA", (460, 400))
        d = ImageDraw.Draw(im)
        d.rectangle((20, 160, 440, 380), fill="black")
        d.ellipse((160, 10, 300, 150), fill="#57B030")
        cls.real, logo.FILE = logo.FILE, Path(cls.tmp.name) / "logo.png"
        im.save(logo.FILE)
        logo.art.cache_clear()

    @classmethod
    def tearDownClass(cls):
        logo.FILE = cls.real
        logo.art.cache_clear()
        cls.tmp.cleanup()

    sky, night = np.full((4, 192, 108, 3), 190, np.uint8), np.full((4, 192, 108, 3), 15, np.uint8)

    def test_place_and_colour(self):
        none = [[]] * 4
        self.assertEqual(logo.decide(self.sky, none, none, []), ("top left", "black"))
        self.assertEqual(logo.decide(self.night, none, none, []), ("top left", "white"))
        face = [(80, 150, 300, 400)]
        self.assertEqual(logo.decide(self.sky, [face, face, [], []], none, [])[0], "top right")
        self.assertEqual(logo.decide(self.sky, none, none, [(120, 150, 180, 210)])[0], "top right")
        self.assertEqual(logo.decide(self.sky, [[], [], [], []], none, [(300, 180, 360, 240)])[0], "top left")       # beside the target, not on it

    def test_stays_in_the_corner(self):
        for spot in logo.SPOTS:
            x0, y0, x1, y1 = logo.box(spot)
            self.assertTrue(x0 >= 40 and x1 <= 1040 and y0 >= 100, spot)
        self.assertEqual(logo.place({"at": "top left", "y": 200})[2], 200 - logo.HALO)

    def test_white_version_keeps_the_colours(self):
        a, b = (np.array(logo.art(w)).reshape(-1, 4) for w in (False, True))
        full = (a[:, 3] == 255) & (b[:, 3] == 255)
        dark, green = full & (a[:, :3].max(1) < 20), full & (a[:, 1] > a[:, 0].astype(int) + 60)
        self.assertTrue(dark.sum() > 2000 and (b[dark, :3] > 230).all())
        self.assertTrue(green.sum() > 1000 and (a[green, :3] == b[green, :3]).mean() > .95)
        self.assertIsNone(logo.place({"at": None}))
        self.assertIsNone(logo.place(None))
        there, logo.FILE = logo.FILE, Path("no such file.png")
        self.assertIsNone(logo.place({"at": "top left"}))
        logo.FILE = there

    def test_slow_times(self):
        t = plan.slow_times([{"start": 10, "end": 50, "speed": 8}], 60, 10)
        self.assertEqual((len(t), t[0], t[-1]), (10, 1.0, 59.0))
        self.assertFalse([x for x in t if 10 <= x < 50])


class Look(unittest.TestCase):
    def test_which_clips_need_it(self):
        ramp = lambda lo, hi, power=1.0: np.repeat((lo + (hi - lo) * np.linspace(0, 1, 192 * 108).reshape(1, 192, 108, 1) ** power), 3, 3).astype(np.uint8)
        self.assertFalse(look.measure(ramp(3, 250))[1])
        self.assertTrue(look.measure(ramp(40, 215))[1])               # milky
        self.assertTrue(look.measure(ramp(5, 225, 2.0))[1])           # dusk
        self.assertFalse(look.measure(ramp(0, 180, 4.0))[1])          # night, dark on purpose
        self.assertFalse(look.measure(ramp(0, 5))[1])
        for r in (ramp(3, 250), ramp(0, 5), ramp(40, 215)):
            json.dumps(look.measure(r))                               # ends up in plan.json

    def test_chain(self):
        fix = {"black": .1, "white": .9, "gamma": 1.2}
        self.assertEqual(look.chain({"fix": fix, "strength": 0}), "")
        self.assertEqual(look.chain(None), "")
        self.assertIn("/0.8000,0,1),0.8333", look.chain({"fix": fix, "strength": 1}))


class Cover(unittest.TestCase):
    def test_text_size(self):
        self.assertEqual(cover.text_size("lucky shot", 60), 60)
        self.assertEqual(cover.text_size("lucky shot", 200), 200)
        self.assertLess(cover.text_size("extraordinarily", 260), 200)
        self.assertEqual(cover._fit("OPENING \nA TIC TAC \nBOX", 152), (152, ["OPENING", "A TIC TAC", "BOX"]))
        self.assertEqual(cover._fit("OPENING A TIC TAC BOX", 152)[1], ["OPENING", "A TIC TAC", "BOX"])
        for t in ("HITTING A CAP FROM 20 STEPS WITH A MARBLE", "SHOT AT THE CAP ON A BEER BOTTLE"):
            self.assertFalse([l for l in cover._fit(t)[1][:-1] if captions.hangs(l.split()[-1])])
        self.assertLessEqual(len(cover._fit("EXTREMELY WINDY BOTTLE CAP SHOT")[1]), 3)


class Settings(unittest.TestCase):
    def test_config(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "config.toml"
            self.assertEqual(config.load(f)["speed"], 8)               # no file: the defaults
            f.write_text('hashtags = ["a", "#b", " "]\nout = "/reels"', encoding="utf8")
            c = config.load(f)
            self.assertEqual((c["hashtags"], c["whisper"]), (["#a", "#b"], "large-v3"))
            for bad in ("sped = 3", "speed = 50", 'highlight = "green"'):
                f.write_text(bad, encoding="utf8")
                self.assertRaises(SystemExit, config.load, f)
        self.assertRegex(captions.BOX, r"^&H[0-9A-F]{6}&$")


class Fixes(unittest.TestCase):
    def test_our_hashtags(self):
        self.assertEqual(texts.tagged("Nice shot.\n\n#OurShow #slingshot"), "Nice shot.\n\n#ourchannel #ourshow #slingshot")
        self.assertEqual(texts.tagged("Nice shot 🎯#a #b #c #d #e", " "), "Nice shot 🎯 #ourchannel #ourshow #a #b #c")
        self.assertEqual(texts.tagged("No tags at all"), "No tags at all\n\n#ourchannel #ourshow")
        self.assertEqual(texts.tagged("A #slingshot shot\n#a #b #c"), "A #slingshot shot\n\n#ourchannel #ourshow #a #b")
        self.assertEqual(texts.tagged(""), "#ourchannel #ourshow")

    def test_no_hashtags_of_our_own(self):
        texts.HOUSE = []
        self.assertEqual(texts.tagged("Nice shot. #a #b"), "Nice shot.\n\n#a #b")
        self.assertEqual(texts.tagged("No tags"), "No tags")
        texts.HOUSE = ["#ourchannel", "#ourshow"]

    def test_prompt(self):
        p = texts.fill({"channel": "darts", "language": "English", "hashtags": "", "post": "{{words}} {x}", "about": "a", "words": "[0]Hey"})
        self.assertIn("<post>{{words}} {x}</post>", p)                 # what is filled in is not filled in again
        self.assertIn("<words>[0]Hey</words>", p)
        self.assertNotIn("{{channel}}", p)

    def test_fix(self):
        r = texts.apply_fixes(WORDS, [{"first": 2, "last": 2, "text": "beer cap."}, {"first": 99, "last": 99, "text": "x"}])
        self.assertEqual([x["text"] for x in r][:4], ["Hey", "guys,", "beer", "cap."])
        self.assertEqual((r[2]["start"], r[3]["end"], r[2]["fixed"]), (1.0, 5.0, "cap."))
        self.assertEqual(WORDS[2]["text"], "cap.")
        self.assertEqual(texts.apply_fixes(WORDS, [{"first": 1, "last": 1, "text": "folks"}])[1]["text"], "folks,")


if __name__ == "__main__":
    unittest.main()
