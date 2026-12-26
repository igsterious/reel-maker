# Reel maker

A raw phone clip goes in. A finished vertical reel, a cover and the post texts come out. You check everything on a page on your own computer, and nothing gets posted.

![The check page: the finished reel on the left, every decision the tool made on the right](docs/img/check-page.jpg)

## Which clips it fits

It was built for trick shots that all run the same way:

**talk to the camera → walk away → do the trick → walk back → sign off**

It should suit anything with that shape and an audible hit: darts, archery, basketball, golf, throwing things into other things. For clips with another shape (cooking, talking heads, travel), the subtitles, cover, logo and texts still work, but the cutting rules won't. In that case, treat this as a starting point and see [docs/build-your-own.md](docs/build-your-own.md).

## What it does

1. Cuts the camera handling off both ends.
2. Speeds up the walking and waiting, never the talking and never the hit.
3. Puts the hit first, so the reel opens with it.
4. Adds subtitles with the spoken word lit up, clear of the app buttons.
5. Lifts dark or milky footage, and leaves good footage alone.
6. Picks a cover frame with a clear face and puts the title where the face is not.
7. Puts your logo in the better top corner, in black or white lettering.
8. Drafts the cover title and posts for Instagram, TikTok and YouTube.

How it decides each of these is in [docs/how-it-works.md](docs/how-it-works.md).

## Set it up

**With Claude Code (easiest).** Download this folder, open it in Claude Code and write:

> Set this up on my computer and test it with one of my clips.

Claude reads [CLAUDE.md](CLAUDE.md) and knows what to do.

**By hand:**

1. Install Python 3.11 or newer.
2. Install ffmpeg:
   - Windows: `winget install Gyan.FFmpeg`
   - Mac: `brew install ffmpeg-full`, then run `mkdir -p bin && ln -s "$(brew --prefix ffmpeg-full)/bin/ffmpeg" bin/ffmpeg` in this folder. The plain `ffmpeg` package can't draw subtitles.
3. On Windows with an NVIDIA card, install torch with the command from [pytorch.org](https://pytorch.org/get-started/locally/) first. The plain one ignores the card.
4. `pip install -r requirements.txt`
5. `python reel.py doctor` tells you what is still missing.

The first reel downloads the models, about 3.5 GB. Without an NVIDIA card, set `whisper = "small"` in `config.toml`.

The texts need [Claude Code](https://claude.com/claude-code), signed in. Without it you get everything else and write the texts yourself.

## Use it

```
python reel.py make myclip.mp4 folder/     make reels (skips the ones already made)
python reel.py review                      check and fix them in the browser
```

On Windows you can also drag clips onto `Make reels.cmd` and double-click `Check reels.cmd`.

Each clip gets a folder in `reels/` with `reel.mp4`, `cover.jpg` and `description.txt`. Your original is never changed.

Was the clip posted before? Put that text in a file with the clip's name (`myclip.txt` beside `myclip.mp4`). It helps with misheard words and with the new posts.

## Make it yours

| What | Where |
|---|---|
| Channel, hashtags, speed, colour, folders | [config.toml](config.toml) |
| Your logo | save it as `assets/logo.png`, with a transparent background |
| How the posts sound | [prompts/post-texts.md](prompts/post-texts.md) |
| The words Whisper keeps getting wrong | `vocabulary` in `config.toml` |
| Anything else | ask Claude Code in this folder |

## Good to know

- **Tested on one computer only:** Windows 11, an NVIDIA T550 with 4 GB, Python 3.14, ffmpeg 6.1 and 9.1. It also ran there without the graphics card. Mac and Linux are untested.
- **Time:** about 1 to 3 minutes per clip on that laptop, plus about 2 minutes of checking.
- **English only so far.** You can set another language, but nobody has tried it.
- **What leaves your computer:** the transcript, the old post and your note go to Claude for the texts. The video stays with you.
- **An NVIDIA card, but `doctor` says libx264?** Update the graphics driver: ffmpeg 9.1 wants version 610 or newer. It works either way, only slower.

## Licence

The code is under the [MIT licence](LICENSE): use it, change it, sell what you make with it. The Montserrat font has its own [open licence](assets/fonts/Montserrat-OFL.txt). ffmpeg and the models come from their own makers, under their own terms.
