#!/usr/bin/env python3
"""Check the CPU harness against an independent model of the same game code.

Runs Diamond's own generation code (tools/ds_cpu.py) from random RNG states
and compares every result with a small Python model written from the pret
decompilation. A mismatch means the harness, the model or an address is
wrong; nothing built on the harness should be trusted until this passes.

    python tools/check_harness.py [--seeds 2000] [--seed 1]

Needs the clean Diamond (Europe) (Rev 5) dump in .nds/ and the pinned
unicorn package on PYTHONPATH (see requirements-tooling.txt).
"""
from __future__ import annotations

import argparse
import random
import sys
import time

from ds_cpu import (DsCpu, lcg_rand, model_create_mon_with_nature, model_grass_no_lead_ability)

# A made-up grass table (Starly / Bidoof, levels 2-4); any table works for the check.
TABLE = [(396, 2, 2), (399, 2, 2), (396, 3, 3), (399, 3, 3), (396, 2, 2), (399, 2, 2),
         (396, 3, 3), (399, 3, 3), (396, 4, 4), (399, 4, 4), (396, 4, 4), (399, 4, 4)]
TID, SID = 12345, 54321


def model_create_mon(seed: int) -> tuple[int, tuple[int, ...], int]:
    """CreateMon without a fixed PID: two rolls for the PID, two for the IVs."""
    state, low = lcg_rand(seed)
    state, high = lcg_rand(state)
    state, iv1 = lcg_rand(state)
    state, iv2 = lcg_rand(state)
    ivs = (iv1 & 31, (iv1 >> 5) & 31, (iv1 >> 10) & 31, iv2 & 31, (iv2 >> 5) & 31, (iv2 >> 10) & 31)
    return low | (high << 16), ivs, state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--seeds', type=int, default=2000)
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    cpu = DsCpu()
    lead = cpu.make_mon(390, 5, 0x10, tid=TID, sid=SID)  # Chimchar (Blaze): no encounter ability
    failures = 0

    def report(name: str, bad: int, started: float) -> None:
        nonlocal failures
        failures += bad
        ms = (time.perf_counter() - started) / args.seeds * 1000
        print(f'{name:<28} {args.seeds - bad}/{args.seeds} match  ({ms:.1f} ms each)')

    started, bad = time.perf_counter(), 0
    for _ in range(args.seeds):
        seed = rng.getrandbits(32)
        mon, after = cpu.create_mon(seed, 387, 5)  # Turtwig, as the starter is made
        if (mon.pid, mon.ivs, after) != model_create_mon(seed):
            bad += 1
    report('CreateMon (starter path)', bad, started)

    started, bad = time.perf_counter(), 0
    for _ in range(args.seeds):
        seed, nature = rng.getrandbits(32), rng.randrange(25)
        mon, after = cpu.create_mon_with_nature(seed, 396, 4, nature)
        if (mon.pid, mon.ivs, after) != model_create_mon_with_nature(seed, nature) or mon.nature != nature:
            bad += 1
    report('CreateMonWithNature', bad, started)

    started, bad = time.perf_counter(), 0
    for _ in range(args.seeds):
        seed = rng.getrandbits(32)
        result = cpu.generate_wild(seed, TABLE, tid=TID, sid=SID, lead=lead, lead_ability=66)
        slot, species, pid, ivs, after = model_grass_no_lead_ability(seed, TABLE)
        mon = result.mon
        if (mon is None or (mon.species, mon.pid, mon.ivs, mon.level, mon.ot_id, result.rng_after_ivs)
                != (species, pid, ivs, TABLE[slot][1], (SID << 16) | TID, after)):
            bad += 1
    report('Wild grass (Method J)', bad, started)

    print('PASS' if failures == 0 else f'FAIL: {failures} mismatches')
    return 0 if failures == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
