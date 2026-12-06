# KiraPatch DS 0.6.0

**Every wild Pokemon in Diamond now goes through the shiny hook: the Poke Radar, honey trees, legendaries and story battles too.** Still a test build, built with a developer tool.

## What's new

- **All the ways the game makes a wild Pokemon are covered.** Grass, surfing and fishing were done in 0.5.0. Now the hook also covers:
  - the Poke Radar's shaking grass and its chains
  - honey trees
  - scripted battles: legendaries, story Pokemon, even the very first battle
  - swarms, which turned out to be covered already, since a swarm only swaps species in the normal grass list
- **The radar's own shiny patches are left alone.** When the radar marks a patch as shiny, the game uses its own guaranteed-shiny code, and the patch doesn't touch it.
- **Same method everywhere.** Before each encounter, the patch tries ahead with copies of the game's own code, finds a point where the game itself would make a shiny, and lets the untouched game make the Pokemon from there. The radar chain and the honey tree are updated exactly once, by the game's real code, as normal.
- **Legendaries can be shiny at your odds.** PKHeX confirms none of Diamond's legendary or story Pokemon is "never shiny", so this can't produce an impossible Pokemon.

## How it was checked

- **Test bench:** 12 situations across the radar, honey trees and scripted battles. Every Pokemon was byte-for-byte what the unpatched game makes from the chosen point, and the radar and honey-tree updates matched the unpatched game exactly. A larger run of 8,000 encounters landed right on the chosen odds (515 shinies, 500 expected).
- **Real emulator:** a shiny Sentret on the second Poke Radar chain encounter, with no freezes. **PKHeX: legal, no warnings.**
- Honey trees and legendaries are checked on the test bench only for now. They use the same mechanism as the radar.

## Coming next

Starters, then eggs and gift Pokemon. These use different code from wild Pokemon.

Details: `notes/diamond_eu_rev5.md`.
