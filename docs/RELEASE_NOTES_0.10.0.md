# KiraPatch DS 0.10.0

**Pearl and Platinum work too.** Still a test build, built with a developer tool; the patcher app is next.

## What's new

- **Pearl (EU).** Pearl is Diamond's twin, and its code is almost identical; some of it just sits a few bytes further along. KiraPatch DS now finds each piece of code it needs in Pearl and checks that it really is the same code before using it.
- **Platinum (EU).** Platinum's code was reorganized, so it needed more work. A new tool finds every part the patch needs in Platinum by its instructions, the same way, and confirms the few parts that changed using pret's Platinum decompilation. If anything were missing or ambiguous, the tool would refuse to finish.
- **Same coverage everywhere.** In all three games: wild Pokemon, the Poke Radar, honey trees, legendaries and story battles, starters, gift Pokemon and eggs.
- **No more pause before scripted battles.** The first battle and legendary battles could pause for a second or two at very high odds. Each try was re-reading your lead Pokemon, decrypting it every time. It now reads it once per search, which makes those battles about 20 times cheaper. This applies to Diamond too.

## How it was checked

- **Test bench, all three games:** every Pokemon matches, byte for byte, what that game's unpatched code makes from the chosen point. The radar's own shiny patches and the Manaphy egg are left alone, as before.
- **Real emulator, at 1-in-2 test odds:**
  - Pearl gave a shiny starter and a shiny Starly in 3 tries, with no more pause before the first battle.
  - Platinum gave shiny starters, and 7 shiny wild Pokemon in 10.

Good to know: in Platinum, the first battle after picking your starter is against your rival, a trainer battle. Trainer Pokemon are never shiny, in the normal game either.

## Coming next

The patcher app for 1.0, then HeartGold and SoulSilver.

Details: `notes/diamond_eu_rev5.md`.
