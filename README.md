![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Python](https://img.shields.io/badge/python-3.10+-blue.svg)
![Target](https://img.shields.io/badge/Target-NDS-orange)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)

# KiraPatch DS

Higher shiny odds for Gen 4 Pokemon games, the KiraPatch way: real shinies that match what the game itself can produce. The Gen 4 follow-up to KiraPatch.

> [!NOTE]
> **0.4.0** is the current version: a research build. It finds and proves room in Diamond's memory for the real patch code. It does not make legal shinies yet, so don't use it for a real playthrough. See [What's New](#whats-new).

## What's New

**0.4.0:** room for the patch. 96 KB of Diamond's memory that the game never uses now holds new code, loaded by the game's own startup routine on every boot. A harmless test build proved it in melonDS: the space stayed untouched through real play. [Notes](docs/RELEASE_NOTES_0.4.0.md)

**0.3.0:** the start of the rebuild. A test bench runs Diamond's own code that creates starters and wild Pokemon, from any point in the game's random numbers, and it matches an independent model of that code on thousands of tries. The wild-encounter code is now mapped step by step, and the plan for a patch that only ever picks Pokemon the unpatched game could make is written down. [Notes](docs/RELEASE_NOTES_0.3.0.md)

**0.2.0:** sharper tools for finding which game code creates which Pokemon, test builds that only touch one of those paths at a time, a list of the game revisions I have and the ones still missing, and safer git rules so ROMs and saves can't be committed by accident. [Notes](docs/RELEASE_NOTES_0.2.0.md)

**0.1.0:** first version: reads DS ROMs, identifies them by checksum, extracts their code, and builds an experimental Diamond test ROM.

## How It Will Work

Every Pokemon the patched game makes must be one the unpatched game could have made itself, through its own code, from a point it could really reach in its random numbers. Being legal in PKHeX is necessary, but it isn't enough.

So the patch never changes the game's shiny check and never adds random rolls inside the game's own sequence. Right before the game creates a Pokemon, it tries ahead on a private copy of the random numbers. It picks a nearby point where the game itself would make a shiny, then lets the game run untouched from there. This is how the Gen 3 KiraPatch works, and its lessons are in [docs/LESSONS_FOR_DS.md](docs/LESSONS_FOR_DS.md).

## Status

| Game | Dumps I have | Patch |
|---|---|---|
| Pokemon - Diamond (EU) Rev 5 | yes | research: harness, maps and code space done, hook not rebuilt yet |
| Pokemon - Pearl (EU) Rev 5 | yes | not started |
| Pokemon - Platinum (EU) | yes | not started |
| Pokemon - HeartGold / SoulSilver (EU) | yes | not started |

The tool identifies every ROM by checksum, never by file name, and refuses to patch any revision it hasn't been checked against. Dumps and checksums are listed in [docs/ROM_REVISIONS.md](docs/ROM_REVISIONS.md).

The experimental patch from 0.2.0 is still in the tool for research. It rerolls the game's creation code, which is the flaw the rebuild removes, so its Pokemon shouldn't be treated as legal.

**Coming next:**

- the wild-encounter hook, every result checked against the unpatched game on the CPU harness
- then starters, the other wild entry points (swarms, honey trees, the Poke Radar), eggs, gifts and legendaries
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

## Development

- `src/kirapatch_ds/`: the tool (ROM parsing, extraction, analysis, per-ROM profiles, patcher)
- `tools/ds_cpu.py`: CPU harness that runs the game's own generation code
- `tools/check_harness.py`: checks the harness against an independent model of that code
- `tools/build_space_test.py`: harmless test ROM that proves the free memory on an emulator
- `notes/diamond_eu_rev5.md`: reverse-engineering notes for Diamond
- `tests/`: unit tests (`python -m pytest`)

The CPU harness needs the pinned `unicorn` package, installed into the ignored `artifacts/` folder rather than system Python:

```powershell
python -m pip install --require-hashes --only-binary=:all: --no-deps --target artifacts/tooling_dependencies -r requirements-tooling.txt
$env:PYTHONPATH = "$((Resolve-Path artifacts/tooling_dependencies).Path);tools"
python tools/check_harness.py
```

In this README, games are named like `Pokemon - Diamond (EU)` to keep the wording clean; no ROMs are distributed here.

## License

MIT. See [LICENSE](LICENSE).
