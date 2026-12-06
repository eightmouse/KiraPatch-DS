#!/usr/bin/env python3
"""Check the Diamond wild hook's other entry points against the unpatched game.

Covers the Poke Radar (shaking grass and chains), honey trees and scripted
wild battles (legendaries, story Pokemon). Grass, surfing and fishing are in
check_wild_hook.py. For every encounter, from RNG state s0:

- the unpatched game run from the committed state c gives a byte-identical
  Pokemon and leaves the RNG in the same place
- the game's real creation code runs exactly once, and so do the radar-chain
  and honey-tree updates (the dry runs must not touch them)
- c is s0 unless c's Pokemon is shiny; a radar shiny patch is left alone

The few field and save lookups these entries make (party, trainer ID, the
honey tree's species) are stood in by the harness; the game's code does the rest.

    python tools/check_wild_entries.py [--odds 16] [--count 40]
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

from ds_cpu import POKEMON_SIZE, DsCpu, decode_pokemon, find_rom  # noqa: E402
from kirapatch_ds import diamond_wild as dw  # noqa: E402

TID, SID = 12345, 54321
OT_ID = (SID << 16) | TID
REAL_CREATE = dw.WILD_CREATE + 2
SAVE_PARTY_GET = 0x0206BB1C
SAVE_PROFILE_GET = 0x020238F4
PROFILE_TRAINER_ID = 0x020239BC
HONEY_TREE_SPECIES = 0x021F51D0
SIDE_EFFECTS = {"radar set": dw.RADAR_CHAIN_SET, "radar step": dw.RADAR_CHAIN_STEP,
                "radar reset": dw.RADAR_CHAIN_RESET, "honey tree cleared": dw.HONEY_TREE_CLEAR}
GRASS = [(396, 2, 2), (399, 3, 3), (403, 4, 4), (81, 5, 5), (25, 6, 6), (401, 7, 7),
         (396, 8, 8), (399, 2, 2), (403, 3, 3), (81, 4, 4), (25, 5, 5), (401, 6, 6)]


def is_shiny(pid: int) -> bool:
    return (TID ^ SID ^ (pid >> 16) ^ (pid & 0xFFFF)) < 8


class Field:
    """A minimal field system, save and battle setup for one CPU."""

    def __init__(self, cpu: DsCpu, lead_ability: int, honey_species: int) -> None:
        self.cpu = cpu
        self.calls: dict[str, int] = {}
        species, level = 390, 30          # Chimchar; its ability doesn't matter, the params say which one counts
        lead = cpu.make_mon(species, level, 0x10, tid=TID, sid=SID)
        self.player_party = cpu.make_party()
        cpu.write(self.player_party + 8, cpu.read(lead, POKEMON_SIZE))
        cpu.write_u32(self.player_party + 4, 1)          # one Pokemon in the party
        self.lead = self.player_party + 8
        self._set_ability(lead_ability)
        self.save, self.profile = cpu.alloc(0x10), cpu.alloc(0x10)
        self.field = cpu.alloc(0x100)
        cpu.write_u32(self.field + 0xC, self.save)
        cpu.write_u32(self.field + 0x90, cpu.alloc(0x100))   # radar state: only the stood-in updates use it
        self.enemy_party = cpu.make_party()
        self.setup = cpu.alloc(0x200)
        for slot in range(4):
            cpu.write_u32(self.setup + 4 + 4 * slot, self.enemy_party)
        cpu.hle(SAVE_PARTY_GET, lambda: self.player_party)
        cpu.hle(SAVE_PROFILE_GET, lambda: self.profile)
        cpu.hle(PROFILE_TRAINER_ID, lambda: OT_ID)
        cpu.hle(HONEY_TREE_SPECIES, lambda: honey_species)
        for name, address in SIDE_EFFECTS.items():
            cpu.hle(address, lambda name=name: self.calls.__setitem__(name, self.calls.get(name, 0) + 1))

    def _set_ability(self, ability: int) -> None:
        # The encounter params take the lead's ability from GetMonData(lead, MON_DATA_ABILITY);
        # write it through the game's own SetMonData so the encrypted data stays valid.
        value = self.cpu.alloc(4)
        self.cpu.write_u32(value, ability)
        self.cpu.call(dw.SET_MON_DATA, self.lead, 0x0A, value)

    def reset(self) -> None:
        self.calls.clear()
        self.cpu.write(self.enemy_party, struct.pack("<II", 6, 0) + bytes(6 * POKEMON_SIZE))

    def params(self) -> int:
        params = self.cpu.alloc(0x14)
        level = decode_pokemon(self.cpu.read(self.lead, POKEMON_SIZE)).level
        ability = self.cpu.call(0x020671BC, self.lead, 0x0A, 0)
        self.cpu.write(params, struct.pack("<IIIBBB", OT_ID, 0, 0, level, 0, ability))
        return params

    def slots(self) -> int:
        slots = self.cpu.alloc(12 * 8)
        for i, (species, low, high) in enumerate(GRASS):
            self.cpu.write(slots + 8 * i, struct.pack("<IHH", species, low, high))
        return slots


def run(cpu: DsCpu, f: Field, kind: str, seed: int, arg: dict, watch: dict | None = None):
    """One encounter through `kind`'s entry; returns (mon or None, RNG after, side effects)."""
    mark = cpu.heap_mark()
    try:
        f.reset()
        cpu.rng = seed
        if kind == "radar_patch":
            args = (f.field, f.lead, f.params(), f.slots(), 1, f.setup, arg["chain_species"], arg["chain_level"])
            entry = dw.RADAR_PATCH
        elif kind == "radar_chain":
            args = (arg["species"], arg["level"], 1, arg["shiny_patch"], OT_ID, f.params(), f.lead, f.setup)
            entry = dw.RADAR_CHAIN
        elif kind == "honey":
            args, entry = (f.field, f.setup), dw.HONEY_TREE
        else:
            args, entry = (f.field, arg["species"], arg["level"], f.setup), dw.SCRIPTED
        cpu.call(entry, *args, watch=watch or {})
        after = cpu.rng
        count = cpu.read_u32(f.enemy_party + 4)
        mon = decode_pokemon(cpu.read(f.enemy_party + 8, POKEMON_SIZE)) if count else None
        return mon, after, dict(f.calls)
    finally:
        cpu.heap_release(mark)


SCENARIOS = [
    ("radar_patch", "Poke Radar, new chain", {"chain_species": 0, "chain_level": 0}, 66),
    ("radar_patch", "Poke Radar, chain continues (Bidoof L3)", {"chain_species": 399, "chain_level": 3}, 66),
    ("radar_patch", "Poke Radar, chain breaks (other species)", {"chain_species": 25, "chain_level": 9}, 66),
    ("radar_patch", "Poke Radar, Synchronize lead", {"chain_species": 0, "chain_level": 0}, 28),
    ("radar_chain", "Poke Radar chain encounter", {"species": 399, "level": 12, "shiny_patch": 0}, 66),
    ("radar_chain", "Poke Radar chain, Cute Charm lead", {"species": 399, "level": 12, "shiny_patch": 0}, 56),
    ("radar_chain", "Poke Radar shiny patch (left alone)", {"species": 399, "level": 12, "shiny_patch": 1}, 66),
    ("honey", "honey tree (Combee)", {}, 66),
    ("honey", "honey tree, Hustle lead", {}, 55),
    ("scripted", "scripted battle (Dialga L47)", {"species": 483, "level": 47}, 66),
    ("scripted", "scripted battle, Synchronize lead (Azelf L50)", {"species": 482, "level": 50}, 28),
    ("scripted", "first battle (Starly L2)", {"species": 396, "level": 2}, 66),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--odds", type=int, default=16)
    parser.add_argument("--count", type=int, default=40, help="encounters per scenario")
    parser.add_argument("--seed", type=int, default=2)
    parser.add_argument("--only", help="run only the scenarios whose name contains this text")
    args = parser.parse_args()

    rom, hook = dw.patch_diamond_wild(find_rom().read_bytes(), args.odds)
    print(f"odds 1/{args.odds}: {hook.attempts} attempts")
    patched_cpu, vanilla_cpu = DsCpu(rom, patched=True), DsCpu()
    rng = random.Random(args.seed)
    failures = made = shinies = searched = 0
    started = time.time()
    for kind, name, arg, ability in SCENARIOS:
        if args.only and args.only not in name:
            continue
        fp, fv = Field(patched_cpu, ability, 415), Field(vanilla_cpu, ability, 415)
        entry = {"radar_patch": dw.RADAR_PATCH, "radar_chain": dw.RADAR_CHAIN,
                 "honey": dw.HONEY_TREE, "scripted": dw.SCRIPTED}[kind]
        left_alone = arg.get("shiny_patch", 0) != 0
        scenario_made = scenario_shiny = moved = 0
        seen_effects: set[str] = set()
        for _ in range(args.count):
            seed = rng.getrandbits(32)
            committed, creates = [], []
            mon, after, effects = run(patched_cpu, fp, kind, seed, arg, watch={
                entry + 6: lambda c: committed.append(c.rng),
                REAL_CREATE: lambda c: creates.append(1)})
            own = run(vanilla_cpu, fv, kind, seed, arg)
            start = committed[0] if committed else seed
            replay = run(vanilla_cpu, fv, kind, start, arg)
            problems = []
            if left_alone:
                if start != seed or (mon and own[0] and mon.raw != own[0].raw) or after != own[1]:
                    problems.append("a radar shiny patch was changed")
            if replay[0] is None or mon is None:
                if (mon is None) != (replay[0] is None):
                    problems.append("made/cancelled differs from the unpatched game")
            elif (mon.raw, after) != (replay[0].raw, replay[1]):
                problems.append("differs from the unpatched game run from the committed state")
            if kind != "radar_chain" or not left_alone:
                if len(creates) != 1:
                    problems.append(f"the game's creation code ran {len(creates)} times")
            if effects != replay[2]:
                problems.append(f"side effects {effects} differ from the game's own {replay[2]}")
            if start != seed and mon is not None and not is_shiny(mon.pid):
                problems.append("committed a state whose Pokemon is not shiny")
            moved += start != seed
            seen_effects.update(effects)
            if mon is not None:
                scenario_made += 1
                scenario_shiny += is_shiny(mon.pid)
                if not left_alone:
                    searched += 1
                    shinies += is_shiny(mon.pid)
            if problems:
                failures += 1
                print(f"  FAIL {name} from {seed:#010x}: {'; '.join(problems)}")
        made += scenario_made
        print(f"{name}: {scenario_made} made, {scenario_shiny} shiny, start moved {moved} times"
              + (f"; real updates seen: {sorted(seen_effects)}" if seen_effects else ""))

    target = 1 - (1 - 1 / 8192) ** hook.attempts
    sigma = math.sqrt(searched * target * (1 - target))
    print(f"shiny rate (searched entries): {shinies} in {searched}, expected {target * searched:.1f} +/- {2 * sigma:.1f} at 2 sigma")
    print(f"{time.time() - started:.0f} s; {'PASS' if failures == 0 else f'FAIL ({failures})'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
