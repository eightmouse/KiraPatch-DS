# KiraPatch DS 0.2.0

**A research step: better maps of where Diamond creates its Pokemon, and test builds that change only one of those places at a time.** This is still a developer build. It does not make legal shinies yet, so please don't use it for a real playthrough.

## What's new

- **Finding who creates each Pokemon.** Diamond has one shared piece of code that creates a Pokemon, and many places call it: the starter, wild battles, trainers' teams, scripted scenes. The analysis now lists all of those places and records clues about each one, such as a fixed level. That has already ruled out several places as trainer or scripted builders, leaving four candidates for the wild-encounter path.
- **Test builds aimed at one place.** A test ROM can now change only one chosen caller and leave the rest of the game alone. A marker option sets a recognizable level on just that caller, so you can see in game which encounters it controls.
- **No more stuck retries.** Some callers hand the game a fixed personality value, so retrying them can never give a different Pokemon. The hook now skips those instead of looping on them.
- **Revision list.** `docs/ROM_REVISIONS.md` lists the dumps I have by their No-Intro names and checksums, and which revisions are still missing.
- **Safer repository.** ROMs, patched ROMs, saves and emulator states are ignored anywhere in the project, so they can't be committed by mistake.

## Still to do

The current Diamond hook retries the game's creation code until it gets a shiny. That makes extra random rolls inside the game's own sequence, which an expert could spot. The Gen 3 KiraPatch moved away from exactly that. The next big step is the KiraPatch approach: pick a random-number state that the unpatched game would turn into a shiny by itself, then let the game run untouched. Until then, Pokemon from these test builds shouldn't be treated as legal.

Details: `notes/diamond_eu_rev5.md`.
