![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Python](https://img.shields.io/badge/python-3.10+-blue.svg)
![Target](https://img.shields.io/badge/Target-NDS-orange)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)

# KiraPatch DS

Higher shiny odds for Gen 4 Pokemon games, the KiraPatch way: real shinies that match what the game itself can produce. The Gen 4 follow-up to KiraPatch.

> [!NOTE]
> **0.5.2** is the current version: a test build. Diamond's grass, surfing and fishing encounters can now be made shiny the KiraPatch way, in a test ROM built from the developer tools. Starters, eggs, gifts and special encounters aren't covered yet, so don't use it for a real playthrough. See [What's New](#whats-new).

## What's New

**0.5.2:** surfing and fishing now confirmed too: on a second save, from a different trainer, a surfing shiny and a Super Rod shiny both passed PKHeX's legality check with no warnings. [Notes](docs/RELEASE_NOTES_0.5.2.md)

Earlier releases: [docs/CHANGELOG.md](docs/CHANGELOG.md).

## How It Works

Every Pokemon the patched game makes must be one the unpatched game could have made itself, through its own code, from a point it could really reach in its random numbers. Being legal in PKHeX is necessary, but it isn't enough.

So the patch never changes the game's shiny check and never adds random rolls inside the game's own sequence. Right before the game creates a Pokemon, it tries ahead, using copies of the game's own code, from other points in the random numbers. It picks one where the game itself would make a shiny, then lets the game run untouched from there. This is how the Gen 3 KiraPatch works, and its lessons are in [docs/LESSONS_FOR_DS.md](docs/LESSONS_FOR_DS.md).

## Status

| Game | Dumps I have | Patch |
|---|---|---|
| Pokemon - Diamond (EU) Rev 5 | yes | wild encounters (grass, surfing, fishing): working in a test build, shinies legal in PKHeX |
| Pokemon - Pearl (EU) Rev 5 | yes | not started |
| Pokemon - Platinum (EU) | yes | not started |
| Pokemon - HeartGold / SoulSilver (EU) | yes | not started |

The tool identifies every ROM by checksum, never by file name, and refuses to patch any revision it hasn't been checked against. Dumps and checksums are listed in [docs/ROM_REVISIONS.md](docs/ROM_REVISIONS.md).

The `patch` command still builds the experimental patch from 0.2.0. That patch rerolls the game's creation code, the flaw the rebuild removes, so its Pokemon shouldn't be treated as legal. The new wild hook is built with `tools/build_wild_test.py` for now, and will replace it in `patch` once it covers more encounters.

**Coming next:**

- starters, the other wild entry points (swarms, honey trees, the Poke Radar), eggs, gifts and legendaries
- then Pearl, Platinum and HeartGold / SoulSilver

## Usage

Put clean dumps in `.nds/`, with any file names. Then:

```powershell
python kirapatch_ds.py scan                      # check the dumps are readable
python kirapatch_ds.py catalog                   # write manifests/rom_catalog.json
python kirapatch_ds.py inspect "<rom>" [--json]  # header, checksums, overlays
python kirapatch_ds.py extract "<rom>"           # ARM9, ARM7 and overlays into .work/
python kirapatch_ds.py analyze "<rom>"           # code analysis (Diamond is the current target)
python kirapatch_ds.py patch "<rom>" --odds 64   # experimental Diamond test ROM (research only)
```

To build the wild-hook test ROM (Diamond EU Rev 5, found in `.nds/` by checksum) into `.work/diamond_test.nds`:

```powershell
python tools/build_wild_test.py --odds 64
```

## Development

- `src/kirapatch_ds/`: the tool (ROM parsing and layout, extraction, analysis, the wild hook in `diamond_wild.py`)
- `tools/ds_cpu.py`: CPU harness that runs the game's own generation code
- `tools/check_harness.py`: checks the harness against an independent model of that code
- `tools/build_wild_test.py`: Diamond test ROM with the wild shiny hook (`--odds N`)
- `tools/check_wild_hook.py`: checks the wild hook against the unpatched game on the CPU harness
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
