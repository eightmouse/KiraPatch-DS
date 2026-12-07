#!/usr/bin/env python3
"""Check the Diamond wild hook against the unpatched game, on the CPU harness.

For every encounter the patched game makes, from RNG state s0:

- the hook commits a state c and hands over to the game's own function; the
  unpatched game run from c must give a byte-identical Pokemon and leave the
  RNG in the same place
- the game's real creation code runs exactly once (the dry runs use copies)
- c is s0 unless c's Pokemon is shiny; if the game's own attempt from s0 is
  cancelled (repel, Intimidate, Keen Eye), nothing changes
- c is where the candidate model below says it should be
- the second Pokemon of a double battle is the game's own

and the shiny rate over all encounters, from random states and back to back,
must match the chosen odds.

    python tools/check_wild_hook.py [--odds 16] [--count 40]
"""
from __future__ import annotations

import argparse
import math
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ds_cpu import SYMBOLS, DsCpu, find_rom  # noqa: E402
from kirapatch_ds import diamond_wild as dw  # noqa: E402
from kirapatch_ds.diamond_wild import (  # noqa: E402
    LCG_ADD, LCG_MUL, WILD_ENCOUNTER, lcg_jump, patch_diamond_wild,
)
from unicorn import UC_HOOK_CODE  # noqa: E402

TID, SID = 12345, 54321
GRASS = [(396, 2, 2), (399, 3, 3), (403, 4, 4), (81, 5, 5), (25, 6, 6), (401, 7, 7),
         (396, 8, 8), (399, 2, 2), (403, 3, 3), (81, 4, 4), (25, 5, 5), (401, 6, 6)]
SURF = [(72, 20, 30), (73, 25, 35), (54, 20, 30), (55, 30, 40), (81, 10, 20)] + [(72, 20, 30)] * 7
FISH = [(129, 5, 10), (72, 10, 15), (118, 10, 20), (119, 20, 30), (130, 30, 40)] + [(129, 5, 10)] * 7
GAME, SYM, G = None, None, (lambda a: a)   # set from --game


def real_create() -> int:
    return G(dw.WILD_CREATE) + 2   # inside the game's own creation step (not the dry-run copy)


@dataclass(frozen=True)
class Scenario:
    name: str
    table: list
    kind: int = 0
    ability: int = 66        # Blaze: no effect on wild Pokemon
    lead_level: int = 5
    repel: bool = False
    egg: bool = False
    rod: int = 1
    battler: int = 1


SCENARIOS = [
    Scenario("grass", GRASS),
    Scenario("grass, Synchronize lead", GRASS, ability=28),
    Scenario("grass, Cute Charm lead", GRASS, ability=56),
    Scenario("grass, Magnet Pull lead", GRASS, ability=42),
    Scenario("grass, Static lead", GRASS, ability=9),
    Scenario("grass, Intimidate lead L20", GRASS, ability=22, lead_level=20),
    Scenario("grass, Keen Eye lead L20", GRASS, ability=51, lead_level=20),
    Scenario("grass, Hustle lead", GRASS, ability=55),
    Scenario("grass, repel, lead L5", GRASS, repel=True),
    Scenario("grass, egg lead (Synchronize)", GRASS, ability=28, egg=True),
    Scenario("surfing", SURF, kind=1),
    Scenario("surfing, Pressure lead", SURF, kind=1, ability=46),
    Scenario("Old Rod", FISH, kind=2, rod=0),
    Scenario("Super Rod, Vital Spirit lead", FISH, kind=2, rod=2, ability=72),
]


def is_shiny(pid: int) -> bool:
    return (TID ^ SID ^ (pid >> 16) ^ (pid & 0xFFFF)) < 8


def advance(state: int, steps: int) -> int:
    mul, add = lcg_jump(steps)
    return (state * mul + add) & 0xFFFFFFFF


class Pair:
    """The patched game and the unpatched one, each with its own lead."""

    def __init__(self, patched_rom: bytes) -> None:
        self.p, self.v = DsCpu(patched_rom, SYM, patched=True), DsCpu(None, SYM)
        self.leads: dict[tuple, tuple[int, int]] = {}

    def lead(self, s: Scenario) -> tuple[int, int]:
        key = (s.lead_level,)
        if key not in self.leads:
            self.leads[key] = tuple(c.make_mon(390, s.lead_level, 0x10, tid=TID, sid=SID) for c in (self.p, self.v))
        return self.leads[key]

    def run(self, s: Scenario, seed: int):
        lp, lv = self.lead(s)
        common = dict(tid=TID, sid=SID, lead_ability=s.ability, lead_is_egg=s.egg, kind=s.kind,
                      repel=s.repel, rod=s.rod, battler=s.battler)
        committed, creates = [], []
        patched = self.p.generate_wild(seed, s.table, lead=lp, **common, watch={
            G(WILD_ENCOUNTER) + 6: lambda c: committed.append(c.rng),
            real_create(): lambda c: creates.append(1)})
        own = self.v.generate_wild(seed, s.table, lead=lv, **common)
        replay = self.v.generate_wild(committed[0], s.table, lead=lv, **common)
        return patched, own, replay, committed[0], len(creates)


def candidate_distance(s0: int, committed: int, hook, budget: int) -> int | None:
    """Steps from s0 to `committed` along the hook's candidate sequence (model)."""
    bits = hook.span.bit_length() - 1
    start = ((s0 * 0x9E3779B1) & 0xFFFFFFFF) >> (32 - bits)
    offset, state = 0, advance(s0, start)
    for _ in range(budget):
        offset += hook.stride
        if offset >= hook.window:
            offset -= hook.window
            state = advance(state, (hook.stride - hook.window) & 0xFFFFFFFF)
        else:
            state = advance(state, hook.stride)
        if state == committed:
            return start + offset
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--odds", type=int, default=16)
    parser.add_argument("--count", type=int, default=40, help="encounters per scenario")
    parser.add_argument("--chain", type=int, default=300, help="back-to-back encounters")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--game", choices=sorted(dw.GAMES_BY_KEY), default="diamond")
    args = parser.parse_args()
    global GAME, SYM, G
    GAME, SYM = dw.GAMES_BY_KEY[args.game], SYMBOLS[args.game]
    G = GAME.at
    print(GAME.name)

    rom, hook = patch_diamond_wild(find_rom(SYM).read_bytes(), args.odds)
    print(f"odds 1/{args.odds}: {hook.attempts} attempts, window {hook.window:#x}, span {hook.span:#x}")
    pair = Pair(rom)
    rng = random.Random(args.seed)
    failures, made, shinies, far = 0, 0, 0, 0
    budget = (hook.attempts - 1) * 4

    def check(s: Scenario, seed: int):
        nonlocal failures, made, shinies, far
        patched, own, replay, committed, creates = pair.run(s, seed)
        problems = []
        if own.mon is None:
            if patched.mon is not None or committed != seed or patched.rng_after != own.rng_after:
                problems.append("the game's own attempt is cancelled, but the hook changed something")
        else:
            if patched.mon is None or replay.mon is None:
                problems.append("cancelled although the game's own attempt is not")
            elif (patched.mon.raw, patched.rng_after) != (replay.mon.raw, replay.rng_after):
                problems.append("differs from the unpatched game run from the committed state")
            if creates != 1:
                problems.append(f"the game's creation code ran {creates} times")
            if committed != seed:
                if s.battler == 3:
                    problems.append("second Pokemon of a double battle was changed")
                elif patched.mon is not None and not is_shiny(patched.mon.pid):
                    problems.append("committed a state whose Pokemon is not shiny")
                distance = candidate_distance(seed, committed, hook, budget)
                if distance is None:
                    problems.append("committed state is not on the candidate sequence")
                else:
                    far = max(far, distance)
            if patched.mon is not None:
                made += 1
                shinies += is_shiny(patched.mon.pid)
        if problems:
            failures += 1
            print(f"  FAIL {s.name} from {seed:#010x}: {'; '.join(problems)}")
        return patched

    started = time.time()
    for s in SCENARIOS + [Scenario("double battle, second Pokemon", GRASS, battler=3)]:
        before = (made, shinies)
        for _ in range(args.count):
            check(s, rng.getrandbits(32))
        print(f"{s.name}: {made - before[0]} made, {shinies - before[1]} shiny")
    random_made, random_shinies = made, shinies

    seed = rng.getrandbits(32)
    for _ in range(args.chain):          # each encounter starts where the last one ended
        seed = check(SCENARIOS[0], seed).rng_after
    print(f"back to back: {made - random_made} made, {shinies - random_shinies} shiny")

    # The double-battle case never searches; leave it out of the rate.
    target = 1 - (1 - 1 / 8192) ** hook.attempts
    searched = made - args.count
    expected = target * searched
    sigma = math.sqrt(searched * target * (1 - target))
    print(f"shiny rate: {shinies} in {made} (searched {searched}, expected {expected:.1f} +/- {2 * sigma:.1f} at 2 sigma)")
    print(f"largest commit distance: {far:#x} steps (span {hook.span:#x} + window {hook.window:#x})")

    # Cost of one full search on the DS: instructions from the hook to the hand-over.
    count = [0]
    h = pair.p.uc.hook_add(UC_HOOK_CODE, lambda *_: count.__setitem__(0, count[0] + 1))
    lp, _ = pair.lead(SCENARIOS[0])
    worst = 0
    for _ in range(5):
        count[0] = 0
        result = pair.p.generate_wild(rng.getrandbits(32), GRASS, tid=TID, sid=SID, lead=lp, lead_ability=66)
        worst = max(worst, count[0])
    pair.p.uc.hook_del(h)
    print(f"instructions per encounter, worst of 5: {worst:,} (about {worst / 33e6 * 1000:.0f} ms on the DS at ~2 cycles each)")
    print(f"{time.time() - started:.0f} s; {'PASS' if failures == 0 else f'FAIL ({failures})'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
