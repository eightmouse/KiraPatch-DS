# KiraPatch DS 1.0.0

**The first full release.** Higher shiny odds in Diamond, Pearl, Platinum, HeartGold and SoulSilver (EU and US), in a standalone Windows app.

## What KiraPatch DS is now

- **Five games, two regions:** Diamond and Pearl (Rev 5), Platinum, HeartGold and SoulSilver, European and US releases.
- **Every Pokemon the game makes for you:** wild Pokemon, the Poke Radar and honey trees, the Safari Zone and Bug-Catching Contest, legendaries and roamers, starters, gifts, and daycare and gift eggs. Each kind has its own switch.
- **Odds from 1 in 4096 to Always.**
- **Real shinies:** every Pokemon is one the unpatched game could have made itself, from a point it could really reach. The game's shiny check and creation code are never changed.

## What's new since 0.13.0

- **A standalone app:** download `KiraPatch DS.exe`, double-click, done. Nothing to install.
- **A user guide:** [docs/GUIDE.md](GUIDE.md) covers getting the app, checking your game, choosing odds and switches, and keeping your save. The **?** button in the app opens it.
- **Faster searches:** the patch reads Pokemon data more cleverly and reads your lead Pokemon only once per encounter. Daycare egg searches at very high odds are about 20% faster.
- **Report a bug:** a button at the bottom right opens a pre-filled bug report on GitHub (app version, game and settings, never file names). You see the text and send it yourself.
- **A polished look:**
  - "Always" now plays a shiny burst, like a shiny Pokemon appearing.
  - Supported games are listed with a Poke Ball in each game's colours; your loaded game lights up.
  - Clearer switches, a centred footer, and the app keeps its 16:9 shape.
- **The command line patches the same way as the app:** `python kirapatch_ds.py patch "<rom>" --odds 64` now writes exactly the ROM the app writes. The old experimental patch from 0.2.0 is gone from it.

## How it was checked

- **Test bench, all five games:** every kind of encounter, plus gifts, eggs, the starter scenes and roamers, at several odds. Each Pokemon is byte for byte what the unpatched game makes from the chosen point.
- **In melonDS:** shinies from grass, surfing, fishing, the Safari Zone, starters and daycare eggs, all legal in PKHeX.
- **In a playthrough:** a shiny starter and many shiny catches, with no freezes.

## Good to know

At very high odds (1 in 2 and Always), the Safari Zone and Bug-Catching Contest can pause for a moment before an encounter, because the game makes up to four Pokemon per encounter there.

## Coming next

More revisions of the supported games, and the French, German, Italian and Spanish releases when there are dumps to check them against. Found a bug? Use **Report a bug** in the app.
