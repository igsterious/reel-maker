# Build one for your own footage

The code here fits one kind of clip. The way it was made works for others. This is that way, with prompts to start each step in Claude Code. They are written fresh for this guide, so change them as you like.

## 1. Find your pattern first

Automation only works on what repeats. Give Claude some clips and let it look before it builds anything.

> In this folder are clips I turn into reels by hand. Look at 8 to 10 of them: pictures, sound, speech. What do they have in common, second by second? Where is the interesting moment, and how could a program find it? Don't build anything yet.

Ours came out as: talk, walk away, shoot, walk back, sign off. And it showed that the obvious rule, "speed up the silence", would have sped up the shot as well.

## 2. List your handwork

> I'll describe how I edit one reel. Ask me about anything unclear. Then sort the steps: which can a program do alone, which can it prepare for me to check, and which stay mine?

Be exact about your taste: how fast, how long before the hit, which font, where the logo goes.

## 3. Build it small, for five clips

> Build the first version and run it on these five clips. Every decision goes into a file I can change. Show me the reels, and list what you weren't sure about.

Five are enough to see what breaks. Keep the clip that doesn't fit the pattern among them.

## 4. Build the check page early

This saved the most time. When the tool is wrong, you want to fix it in ten seconds, not explain it in a chat.

> Make a page that runs on my computer only. The finished reel on the left, every decision on the right: speed-ups on a timeline I can drag, the subtitle words, the cover text, the posts. A button makes the reel again. Another marks it approved.

## 5. Go in rounds

Watch each reel and write down what you see, even small things:

> 1) the first speed-up ends too early, he is still walking  2) the subtitle shows a word too soon  3) the cover text is too small

What you correct every time should become the default:

> Compare my edits with your first version. What did I change again and again? Suggest new defaults.

## 6. Keep the last word

- Nothing gets posted by the tool. It makes drafts, you approve them.
- Approved reels stay as they are.
- Have it say what it isn't sure about. A note like "no shot was heard, check the walk back" is worth more than a confident mistake.
- Let the texts use only what was said in the clip. Otherwise the AI adds distances and records that never happened.

## If it is only the numbers

Your clips have the same shape, but the cut feels off? These are the numbers to ask for:

| What feels wrong | Where |
|---|---|
| Too little calm before the hit | `SHOT_BEFORE` in `reelmaker/plan.py` |
| Hits are missed, or steps count as hits | `SHOT_DB` in `reelmaker/plan.py` |
| The opening is too short or too long | `BEFORE`, `AFTER` in `reelmaker/hook.py` |
| Subtitles too big, too low, too many words | `SIZE`, `BOTTOM`, `MAX_WORDS` in `reelmaker/captions.py` |
