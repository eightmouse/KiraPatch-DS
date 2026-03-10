![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Python](https://img.shields.io/badge/python-3.8+-blue.svg)
![Target](https://img.shields.io/badge/Target-GBA-orange)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)

# KiraPatch DS

KiraPatch DS is my Gen 4 follow-up to KiraPatch.

I am building this workspace to support Nintendo DS Pokemon ROM inspection first, then legality-preserving shiny-odds patching once I lock onto one clean ROM at a time.

## Naming Style

In this README, I talk about games as:

- `Pokemon - Diamond (EU)`
- `Pokemon - Diamond (NA)`

I do that to keep the wording clean and avoid making it sound like I am distributing anything. Internally, the tool still fingerprints the exact dumped revision before I patch anything.

## Current Status

The project currently includes:

- a Python CLI for inspecting `.nds` and `.srl` files
- header parsing for Nintendo DS ROMs
- CRC32 and SHA-1 fingerprinting
- FAT and overlay table parsing
- folder scanning for incoming ROM dumps
- JSON catalog export for ROM triage
- ARM9 and overlay extraction for reverse engineering
- heuristic ARM/Thumb analysis for candidate shiny-related code regions
- a patch-profile registry stub so I can add per-ROM support cleanly

What it does not include yet:

- any live ARM9 patching
- any shiny reroll hook injection
- any supported Gen 4 patch profiles

## First Target

My first active research target is `Pokemon - Diamond (EU)`.

More specifically, I am currently tracing the EU Rev 5 Diamond dump that is sitting in `.nds/`, because it is smaller than the later 128 MB games and should give me the cleanest first pass at the Gen 4 shiny-generation flow.

## Why I Start Here

Gen 4 is a larger target than Gen 3:

- ROMs are DS containers instead of flat GBA images
- the executable layout includes ARM9, ARM7, and overlays
- per-version support needs tighter fingerprinting before I patch anything

My first milestone is to make incoming dumps easy to inspect, catalog, extract, and analyze so reverse-engineering stays organized.

## Workspace Layout

- `kirapatch_ds.py`: simple launcher
- `src/kirapatch_ds/cli.py`: CLI entrypoint
- `src/kirapatch_ds/nds.py`: DS ROM parsing, FAT parsing, and overlay parsing
- `src/kirapatch_ds/extract.py`: extraction helpers for ARM binaries and overlay payloads
- `src/kirapatch_ds/analysis.py`: heuristic ARM/Thumb analysis helpers
- `src/kirapatch_ds/catalog.py`: scan and export helpers
- `src/kirapatch_ds/profiles.py`: future per-ROM patch registry
- `src/kirapatch_ds/patcher.py`: patch pipeline stub
- `tests/test_nds.py`: unit tests
- `tests/test_catalog.py`: unit tests
- `tests/test_extract.py`: unit tests
- `tests/test_analysis.py`: unit tests

## Usage

Inspect one ROM:

```bash
python kirapatch_ds.py inspect ".nds\\Pokemon - Diamond (EU).nds"
```

Scan the dumps folder:

```bash
python kirapatch_ds.py scan
```

Write a JSON catalog:

```bash
python kirapatch_ds.py catalog
```

Extract ARM9, ARM7, and overlays for one ROM:

```bash
python kirapatch_ds.py extract ".nds\\Pokemon - Diamond (EU).nds"
```

Run the heuristic analysis pass for the current target:

```bash
python kirapatch_ds.py analyze
```

Inspect as JSON:

```bash
python kirapatch_ds.py inspect ".nds\\Pokemon - Diamond (EU).nds" --json
```

## Expected Workflow

1. Drop dumped Gen 4 ROMs into `.nds/`.
2. Run `python kirapatch_ds.py scan` to verify the files are readable.
3. Run `python kirapatch_ds.py catalog` to write `manifests/rom_catalog.json`.
4. Extract the chosen target with `python kirapatch_ds.py extract`.
5. Run `python kirapatch_ds.py analyze` to rank likely code regions.
6. Add a dedicated patch profile for that exact fingerprint.
7. Reverse the shiny-generation flow for that ROM and patch it safely.

## Next Build Step

Now that the ROM set is in place, my next technical milestone is:

- keep `Pokemon - Diamond (EU)` as the first traced target
- tighten the ARM/Thumb analysis around Pokemon creation and PID/shiny logic
- design a canonical reroll hook around that exact layout
- only then expand the support surface to `Pokemon - Pearl (EU)`, `Pokemon - Platinum (EU)`, and HGSS
