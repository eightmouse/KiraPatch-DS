![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Python](https://img.shields.io/badge/python-3.10+-blue.svg)
![Target](https://img.shields.io/badge/Target-NDS-orange)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)
[![Support me on Ko-fi](https://img.shields.io/badge/Support%20Me-Ko--fi-F16061?logo=ko-fi&logoColor=white)](https://ko-fi.com/eightmouse)

# KiraPatch DS

Higher shiny odds for Gen 4 Pokemon games, the KiraPatch way: real shinies that match what the game itself can produce. The Gen 4 follow-up to KiraPatch.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/app-dark.gif">
  <img alt="The KiraPatch DS app: choosing odds down to Always, then creating a patched ROM" src="assets/app-light.gif">
</picture>

> [!NOTE]
> **1.1.1** is the current version. In Diamond, Pearl, Platinum, HeartGold and SoulSilver (EU and US), every Pokemon the game makes for you (wild, legendary, starters, gifts and eggs) can be shiny the KiraPatch way. Get `KiraPatch DS.exe` from [Releases](https://github.com/eightmouse/KiraPatch-DS/releases) and see the [user guide](docs/GUIDE.md). [What's New](#whats-new).

## What's New

**1.1.1:** the app recognises a ROM it already patched (with its odds and switches) and won't patch it twice. Unsupported dumps now point to how to add them, and the README's GIF no longer flickers. Checked in a second emulator, DeSmuME. [Notes](docs/RELEASE_NOTES_1.1.1.md)

Earlier releases: [docs/CHANGELOG.md](docs/CHANGELOG.md).

## How It Works

Every Pokemon the patched game makes must be one the unpatched game could have made itself, through its own code, from a point it could really reach in its random numbers. Being legal in PKHeX is necessary, but it isn't enough.

So the patch never changes the game's shiny check and never adds random rolls inside the game's own sequence. Right before the game creates a Pokemon, it tries ahead, using copies of the game's own code, from other points in the random numbers. It picks one where the game itself would make a shiny, then lets the game run untouched from there. This is how the Gen 3 KiraPatch works, and its lessons are in [docs/LESSONS_FOR_DS.md](docs/LESSONS_FOR_DS.md).

## Status

| Game | Dumps I have | Patch |
|---|---|---|
| Pokemon - Diamond (EU, US) Rev 5 | yes | every Pokemon (wild, Poke Radar, honey trees, legendaries, starters, gifts, eggs) |
| Pokemon - Pearl (EU, US) Rev 5 | yes | same as Diamond |
| Pokemon - Platinum (EU, US) | yes | same as Diamond |
| Pokemon - HeartGold (EU, US) | yes | every Pokemon, roamers, Safari Zone and Bug-Catching Contest included |
| Pokemon - SoulSilver (EU, US) | yes | same as HeartGold |

Every game is checked on a test bench that runs its own code: each Pokemon the patch makes is byte for byte what the unpatched game makes from the chosen point. Shinies from wild encounters, the Safari Zone, starters and daycare eggs were caught in melonDS and are legal in PKHeX, and KiraPatch DS 1.0 was tested in a playthrough.

The US and English European dumps run identical code, so each US dump uses its European twin's profile under its own checksum.

The tool identifies every ROM by checksum, never by file name, and refuses to patch any revision it hasn't been checked against. A dump whose program (the ARM9 binary and every overlay) is byte for byte a checked dump's is patched the same way under its own checksum. Dumps and checksums are listed in [docs/ROM_REVISIONS.md](docs/ROM_REVISIONS.md).

Have a dump that isn't supported? Whoever has a dump can add it, in a fork or a pull request: [CONTRIBUTING.md](CONTRIBUTING.md) explains how (the app's **How to add it** link opens it).

**Coming next:**

- more revisions of the supported games, each checked against its own code
- the French, German, Italian and Spanish releases, when there are dumps to check them against

## Usage

### Patcher app

New here? The [user guide](docs/GUIDE.md) walks through everything: getting the app, checking your game, choosing odds, and keeping your save.

On Windows, download `KiraPatch DS.exe` from [Releases](https://github.com/eightmouse/KiraPatch-DS/releases) and double-click it. To run it from source instead:

```powershell
pip install -r requirements-gui.txt
python kirapatch_ds_gui.py
```

To build the standalone `dist\KiraPatch DS.exe` yourself (needs PyInstaller and Pillow): run `build_standalone.bat`.

**Linux and macOS:** there's no ready-made build, but the app runs from source the same way. pywebview needs a web view there: on Linux, GTK (`pip install pywebview[gtk]`, plus the system's WebKitGTK) or Qt (`pip install pywebview[qt]`); on macOS it uses the system's WebKit. The patch itself is plain Python and the same everywhere; the command line below works on any system. The app is only tested on Windows, so reports from other systems are welcome.

Drop a ROM on the window (or click to choose one), pick the odds and what they apply to, then press **Create patched ROM**. The patched copy is saved next to your ROM, for example `Pokemon - Diamond Version (Europe) (Rev 5) [1 in 64].nds`; your original is never changed. It uses the Edge WebView2 runtime that comes with Windows 10 and 11.

### Developer tools

Put clean dumps in `.nds/`, with any file names. Then:

```powershell
python kirapatch_ds.py scan                      # check the dumps are readable
python kirapatch_ds.py catalog                   # write manifests/rom_catalog.json
python kirapatch_ds.py inspect "<rom>" [--json]  # header, checksums, overlays
python kirapatch_ds.py extract "<rom>"           # ARM9, ARM7 and overlays into .work/
python kirapatch_ds.py analyze "<rom>"           # code analysis (Diamond is the current target)
python kirapatch_ds.py patch "<rom>" --odds 64   # the same patch as the app (--only wild --only eggs ...)
```

To build a test ROM with the hook (Diamond by default, found in `.nds/` by checksum; `--rom` for Pearl or Platinum) into `.work/diamond_test.nds`:

```powershell
python tools/build_wild_test.py --odds 64
```

## Development

- `src/kirapatch_ds/`: the tool (ROM parsing and layout, extraction, analysis, the wild hook in `diamond_wild.py`)
- `tools/ds_cpu.py`: CPU harness that runs the game's own generation code
- `tools/check_harness.py`: checks the harness against an independent model of that code
- `tools/build_wild_test.py`: Diamond test ROM with the wild shiny hook (`--odds N`)
- `tools/check_wild_hook.py`: checks the wild hook against the unpatched game on the CPU harness
- `tools/check_wild_entries.py`: the same for the Poke Radar, honey trees, scripted battles and gifts
- `tools/check_eggs.py`: the same for daycare and gift eggs (all checks take `--game`)
- `tools/check_hgss.py`: the same for HeartGold and SoulSilver: wild, Safari Zone, Bug-Catching Contest, roamers, gifts, starters
- `tools/brand/capture_gif.py`: records the README GIFs from the app's own page
- `tools/map_game.py`: derives another game's addresses from Diamond's, refusing gaps and contradictions
- `tools/add_dump.py`: tells a contributor whether a dump can be supported and what it takes (see CONTRIBUTING.md)
- `tools/pkhex_check_save.py`: checks every Pokemon in a save with PKHeX.Core, headless and read-only
- `notes/diamond_eu_rev5.md`: reverse-engineering notes for Diamond
- `tests/`: unit tests (`python -m pytest`)

The CPU harness needs the pinned `unicorn` package, installed into the ignored `artifacts/` folder rather than system Python:

```powershell
python -m pip install --require-hashes --only-binary=:all: --no-deps --target artifacts/tooling_dependencies -r requirements-tooling.txt
$env:PYTHONPATH = "$((Resolve-Path artifacts/tooling_dependencies).Path);tools"
python tools/check_harness.py
```

The PKHeX check needs PKHeX.Core and PowerShell 7 on .NET 10; `python tools/pkhex_check_save.py prepare --core <PKHeX.Core.dll> --pwsh <pwsh.exe>` sets it up once, in `artifacts/`.

In this README, games are named like `Pokemon - Diamond (EU)` to keep the wording clean; no ROMs are distributed here.

## License

MIT. See [LICENSE](LICENSE).
