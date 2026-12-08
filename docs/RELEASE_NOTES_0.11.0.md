# KiraPatch DS 0.11.0

**The patcher app.** A window where you drop in your ROM, pick the odds and what they apply to, and get a patched copy. It's a preview: 1.0 comes after a full legality check.

## What's new

- **A patcher app.** Run `python kirapatch_ds_gui.py` (it needs pywebview: `pip install -r requirements-gui.txt`). Drop a ROM on the window or click to choose one. It shows which game and revision it is, and only patches the exact dumps KiraPatch DS has been checked against.
- **Odds from 1 in 4096 to Always.** The slider goes up in powers of two. The game's own 1 in 8192 is shown at the end for comparison.
- **Choose what gets the odds.** Six switches: wild Pokemon, the Poke Radar, honey trees, legendaries and story battles, starters and gifts, and eggs. Anything switched off stays exactly as the game makes it.
- **Your original ROM is never changed.** The patched copy is saved next to it with the odds in its name, or wherever you choose.
- **Same look as KiraPatch and KiraTally:** same palette, light and dark themes, and a pink KiraPatch logo with a "DS" tag.

## How it was checked

- Patched Diamond, Pearl and Platinum through the app at 1 in 64 and Always shiny, with all switches and with only some. Every file matches, byte for byte, what the tested patch code makes on its own.
- A switched-off category leaves that part of the game untouched.
- New tests for the app: unsupported dumps, HeartGold and SoulSilver, files that aren't ROMs, and refusing to overwrite the original.

## Coming next

Before 1.0: a thorough legality pass, with many shinies across Diamond, Pearl and Platinum and every kind of encounter, all checked in PKHeX. Then a standalone .exe. HeartGold and SoulSilver come after 1.0.
