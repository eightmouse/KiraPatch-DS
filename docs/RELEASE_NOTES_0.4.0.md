# KiraPatch DS 0.4.0

**Room for the patch: free memory found in Diamond and proven on a real emulator.** Still a developer build. It doesn't make legal shinies yet, and the experimental patch from 0.2.0 is unchanged.

## Why this matters

The proper patch needs a fair amount of new code: it tries ahead on a private copy of the game's random numbers, then checks the result. That code has to live somewhere in the game's memory that the game itself never touches, and stay there for the whole play session. The small gap the old 0.2.0 patch used turned out to be suspect (it sits inside data the game probably reads), so the rebuild needed a better home.

## What's new

- **96 KB of free memory.** The top of the DS main memory, above everything the game sets aside for itself. Diamond never hands any of it out.
- **Loaded by the game itself.** DS games carry a short list of pieces that their startup routine copies into memory before the game begins. The patch adds one entry to that list, so the new code is put in place on every boot and every soft reset, with no loader of our own. To make room, a few files inside the ROM are moved to its end; nothing in them changes.
- **Proven with a harmless test build.** A test ROM fills the whole 96 KB with a known pattern and checks it every time a wild Pokemon appears. Intact means a level 1 Pokemon, damaged means level 100. In melonDS, the starter battle and every wild Pokemon after it came out at level 1, so the space stayed untouched through real play.
- **Checked on the test bench too.** Apart from the level marker, the test build makes exactly the same Pokemon as the clean game, from the same random numbers, on 200 tries out of 200.

## Coming next

The real wild-encounter hook, written into this space: it tries ahead on a private copy of the random numbers, picks a point where the game itself would make a shiny, and lets the game run untouched from there. Every result will be checked on the test bench against the unpatched game.

Details: `notes/diamond_eu_rev5.md`.
