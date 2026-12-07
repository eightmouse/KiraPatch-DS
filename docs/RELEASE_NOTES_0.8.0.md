# KiraPatch DS 0.8.0

**Eggs can be shiny too: daycare eggs and gift eggs.** Still a test build, built with a developer tool.

## What's new

- **Daycare eggs.** The daycare makes an egg's personality using the game's second random number generator, not the one used for everything else so far. The patch now has its own search for it. It tries ahead with copies of the game's own egg code, Everstone included, and checks each result the way the game will, including the Masuda method's extra rerolls. Then it lets the real code make the egg.
- **The Masuda method still helps.** Breeding with a parent from another language gives its usual bonus on top of your chosen odds.
- **Gift eggs** (Riolu from Riley, Happiny from the hiker) work like starters. The Manaphy egg from Pokemon Ranger has its own special rules and is left alone.

## Fixed while testing

- **The Everstone's coin flip.** In Diamond an Everstone only passes on the nature half the time, and the game decides with its main random numbers. An early version moved those while trying ahead. Now they are saved and restored, so the game's flip happens exactly as it would have.
- **Speed.** Trying ahead re-read the parents' data every time, which was slow. The patch now reads it once per egg. Without an Everstone an egg takes a few milliseconds. With one, about a tenth of a second at 1 in 8.

## How it was checked

- **Test bench:** 280 eggs: gift eggs, the Manaphy egg, and daycare eggs with and without an Everstone and the Masuda method. Every egg matched what the unpatched game makes from the chosen point, and the main random numbers were never moved.
- **Real emulator:** a Japanese Ditto holding an Everstone, bred with a Blaziken, at 1-in-8 test odds: **3 of 4 Torchic eggs shiny, all legal in PKHeX with no warnings.** That's in line with the Masuda bonus on top of the odds. Eggs don't need hatching for this: their personality is fixed when they're made.

## Coming next

Diamond now has shiny odds for every Pokemon the game makes for you. Next: the road to 1.0 (a patcher app, odds that never cause a pause), then Pearl, Platinum and HeartGold / SoulSilver.

Details: `notes/diamond_eu_rev5.md`.
