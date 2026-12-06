# KiraPatch DS 0.5.1

**The first shinies from the new hook pass PKHeX's legality check.** Still a test build; nothing changes in the patch itself.

## What's new

- **A legality checker for DS saves.** The Gen 3 KiraPatch's headless PKHeX checker, ported to Gen 4. It loads a copy of the save with PKHeX.Core (the library behind PKHeX) and checks every Pokemon in the party and the boxes. It never changes the save.
- **The first results.** Both shinies caught with the 0.5.0 test build (two Bidoof from Route 201) are legal, with no "Fishy" warnings. PKHeX recognises them as ordinary Diamond grass encounters. It even traces each one back to a normal-looking game start (a date, an hour and a timing), only a few hundred steps of the game's random numbers earlier. So nothing about them hints that they were made in an unusual way.

## Coming next

Surfing and fishing on the emulator, then the encounter types the hook doesn't cover yet: Poke Radar, swarms, honey trees, then starters, eggs, gifts and legendaries.

Details: `notes/diamond_eu_rev5.md`.
