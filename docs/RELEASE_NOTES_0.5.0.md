# KiraPatch DS 0.5.0

**The first real shiny hook: Diamond's wild encounters, the KiraPatch way.** Still a test build. It is built with a developer tool, covers grass, surfing and fishing only, and its shinies haven't been through a PKHeX check yet.

## What it does

When a wild battle starts, the patch first tries the encounter ahead, many times, on a scratch copy. Those tries run copies of Diamond's own code. The Pokemon's slot, its level, lead abilities like Synchronize, Cute Charm, Magnet Pull and Static, the repel check, and the loop that picks the Pokemon's personality all work exactly as in the game. Then it sets the game's random numbers to the first point where the game itself would make a shiny, and lets the original, untouched code make the Pokemon from there.

So every Pokemon is one the unpatched game makes from that point: no rolls are added in the middle, and the game's shiny check is not changed.

It deliberately leaves alone:
- encounters the game would cancel (repel, Intimidate, Keen Eye), so you don't meet more or fewer Pokemon
- the second Pokemon of a double battle, which the game makes straight after the first

## How it was checked

- **Test bench:** 933 encounters across grass, surfing and fishing, nine lead abilities that affect encounters, repel, an egg lead, double battles, and 400 encounters in a row. Every Pokemon was byte-for-byte what the unpatched game makes from the chosen point. The game's own creation code ran exactly once each time.
- **Odds:** a separate model of the search matched the bench encounter by encounter, and over thousands of encounters it lands on the chosen odds (1 in 16.1 at 1/16, 1 in 63.8 at 1/64).
- **Real emulator:** at 1-in-8 test odds in melonDS, 5 shinies in about 35 encounters (about 4 expected).

## A fix found while testing

The first build froze for a few seconds before each battle. Each try looked up the species' base data, which the game reads from the cartridge every time: over a thousand reads per encounter. The tries now look that data up once and reuse it, and the pause is gone.

## Not covered yet

Starters, eggs, gifts, legendaries, roamers, the Poke Radar, swarms and honey trees work as in the normal game. The `patch` command still builds the old 0.2.0 research patch. The new hook will replace it once it covers more.

## Coming next

A legality check of the caught shinies with PKHeX, read straight from the save; surfing and fishing on the emulator; then the other encounter types.

Details: `notes/diamond_eu_rev5.md`.
