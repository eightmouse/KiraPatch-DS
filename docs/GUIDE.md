# Using KiraPatch DS

KiraPatch DS makes shiny Pokemon more common in the Gen 4 games, without making any Pokemon the game couldn't have made itself. You give it your own game file (a ROM dumped from your cartridge), choose the odds, and it saves a patched copy. Your original file is never changed.

## 1. Get the app

- **Windows:** download `KiraPatch DS.exe` from the [Releases](https://github.com/eightmouse/KiraPatch-DS/releases) page and double-click it. Nothing to install. It uses the Edge WebView2 runtime that comes with Windows 10 and 11.
- **From the source code** (any system with Python 3.10+):

  ```powershell
  pip install -r requirements-gui.txt
  python kirapatch_ds_gui.py
  ```

## 2. Load your game

Drag your `.nds` file onto the window, or click the Game card to choose it. The app reads the file and tells you what it is:

- **Verified dump:** an exact copy KiraPatch DS has been checked against. You're ready.
- **Same program as a checked dump:** a different copy (another revision or language) whose program is byte for byte one of the checked copies'; only data such as text or maps differs. It's patched the same way.
- **Already patched:** a ROM KiraPatch DS made. The app shows its odds and switches and won't patch it again: to change them, load your original dump.
- **Not supported:** either a game KiraPatch DS doesn't know, or a copy of a known game with different code. It won't patch those, because every supported copy is checked against its own code first. **How to add it** explains how a copy gets added (see the questions below).

Supported copies:

| Game | Versions |
|---|---|
| Pokemon Diamond | Europe (English) Rev 5, USA Rev 5 |
| Pokemon Pearl | Europe (English) Rev 5, USA Rev 5 |
| Pokemon Platinum | Europe (English), USA |
| Pokemon HeartGold | Europe (English), USA |
| Pokemon SoulSilver | Europe (English), USA |

Copies are recognised by their checksum, never by their file name, so you can name your file anything. The exact checksums are in [ROM_REVISIONS.md](ROM_REVISIONS.md).

## 3. Choose the odds

Drag the slider, click a number under it, or use the arrow keys. The normal game is 1 in 8192, shown at the far end for comparison. You can choose anything from 1 in 4096 up to **Always** (1 in 1).

- **1 in 512 to 1 in 64:** shinies feel special but turn up regularly.
- **1 in 16 and above:** shinies everywhere.
- **Always:** practically every Pokemon is shiny.

Before a Pokemon appears, the patch tries ahead to find one the game would make shiny. At very high odds that's a lot of work. Most encounters stay instant, but in the Safari Zone and the Bug-Catching Contest (where the game makes up to four Pokemon per encounter) you may notice a short pause at 1 in 2 and Always. Since 1.1 it's about a fifth shorter.

## 4. Choose what gets the odds

| Switch | Covers |
|---|---|
| Wild Pokemon | grass, caves, surfing, fishing, swarms; in HeartGold/SoulSilver also Headbutt, Rock Smash, the Safari Zone and the Bug-Catching Contest |
| Poke Radar | shaking grass and chains (Diamond, Pearl, Platinum) |
| Honey trees | Pokemon drawn by honey (Diamond, Pearl, Platinum) |
| Legendaries | legendaries and other story battles; in HeartGold/SoulSilver also the roaming Raikou, Entei and Latios/Latias |
| Starters & gifts | the starters, Eevee, fossils and other gift Pokemon |
| Eggs | daycare eggs and gift eggs |

A switch that's off leaves that part of the game exactly as it is. Switches a game doesn't have show as "Not in this game".

Always left exactly as the game makes them: the Poke Radar's own shiny patches, the Red Gyarados, the Manaphy egg, Pal Park, the Pokewalker, in-game trades and Mystery Gift.

## 5. Create the patched game

Press **Create patched ROM**. The copy is saved next to your file, for example `Pokemon - Diamond Version (USA) (Rev 5) [1 in 64].nds`, or wherever you choose with **Change**.

**Your save:** the patched game uses the same save as the normal game. Most emulators name the save after the ROM, so to keep playing your existing save, copy it next to the patched file with the same name (for example `... [1 in 64].sav`). You can go back to the normal game at any time with the same save.

## Questions

**Are the shinies legal?** Every Pokemon is one the normal game could have made: the patch never touches the shiny check or the Pokemon's creation, it only picks a point in the game's random numbers where the game itself makes a shiny. Shinies from the patched games have been checked in PKHeX and come out legal.

**Why are shinies rarer with a Cute Charm lead?** With Cute Charm the game builds the Pokemon from its gender and nature, which almost never gives a shiny. That's the game's own rule, so the patch can't change it.

**Why are shinies rarer with a Repel on?** The patch only counts tries that would really start a battle. When a Repel blocks most Pokemon, it runs out of tries sooner, to avoid pausing the game.

**Does it work on a real DS?** It's been tested in the melonDS and DeSmuME emulators. A real console or flashcart hasn't been tested yet.

**It says my game isn't supported.** You may have a different revision or language with different code. Each copy has to be checked against its own code before it's patched, and that's done by whoever has the copy: press **How to add it** for the steps ([CONTRIBUTING.md](../CONTRIBUTING.md)). Please don't send or post game files anywhere.

**How do I know about new versions?** When the app starts, it asks GitHub for the latest release. If there's a newer one, the version label in the top left says so; click it to open the release page. The check sends nothing about you or your games. To turn it off, add `"check_updates": false` to `%APPDATA%\KiraPatch DS\settings.json`.

**Something went wrong?** Press **Report a bug** at the bottom right of the app. It opens a bug report on GitHub with the app version, your game and your settings already filled in (never your file names or folders). Describe what happened and send it; saves and screenshots help a lot.
