# KiraPatch DS 0.9.0

**Pause-free at every odds, even 1 in 1.** Still a test build, built with a developer tool; the next step is the patcher app.

## What's new

- **The search is 4.5 times faster.** Before each Pokemon, the patch tries the game's own code ahead to find a shiny. Most of that time went into one slow step: working out each candidate's nature, which on the DS goes through a slow software division, about 25 times per try. The patch now does that step with two tiny routines that use a faster part of the DS processor. They give exactly the same answers.
- **No more pauses.** At 1 in 2 the pause before a battle used to last a second or two; now there is none. Even at 1 in 1, where practically every Pokemon is shiny, there were no pauses in testing.
- **Still the same guarantee.** The faster routines only help pick the right moment. The Pokemon itself is always made by the game's own untouched code, so speed can never make a Pokemon illegal.

## How it was checked

- **Test bench:** every check passes unchanged, for wild, radar, honey, legendaries, starters, gifts and eggs: each Pokemon matches what the unpatched game makes.
- **Real emulator:** no pauses at 1 in 2 or at 1 in 1.

## Known limit

Breeding with an Everstone at 1 in 1 can still pause for a few seconds now and then when an egg appears. A shiny egg then also has to have the right nature, which takes many more tries. Every other case is pause-free.

## Coming next

The patcher app for 1.0.

Details: `notes/diamond_eu_rev5.md`.
