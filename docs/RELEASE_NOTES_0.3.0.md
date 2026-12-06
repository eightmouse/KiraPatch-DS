# KiraPatch DS 0.3.0

**The rebuild starts: a test bench that runs Diamond's own Pokemon-making code, checked against an independent model.** Still a developer build. It doesn't make legal shinies yet, and the experimental patch from 0.2.0 is unchanged.

## Why a test bench first

The patch has to give Pokemon the unpatched game could have made itself. To prove that, every Pokemon the patch makes gets compared with what the real game code makes from the same starting point. The Gen 3 KiraPatch worked the same way. 0.3.0 builds that base for the DS.

## What's new

- **Runs the game's own code.** The bench loads Diamond's code into a CPU emulator and runs the exact functions that create starters and wild Pokemon, from any point in the game's random numbers. A DS game reads its data (base stats, levels, names) from files on the cartridge. The bench hands it those files straight from your ROM, so even that part is the game's own code.
- **Checked against a second, independent version.** A small model, written separately from the published decompilation of Diamond, predicts the same results. On 2,000 random starting points each, the two agree every time: the starter path, the wild Pokemon's species, level, personality, IVs and trainer ID, and where the random numbers end up.
- **The wild-encounter code is mapped.** Step by step, in the game's order: Magnet Pull and Static, the slot, the level, Intimidate and Keen Eye, the repel check, Synchronize and Cute Charm, the personality and IVs, then the held item. The patch has to respect that exact order.
- **A correction.** Two places the 0.2.0 analysis called "starter scenes" are actually the shared helpers every wild Pokemon goes through.

## Coming next

Find enough free space in the game's memory for a proper hook, then write the KiraPatch-style wild-encounter hook. It tries ahead on a private copy of the random numbers, picks a point where the game itself would make a shiny, and lets the game run untouched from there. Every result will be checked on this bench against the unpatched game.

Details: `notes/diamond_eu_rev5.md`.
