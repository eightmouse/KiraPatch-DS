#!/usr/bin/env python3
"""Check the HeartGold/SoulSilver hook against the unpatched game, on the CPU harness.

Covers regular wild encounters (grass, surfing, fishing, Rock Smash, Headbutt, the
second Pokemon of a double battle) and scripted battles. For every encounter, from
RNG state s0:

- the unpatched game run from the committed state c gives a byte-identical
  Pokemon and leaves the RNG in the same place
- the game's real creation code runs exactly once (the dry runs use copies)
- c is s0 unless c's Pokemon is shiny; a double battle's second Pokemon, a forced
  shiny (the Red Gyarados) and cancelled encounters are left to the game

The save lookups these functions make (party, trainer ID, Pokedex, Ruins of Alph
flags) are stood in by the harness; the game's code does the rest.

    python tools/check_hgss.py [--game heartgold|soulsilver] [--odds 16] [--count 40]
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
H = dw.HGSS_ADDRESSES
# Save and field lookups (pret pokeheartgold names), stood in by the harness.
SAVE_PARTY_GET = 0x02074904         # SaveArray_Party_Get
SAVE_VARS_FLAGS_GET = 0x020503D0    # Save_VarsFlags_Get
ALPH_PUZZLE_FLAG = 0x02066724       # Save_VarsFlags_CheckAlphPuzzleFlag
SAVE_POKEDEX_GET = 0x0202A634       # Save_Pokedex_Get
SAVE_PROFILE_GET = 0x02028E9C       # Save_PlayerData_GetProfile
PROFILE_TRAINER_ID = 0x02028F84     # PlayerProfile_GetTrainerID
LAND, SURF, FISH, ROCK_SMASH, HEADBUTT = range(5)
BUDGET = 400_000_000                # instructions per encounter on the harness (the search's own cap is far lower)
SLOTS = [(161, 2, 3), (163, 3, 4), (16, 2, 4), (19, 5, 5), (21, 6, 7), (165, 3, 3),
         (167, 4, 6), (187, 5, 8), (191, 2, 2), (10, 3, 5), (13, 4, 4), (204, 9, 12)]


def is_shiny(pid: int) -> bool:
    return (TID ^ SID ^ (pid >> 16) ^ (pid & 0xFFFF)) < 8


class Field:
    """A minimal field system, save and battle setup for one CPU."""

    def __init__(self, cpu: DsCpu, lead_ability: int, lead_level: int = 30) -> None:
        self.cpu = cpu
        lead = cpu.make_mon(155, lead_level, 0x10, tid=TID, sid=SID)     # Cyndaquil; its ability is set below
        self.player_party = cpu.make_party()
        cpu.write(self.player_party + 8, cpu.read(lead, POKEMON_SIZE))
        cpu.write_u32(self.player_party + 4, 1)
        self.lead = self.player_party + 8
        value = cpu.alloc(4)
        cpu.write_u32(value, lead_ability)
        cpu.call(H[dw.SET_MON_DATA], self.lead, 10, value)              # MON_DATA_ABILITY, through the game
        self.lead_level = lead_level
        self.save, self.profile, self.location = cpu.alloc(0x10), cpu.alloc(0x40), cpu.alloc(0x10)
        cpu.write_u32(self.location, 1)                                  # not the Sinjoh Ruins event map
        self.field = cpu.alloc(0x100)
        cpu.write_u32(self.field + 0xC, self.save)
        cpu.write_u32(self.field + 0x20, self.location)
        self.enemy_party = cpu.make_party()
        self.setup = cpu.alloc(0x200)
        for slot in range(4):
            cpu.write_u32(self.setup + 4 + 4 * slot, self.enemy_party)
        dex = cpu.alloc(0x400)
        cpu.hle(SAVE_PARTY_GET, lambda: self.player_party)
        cpu.hle(SAVE_VARS_FLAGS_GET, lambda: self.save)
        cpu.hle(ALPH_PUZZLE_FLAG, lambda: 0)
        cpu.hle(SAVE_POKEDEX_GET, lambda: dex)
        cpu.hle(SAVE_PROFILE_GET, lambda: self.profile)
        cpu.hle(PROFILE_TRAINER_ID, lambda: OT_ID)

    def reset(self) -> None:
        self.cpu.write(self.enemy_party, struct.pack("<II", 6, 0) + bytes(6 * POKEMON_SIZE))

    def encounter_gen(self, repel: bool) -> int:
        """EncounterGenState, as EncounterGenState_Init fills it (plus the repel level)."""
        ability = self.cpu.call(H[dw.GET_MON_DATA], self.lead, 10, 0)
        gen = self.cpu.alloc(0x1C)
        self.cpu.write(gen, struct.pack("<IIIBBBBBB4sxxI", OT_ID, int(repel), 0, self.lead_level if repel else 0,
                                        0, ability, 0, 0, 0, bytes(4), self.cpu.alloc(0x400)))
        return gen

    def slots(self) -> int:
        slots = self.cpu.alloc(8 * len(SLOTS))
        for i, (species, low, high) in enumerate(SLOTS):
            self.cpu.write(slots + 8 * i, struct.pack("<IHH", species, high, low))
        return slots


def run(cpu: DsCpu, f: Field, kind: str, seed: int, arg: dict, watch: dict | None = None):
    """One encounter; returns (mon or None, RNG after)."""
    mark = cpu.heap_mark()
    try:
        f.reset()
        if kind == "wild":
            gen, slots = f.encounter_gen(arg.get("repel", False)), f.slots()
            cpu.rng = seed
            battler = arg.get("battler", 1)
            if battler == 3:                     # the double battle's first Pokemon is already in place
                cpu.write_u32(f.enemy_party + 4, 1)
            cpu.call(dw.HGSS_GENERATE_REGULAR, f.lead, arg.get("rod", 0xFF), gen, slots, arg["type"], battler,
                     f.setup, watch=watch or {}, max_instructions=BUDGET)
            index = 1 if battler == 3 else 0
        else:
            cpu.rng = seed
            cpu.call(dw.HGSS_GENERATE_SINGLE, f.field, arg["species"], arg["level"], arg.get("shiny", 0), f.setup,
                     watch=watch or {}, max_instructions=BUDGET)
            index = 0
        after = cpu.rng
        count = cpu.read_u32(f.enemy_party + 4)
        mon = decode_pokemon(cpu.read(f.enemy_party + 8 + index * POKEMON_SIZE, POKEMON_SIZE)) if count > index else None
        return mon, after
    finally:
        cpu.heap_release(mark)


SCENARIOS = [
    ("wild", "grass", {"type": LAND}, 66),
    ("wild", "grass, Synchronize lead", {"type": LAND}, 28),
    ("wild", "grass, Cute Charm lead", {"type": LAND}, 56),
    ("wild", "grass, Static lead", {"type": LAND}, 9),
    ("wild", "grass, Hustle lead", {"type": LAND}, 55),
    ("wild", "grass, repel (some cancelled)", {"type": LAND, "repel": True}, 66),
    ("wild", "grass, Intimidate lead (some cancelled)", {"type": LAND}, 22),
    ("wild", "surfing", {"type": SURF}, 66),
    ("wild", "fishing, Good Rod", {"type": FISH, "rod": 1}, 66),
    ("wild", "Rock Smash", {"type": ROCK_SMASH}, 66),
    ("wild", "Headbutt", {"type": HEADBUTT}, 66),
    ("wild", "double battle, second Pokemon (left alone)", {"type": LAND, "battler": 3}, 66),
    ("scripted", "scripted battle (Lugia L45)", {"species": 249, "level": 45}, 66),
    ("scripted", "scripted battle, Synchronize lead (Suicune L40)", {"species": 245, "level": 40}, 28),
    ("scripted", "Sudowoodo L20", {"species": 185, "level": 20}, 66),
    ("scripted", "Red Gyarados (forced shiny, left alone)", {"species": 130, "level": 30, "shiny": 1}, 66),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--odds", type=int, default=16)
    parser.add_argument("--count", type=int, default=40, help="encounters per scenario")
    parser.add_argument("--seed", type=int, default=2)
    parser.add_argument("--only", help="run only the scenarios whose name contains this text")
    parser.add_argument("--game", choices=("heartgold", "soulsilver"), default="heartgold")
    args = parser.parse_args()
    game, sym = dw.GAMES_BY_KEY[args.game], SYMBOLS[args.game]
    print(game.name)

    rom, hook = dw.patch_wild(find_rom(sym).read_bytes(), args.odds)
    print(f"odds 1/{args.odds}: {hook.attempts} attempts")
    patched_cpu, vanilla_cpu = DsCpu(rom, sym, patched=True), DsCpu(None, sym)
    rng = random.Random(args.seed)
    failures = searched = shinies = 0
    started = time.time()
    for kind, name, arg, ability in SCENARIOS:
        if args.only and args.only not in name:
            continue
        fp, fv = Field(patched_cpu, ability), Field(vanilla_cpu, ability)
        entry = dw.HGSS_GENERATE_REGULAR if kind == "wild" else dw.HGSS_GENERATE_SINGLE
        left_alone = arg.get("battler") == 3 or arg.get("shiny")
        made = shiny = moved = 0
        for _ in range(args.count):
            seed = rng.getrandbits(32)
            committed, creates = [], []
            mon, after = run(patched_cpu, fp, kind, seed, arg, watch={
                entry + 6: lambda c: committed.append(c.rng),
                dw.HGSS_CREATE + 2: lambda c: creates.append(1)})
            own = run(vanilla_cpu, fv, kind, seed, arg)
            start = committed[0] if committed else seed
            replay = run(vanilla_cpu, fv, kind, start, arg)
            problems = []
            if left_alone and (start != seed or after != own[1] or (mon and own[0] and mon.raw != own[0].raw)):
                problems.append("an encounter that must be left alone was changed")
            if (mon is None) != (replay[0] is None):
                problems.append("made/cancelled differs from the unpatched game")
            elif mon is not None and (mon.raw, after) != (replay[0].raw, replay[1]):
                problems.append("differs from the unpatched game run from the committed state")
            if len(creates) != (1 if mon is not None and not arg.get("shiny") else len(creates)):
                problems.append(f"the game's creation code ran {len(creates)} times")
            if start != seed and (mon is None or not is_shiny(mon.pid)):
                problems.append("committed a state whose Pokemon is not shiny")
            moved += start != seed
            if mon is not None:
                made += 1
                shiny += is_shiny(mon.pid)
                if not left_alone:
                    searched += 1
                    shinies += is_shiny(mon.pid)
            if problems:
                failures += 1
                print(f"  FAIL {name} from {seed:#010x}: {'; '.join(problems)}")
        print(f"{name}: {made} made, {shiny} shiny, start moved {moved} times")

    target = 1 - (1 - 1 / 8192) ** hook.attempts
    sigma = math.sqrt(max(searched * target * (1 - target), 1e-9))
    print(f"shiny rate (searched entries): {shinies} in {searched}, "
          f"expected {target * searched:.1f} +/- {2 * sigma:.1f} at 2 sigma")
    print(f"{time.time() - started:.0f} s; {'PASS' if failures == 0 else f'FAIL ({failures})'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
