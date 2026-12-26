# How it decides

Every step writes its decision into `plan.json`. You can overrule all of them on the check page.

## 1. The words

Whisper turns the speech into words with timings. Each stretch of talking is transcribed on its own, because in one go it invents text in the pauses and puts the first word after a pause in the wrong place. Words it isn't sure about are orange on the page.

## 2. The ends

The reel starts 0.6 s before the first word and stops 1 s after the last one. That removes setting up the phone and switching it off.

## 3. The walking

2.5 times a second, a person detector measures how tall the person is in the frame. Getting smaller means walking away, getting bigger means coming back. The walk ends where they stop getting smaller, not where they look small enough.

## 4. The hit

It listens for sharp clicks at least 24 dB louder than the sound around them, while the person is far away. If something noisy covers the click, it looks for a fainter one after which something has clearly disappeared from the picture.

## 5. The speed-ups

Walking and waiting run at 8×. These stay at normal speed:

- speech, with a quarter of a second around it
- the hit, from 1.7 s before to 1.2 s after
- all the waiting, when no hit was heard, because the hit must be in there somewhere

## 6. The opening

About 1.3 s around the hit goes to the front. With several hits, it takes the one after which the picture changed most. If the clip already opens with a copy of the hit, it isn't added again.

## 7. The picture

It measures the darkest, middle and brightest parts of ten frames. Dark or milky clips get more light and contrast. Night clips are meant to be dark and stay that way.

## 8. The cover

It looks at up to twelve moments of talking and takes the one with a clear face, little movement and good sharpness. The title goes above or below the face.

## 9. The logo

It compares the two top corners: does the logo cover a face, the target or a person, and how busy is the background? Then it picks black or white lettering, whichever reads better in the worst frames.

## 10. The subtitles

At most three words at a time, above the app buttons. No line ends with "a", "the", "with" or a similar word, because those belong to what follows.

## 11. The texts

Claude gets the transcript, the old post and your note, and nothing else. It fixes misheard words and drafts the title and the posts, following [prompts/post-texts.md](../prompts/post-texts.md). It may only say what the material says: no invented distances, no "first try" unless you said so.

## 12. The reel

1080×1920, at most 30 frames a second, loudness −14 LUFS with a limiter for the bang. The cover is also the first 0.1 s. Tags from the original, such as the place it was filmed, are left out.
