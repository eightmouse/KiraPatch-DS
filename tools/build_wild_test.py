#!/usr/bin/env python3
"""Build a Diamond test ROM with the KiraPatch-style wild hook.

Every wild Pokemon goes through the hook (grass, surfing, fishing, swarms, the
Poke Radar, honey trees, scripted battles and legendaries, starters and gifts,
daycare and gift eggs; radar shiny patches and the Manaphy egg stay the game's own). It dry-runs
candidate RNG states with copies of the game's own code, commits one whose
Pokemon is shiny if it finds one, and lets the game's untouched function make
the Pokemon from there. See src/kirapatch_ds/diamond_wild.py.

The output goes to .work/diamond_test.nds, so melonDS keeps using the save
next to it (.work/diamond_test.sav).

    python tools/build_wild_test.py [--odds 8] [--output .work/diamond_test.nds]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kirapatch_ds.diamond_wild import patch_diamond_wild  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--odds", type=int, default=8, help="shiny odds 1/N for wild encounters (default 8)")
    parser.add_argument("--rom", type=Path, help="clean dump (default: found in .nds/ by checksum)")
    parser.add_argument("--output", type=Path, default=ROOT / ".work" / "diamond_test.nds")
    args = parser.parse_args()
    if args.rom:
        clean = args.rom.read_bytes()
    else:
        sys.path.insert(0, str(ROOT / "tools"))
        from ds_cpu import find_rom
        clean = find_rom().read_bytes()
    patched, hook = patch_diamond_wild(clean, args.odds)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched)
    print(f"Wild odds 1/{args.odds}: up to {hook.attempts} attempts per encounter")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
