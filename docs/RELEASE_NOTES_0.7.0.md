# KiraPatch DS 0.7.0

**Starters and gift Pokemon can be shiny too.** Still a test build, built with a developer tool.

## What's new

- **Starters.** The starter you pick in the briefcase can now be shiny at your odds. The patch uses the same method as for wild Pokemon: it tries ahead with a copy of the game's own code, finds a point where the game itself would hand you a shiny, and lets the untouched game give it to you.
- **Every gift Pokemon.** The game uses one routine for every Pokemon it gives you, so Eevee and revived fossils are covered at the same time as the starters.
- **Nothing else changes.** Adding the Pokemon to your party, recording it in the Pokedex, and writing you down as its trainer all still happen exactly once, done by the game's own code.

## How it was checked

- **Test bench:** starters, Eevee and a fossil. Every one matched, byte for byte, what the unpatched game gives from the chosen point.
- **Real emulator:** from a new game at 1-in-2 test odds, a shiny starter came up on 4-5 attempts. The saved **shiny Piplup is legal in PKHeX, with no warnings**.

## Known limit

At very high odds the search takes a moment. At 1 in 2, the first wild battle had a pause of a second or two before it started. At 1 in 8 it runs smoothly. Making high odds pause-free is part of the work toward 1.0.

## Coming next

Eggs, which the game makes in a different way, then Pearl, Platinum and HeartGold / SoulSilver.

Details: `notes/diamond_eu_rev5.md`.
