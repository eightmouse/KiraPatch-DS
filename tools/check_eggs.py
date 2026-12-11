#!/usr/bin/env python3
"""Check the Diamond egg hooks against the unpatched game, on the CPU harness.

Gift eggs (ov05_SetEggStats: Riolu, Happiny; the Manaphy egg is left alone),
from LCRNG state s0:

- the unpatched game run from the committed state gives a byte-identical egg
  and leaves the RNG in the same place; real CreateMon runs exactly once
- the committed state is s0 unless the egg is shiny; Manaphy is never touched

Daycare eggs (ov05_021EC944, personality from the Mersenne Twister), from MT
state m0, with and without an Everstone and the Masuda method:

- the unpatched egg code run from the committed MT state stores the same
  personality and leaves the MT in the same state; the real store runs once
- the committed MT state is reachable from m0 by ordinary draws
- the egg's final personality (after the game's Masuda step) is shiny for the
  player whenever the hook moved the MT to a candidate it chose as shiny

The trainer stamp and the save/profile lookups are stood in, the same way in
the patched and unpatched runs.

    python tools/check_eggs.py [--odds 16] [--count 40]
"""
from __future__ import annotations

import argparse
import math
import random
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ds_cpu import POKEMON_SIZE, SYMBOLS, DsCpu, decode_pokemon, find_rom  # noqa: E402
from kirapatch_ds import diamond_wild as dw  # noqa: E402

TID, SID = 12345, 54321
OT_ID = (SID << 16) | TID
SET_MT_SEED = 0x0201BA1C
DAYCARE_INIT = 0x02023C48
DAYCARE_SIZE = 0x1E0
DAYCARE_MON = 0xEC
EGG_PID_OFFSET = 0x1D8
BOX_SIZE = 0x88
EVERSTONE, HELD_ITEM, LANGUAGE = 229, 6, 12
GAME, SYM, G = None, None, (lambda a: a)   # set from --game
BUDGET = 20_000_000
# Harness-only addresses for HeartGold/SoulSilver: SetMTRNGSeed (right after PRandom, as in
# Platinum) and the daycare's init (same instructions as Diamond's, tools/map_game.py).
HARNESS_EXTRA = {key: {SET_MT_SEED: 0x0201FD74, DAYCARE_INIT: 0x020292B0} for key in ("heartgold", "soulsilver", "heartgold-us", "soulsilver-us")}


def is_shiny(pid: int) -> bool:
    return (TID ^ SID ^ (pid >> 16) ^ (pid & 0xFFFF)) < 8


def masuda(pid: int, international: bool) -> int:
    """The personality ov05_Daycare_CreateEgg gives the egg."""
    if international and not is_shiny(pid):
        for _ in range(4):
            pid = (pid * 1812433253 + 1) & 0xFFFFFFFF
            if is_shiny(pid):
                break
    return pid


class MT:
    """The game's Mersenne Twister (math_util.c), for following its draws quickly."""

    def __init__(self, state: list[int], index: int) -> None:
        self.state, self.index = list(state), index

    def key(self) -> tuple:
        return tuple(self.state), self.index

    def draw(self) -> int:
        s = self.state
        if self.index >= 624:
            if self.index == 625:
                raise ValueError("unseeded")
            for i in range(624):
                y = (s[i] & 0x80000000) | (s[(i + 1) % 624] & 0x7FFFFFFF)
                s[i] = s[(i + 397) % 624] ^ (y >> 1) ^ (0x9908B0DF if y & 1 else 0)
            self.index = 0
        y = s[self.index]
        self.index += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        return y & 0xFFFFFFFF


def read_mt(cpu: DsCpu) -> MT:
    return MT(list(struct.unpack(f"<{dw.MT_WORDS}I", cpu.read(G(dw.MT_STATE), 4 * dw.MT_WORDS))), cpu.read_u32(GAME.mt_index))


def write_mt(cpu: DsCpu, mt: MT) -> None:
    cpu.write(G(dw.MT_STATE), struct.pack(f"<{dw.MT_WORDS}I", *mt.state))
    cpu.write_u32(GAME.mt_index, mt.index)


class Save:
    def __init__(self, cpu: DsCpu) -> None:
        self.cpu, self.calls = cpu, {}
        self.save, self.profile = cpu.alloc(0x10), cpu.alloc(0x40)
        cpu.write_u32(self.profile + 0x10, OT_ID)
        cpu.hle(G(dw.SAVE_GET), lambda: self.save)
        cpu.hle(G(dw.SAVE_PROFILE_GET), lambda: self.profile)
        # The egg's trainer stamp copies the player's name, which needs a real profile: stood in
        # (the hook records PlayerProfile_GetTrainerID itself).
        cpu.hle(G(dw.STAMP_EGG_TRAINER), lambda: self.calls.__setitem__("stamp", self.calls.get("stamp", 0) + 1))

    def daycare(self, parents: list[tuple[int, int, int, bool, int]]) -> int:
        """A daycare with two parents: (species, pid, language, holds Everstone, level)."""
        cpu = self.cpu
        daycare = cpu.alloc(DAYCARE_SIZE)
        cpu.call(G(DAYCARE_INIT), daycare)
        value = cpu.alloc(4)
        for i, (species, pid, language, everstone, level) in enumerate(parents):
            mon = cpu.make_mon(species, level, pid, tid=TID, sid=SID)
            for field_, data in ((LANGUAGE, language), (HELD_ITEM, EVERSTONE if everstone else 0)):
                cpu.write_u32(value, data)
                cpu.call(G(dw.SET_MON_DATA), mon, field_, value)
            cpu.write(daycare + DAYCARE_MON * i, cpu.read(mon, BOX_SIZE))
        return daycare


def gift_egg(cpu: DsCpu, save: Save, species: int, seed: int, watch: dict | None = None):
    mark = cpu.heap_mark()
    try:
        save.calls.clear()
        mon = cpu.alloc(POKEMON_SIZE)
        cpu.rng = seed
        cpu.call(G(dw.SET_EGG_STATS), mon, species, 1, save.profile, 3, 0x10, watch=watch or {})
        return decode_pokemon(cpu.read(mon, POKEMON_SIZE)), cpu.rng, dict(save.calls)
    finally:
        cpu.heap_release(mark)


def daycare_egg(cpu: DsCpu, daycare: int, mt: MT, lcrng: int, watch: dict | None = None):
    """The egg code from MT state `mt` and LCRNG state `lcrng` (the Everstone's 50% roll uses it)."""
    write_mt(cpu, mt)
    cpu.rng = lcrng
    cpu.write_u32(daycare + EGG_PID_OFFSET, 0)
    cpu.call(G(dw.EGG_PID), daycare, watch=watch or {}, max_instructions=BUDGET)
    return cpu.read_u32(daycare + EGG_PID_OFFSET), read_mt(cpu), cpu.rng


DAYCARE_SCENARIOS = [
    ("daycare, Bidoof pair", [(399, 0x10, 2, False, 20), (399, 0xF0, 2, False, 20)], False),
    ("daycare, Everstone (Adamant mother)", [(399, 0x03, 2, True, 20), (399, 0xF0, 2, False, 20)], False),
    ("daycare, Masuda (English x Japanese)", [(399, 0x10, 2, False, 20), (399, 0xF0, 1, False, 20)], True),
    ("daycare, Masuda and Everstone", [(399, 0x03, 2, True, 20), (399, 0xF0, 1, False, 20)], True),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--odds", type=int, default=16)
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--seed", type=int, default=3)
    parser.add_argument("--budget", type=int, default=20_000_000,
                        help="instructions allowed per daycare egg (the default doubles as a pause check)")
    parser.add_argument("--game", choices=sorted(dw.GAMES_BY_KEY), default="diamond")
    args = parser.parse_args()
    global GAME, SYM, G, BUDGET
    BUDGET = args.budget
    GAME, SYM = dw.GAMES_BY_KEY[args.game], SYMBOLS[args.game]
    extra = HARNESS_EXTRA.get(args.game, {})
    G = lambda a: extra.get(a, GAME.at(a))  # noqa: E731
    print(GAME.name)

    rom, hook = dw.patch_diamond_wild(find_rom(SYM).read_bytes(), args.odds)
    print(f"odds 1/{args.odds}: {hook.attempts} attempts")
    pc, vc = DsCpu(rom, SYM, patched=True), DsCpu(None, SYM)
    ps, vs = Save(pc), Save(vc)
    rng = random.Random(args.seed)
    failures = 0
    started = time.time()

    def fail(name: str, start: int, problems: list[str]) -> None:
        nonlocal failures
        failures += 1
        print(f"  FAIL {name} from {start:#010x}: {'; '.join(problems)}")

    # The Python MT must follow the game's own MTRandom draw for draw.
    vc.call(G(SET_MT_SEED), 0x12345678)
    model = read_mt(vc)
    for _ in range(1300):                    # crosses two twists
        if vc.call(G(dw.MT_RANDOM)) != model.draw():
            raise SystemExit("the Python Mersenne Twister does not match the game's")
    print("Python Mersenne Twister matches the game's over 1,300 draws")

    searched = shinies = 0
    for name, species, left_alone in (("gift egg Riolu", 447, False), ("gift egg Happiny", 440, False),
                                      ("Manaphy egg (left alone)", dw.MANAPHY, True)):
        made = shiny = moved = 0
        for _ in range(args.count):
            seed = rng.getrandbits(32)
            committed, creates = [], []
            egg, after, calls = gift_egg(pc, ps, species, seed, watch={
                G(dw.SET_EGG_STATS) + 8: lambda c: committed.append(c.rng),
                G(dw.CREATE_MON) + 2: lambda c: creates.append(1)})
            start = committed[0]
            replay = gift_egg(vc, vs, species, start)
            problems = []
            if (egg.raw, after) != (replay[0].raw, replay[1]):
                problems.append("differs from the unpatched game run from the committed state")
            if len(creates) != 1 or calls != replay[2]:
                problems.append(f"creation ran {len(creates)} times, stamps {calls} vs {replay[2]}")
            if left_alone and start != seed:
                problems.append("the Manaphy egg was changed")
            if start != seed and not is_shiny(egg.pid):
                problems.append("committed a state whose egg is not shiny")
            made += 1
            shiny += is_shiny(egg.pid)
            moved += start != seed
            if not left_alone:
                searched += 1
                shinies += is_shiny(egg.pid)
            if problems:
                fail(name, seed, problems)
        print(f"{name}: {made} made, {shiny} shiny, start moved {moved} times")

    for name, parents, international in DAYCARE_SCENARIOS:
        pd, vd = ps.daycare(parents), vs.daycare(parents)
        made = shiny = moved = farthest = 0
        for _ in range(args.count):
            vc.call(G(SET_MT_SEED), rng.getrandbits(32))
            for _ in range(rng.randrange(0, 40)):
                vc.call(G(dw.MT_RANDOM))
            m0, lcrng = read_mt(vc), rng.getrandbits(32)
            committed, stores = [], []
            pid, after, lc_after = daycare_egg(pc, pd, m0, lcrng, watch={
                G(dw.EGG_PID) + 6: lambda c: committed.append((read_mt(c), c.rng)),
                G(dw.SET_EGG_PID): lambda c: stores.append(1)})
            start, lc_start = committed[0]
            replay_pid, replay_after, replay_lc = daycare_egg(vc, vd, start, lcrng)
            problems = []
            if lc_start != lcrng:
                problems.append("the hook moved the LCRNG")
            if (pid, after.key(), lc_after) != (replay_pid, replay_after.key(), replay_lc):
                problems.append("differs from the unpatched egg code run from the committed MT state")
            if len(stores) != 1:
                problems.append(f"the real store ran {len(stores)} times")
            walker, steps = MT(m0.state, m0.index), 0
            while walker.key() != start.key():
                walker.draw()
                steps += 1
                if steps > 200 * hook.attempts:
                    problems.append("the committed MT state is not reachable from the starting one")
                    break
            final = masuda(pid, international)
            made += 1
            moved += steps != 0
            farthest = max(farthest, steps)
            shiny += is_shiny(final)
            searched += 1
            shinies += is_shiny(final)
            if problems:
                fail(name, m0.index, problems)
        target = 1 - (1 - (5 if international else 1) / 8192) ** hook.attempts
        print(f"{name}: {made} eggs, {shiny} shiny (about {target * made:.1f} expected), MT moved on {moved}, "
              f"at most {farthest} draws")

    print(f"{time.time() - started:.0f} s; {'PASS' if failures == 0 else f'FAIL ({failures})'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
