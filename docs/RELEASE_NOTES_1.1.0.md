# KiraPatch DS 1.1.0

**Shorter pauses, more dumps, a smoother app.**

## What's new

- **Shorter pauses in the Safari Zone and the Bug-Catching Contest.** At 1 in 2 and Always, the search before an encounter does about 20% less work (the worst case went from about 13 to 10.6 million instructions). The rest is the game's own rule: it makes up to four Pokemon per encounter there until one has a perfect IV, and every one of those has to be tried. Regular wild searches in HeartGold and SoulSilver got faster too.
- **More dumps work on their own.** A dump whose program (the ARM9 binary and every overlay) is byte for byte a checked dump's is now patched the same way, under its own checksum, and the app says "same program as a checked dump". Only data such as text or maps differs in those, so every check on the bench applies to them as it is.
- **Ask for support.** When a dump isn't supported, the app shows its language, version and game code, and a button opens a request on GitHub with its checksums (never file names). Someone with that copy can then check it and add it.
- **For contributors:** `tools/add_dump.py` reads a dump and says whether it can be supported and what it takes: the line to add and the checks to run, or, for new code, which addresses it could map and which it couldn't. [CONTRIBUTING.md](../CONTRIBUTING.md) walks through it.
- **Update notice.** When a newer release is out, the version label in the app says so and opens its page. The check sends nothing about you or your games, and can be turned off (see the user guide).
- **Smooth odds slider.** The handle follows the mouse, the bar with it, and glides onto the nearest stop when you let go. Clicking a number or pressing an arrow key glides there too.
- **Polish:** the light streak across "Always" is gone (the shiny burst stays). A game without its own icon shows its Poke Ball on the tile. The README's GIF has no more flicker in the fade-in.

## How it was checked

- **Test bench, all five games, 1 in 16 and 1 in 2:** every kind of encounter, plus gifts, eggs, the starter scenes and roamers. Each Pokemon is byte for byte what the unpatched game makes from the chosen point.
- **The faster search:** the new personality test was proven exact for every personality and nature, and the division shortcut gives the library's own results; the bench confirms both, with the same Pokemon as before.
- **Same-program dumps:** the US dumps of Diamond, Pearl, HeartGold and SoulSilver turn out to run the same program as the European ones, byte for byte, which is what the new rule checks.

## Coming next

Fixes from the playthrough as they turn up, and new dumps as people ask for them.
