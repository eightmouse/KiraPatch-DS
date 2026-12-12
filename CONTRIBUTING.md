# Contributing

Thanks for helping! The most useful contribution is support for another dump: a revision, a language or a region KiraPatch DS doesn't know yet. Bug reports are just as welcome: use **Report a bug** in the app, which fills in the details.

ROMs and saves never go into this repository, in issues, pull requests or anywhere else. Checksums are all that's needed.

## Your dump isn't supported?

Every dump is identified by its checksum, and KiraPatch DS only patches dumps whose code has been checked. There are three ways forward, from easiest:

1. **It may already work.** If your dump runs byte for byte the same program as a checked one (only text, maps or other data differ), the app accepts it on its own and shows "same program as a checked dump".
2. **Ask for it.** When the app says your dump isn't supported, press **Ask for support**. It opens an issue with the game code, version and checksums the app read (no file names). If someone with that dump can check it, it gets added.
3. **Add it yourself.** Fork the repository and follow the steps below.

## Adding a dump

You need Python 3.10+, your clean dump, and the bench's `unicorn` package (see the README's Development section).

```powershell
python tools/add_dump.py "<your dump.nds>"
```

It reads the dump (nothing is written) and tells you which case it is:

1. **Supported:** nothing to do.
2. **Same program as a checked dump:** it prints a `twin(...)` line. Add it to `src/kirapatch_ds/diamond_wild.py` next to the US twins and to `GAMES`, then run the bench commands it prints. The bench finds your dump by checksum in `.nds/`.
3. **Same patch code:** the code the patch and the checks use is identical, but other code differs. Same steps as 2, and also boot a patched copy in an emulator (melonDS) and play into a wild battle.
4. **Different code:** a new profile is needed.
   - **Diamond, Pearl, Platinum:** the tool maps what it can from Diamond by matching instructions and lists the addresses it couldn't find. Each one needs an anchor in `tools/map_game.py`, with a note on how it was found (call patterns, the decompilation). Then a `Game` profile with the mapped addresses (see `PLATINUM_EU`), bench symbols in `tools/ds_cpu.py`, and every check passing.
   - **HeartGold, SoulSilver:** profiles are written by hand. `notes/heartgold_soulsilver.md` and pret's pokeheartgold decompilation are the starting points.

## What a pull request needs

- The new profile, found by its checksum.
- Bench output for every check the tool printed, at 1 in 16 and 1 in 2, each ending in `PASS`. The bench runs the game's own code and compares every Pokemon the patch makes, byte for byte, with what the unpatched game makes from the same point.
- For cases 3 and 4: a patched copy booted in an emulator, and a few shinies from it checked in PKHeX if you can (`tools/pkhex_check_save.py` checks a whole save).
- `python -m pytest` passing.

The rule behind all of it: every Pokemon the patched game makes must be one the unpatched game could have made itself, through its own code, from a point it could really reach. When in doubt, ask in an issue first.
