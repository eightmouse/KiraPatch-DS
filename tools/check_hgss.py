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
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ds_cpu import POKEMON_SIZE, STACK_TOP, SYMBOLS, DsCpu, decode_pokemon, find_rom  # noqa: E402
from unicorn.arm_const import (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,  # noqa: E402
                               UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP)
KEPT_REGS = (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
             UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11)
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
SAFARI_GET = 0x0202F57C             # Save_SafariZone_Get
SAFARI_AREA_SET = 0x0202F630        # SafariZone_GetAreaSet
SAFARI_AREA = 0x0224E340            # ov02_0224E340: which Safari area the player is in
TIME_OF_DAY = 0x02014830            # GF_RTC_GetTimeOfDayWildParam
BUG_CONTEST_GET = 0x0206DB28        # FieldSystem_BugContest_Get
STAMP_TRAINER = 0x020720FC          # sub_020720FC: ball, met data and the player as trainer (needs a real profile)
DEX_RECORD = 0x0202ECC0             # UpdatePokedexWithReceivedSpecies
ROAMERS_GET = 0x0202D9C4            # Save_Roamers_Get
ROAMER_SAVE_SIZE = 0x68
SAVE_DATA_PTR = 0x021D2228          # sSaveDataPtr (save.c), read by SaveData_Get

SAFARI = [(43, 15, 15), (69, 16, 16), (161, 17, 17), (163, 15, 15), (174, 14, 14),
          (231, 16, 16), (190, 18, 18), (203, 17, 17), (229, 20, 20), (241, 21, 21)]
BUGS = [(123, 13, 14, 80), (127, 13, 14, 60), (14, 7, 18, 50), (11, 9, 18, 40), (12, 12, 15, 30),
        (15, 12, 15, 20), (48, 10, 16, 15), (46, 10, 17, 10), (10, 7, 18, 5), (13, 7, 18, 0)]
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
        cpu.write_u32(self.profile + 0x10, OT_ID)                        # what the visible-half read sees
        self.roamers = cpu.alloc(ROAMER_SAVE_SIZE)
        cpu.hle(ROAMERS_GET, lambda: self.roamers)
        cpu.write_u32(SAVE_DATA_PTR, self.save)
        self.field = cpu.alloc(0x100)
        cpu.write_u32(self.field + 0xC, self.save)
        cpu.write_u32(self.field + 0x20, self.location)
        self.enemy_party = cpu.make_party()
        self.setup = cpu.alloc(0x200)
        for slot in range(4):
            cpu.write_u32(self.setup + 4 + 4 * slot, self.enemy_party)
        dex = cpu.alloc(0x400)
        self.bug_contest = cpu.alloc(0x100)
        for i, (species, low, high, rate) in enumerate(BUGS):
            cpu.write(self.bug_contest + 0x20 + 8 * i, struct.pack("<HBBBBxx", species, low, high, rate, 0))
        self.safari_loads = 0
        cpu.hle(SAFARI_GET, lambda: self.save)
        cpu.hle(SAFARI_AREA_SET, lambda: self.save)
        cpu.hle(SAFARI_AREA, lambda: 2)
        cpu.hle(TIME_OF_DAY, lambda: 1)
        cpu.hle(dw.HGSS_SAFARI_LOAD_SLOTS, self._safari_slots)
        cpu.hle(BUG_CONTEST_GET, lambda: self.bug_contest)
        self.calls: dict[str, int] = {}
        for name, address in (("trainer stamp", STAMP_TRAINER), ("dex record", DEX_RECORD)):
            cpu.hle(address, lambda name=name: self.calls.__setitem__(name, self.calls.get(name, 0) + 1))
        cpu.hle(SAVE_PARTY_GET, lambda: self.player_party)
        cpu.hle(SAVE_VARS_FLAGS_GET, lambda: self.save)
        cpu.hle(ALPH_PUZZLE_FLAG, lambda: 0)
        cpu.hle(SAVE_POKEDEX_GET, lambda: dex)
        cpu.hle(SAVE_PROFILE_GET, lambda: self.profile)
        cpu.hle(PROFILE_TRAINER_ID, lambda: OT_ID)

    def _safari_slots(self) -> int:
        """SafariZoneAreaSet_LoadAreaEncounters: the area's 10 slots, on the heap (a file read in the game)."""
        self.safari_loads += 1
        slots = self.cpu.alloc(8 * len(SAFARI))
        for i, (species, low, high) in enumerate(SAFARI):
            self.cpu.write(slots + 8 * i, struct.pack("<IHH", species, high, low))
        return slots

    def reset(self) -> None:
        self.calls.clear()
        self.cpu.write(self.enemy_party, struct.pack("<II", 6, 0) + bytes(6 * POKEMON_SIZE))
        self.cpu.write_u32(self.player_party + 4, 1)          # just the lead; a gift joins as the second
        self.cpu.write(self.player_party + 8 + POKEMON_SIZE, bytes(5 * POKEMON_SIZE))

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
        elif kind == "roamer":
            cpu.write(f.roamers, bytes(ROAMER_SAVE_SIZE))
            cpu.rng = seed
            cpu.call(dw.HGSS_CREATE_ROAMER, f.save, arg["index"], watch=watch or {}, max_instructions=BUDGET)
            record = cpu.read(f.roamers, ROAMER_SAVE_SIZE)
            pid = struct.unpack_from("<I", record, 0x10 + 0x14 * arg["index"] + 8)[0]
            return types.SimpleNamespace(raw=record, pid=pid), cpu.rng
        elif kind == "gift":
            cpu.rng = seed
            cpu.call(dw.HGSS_ADDRESSES[dw.GIVE_MON], 0x0B, f.save, arg["species"], arg["level"], 0, 0, 0, 4, 0x0C,
                     watch=watch or {}, max_instructions=BUDGET)
            after = cpu.rng
            count = cpu.read_u32(f.player_party + 4)
            mon = decode_pokemon(cpu.read(f.player_party + 8 + POKEMON_SIZE, POKEMON_SIZE)) if count > 1 else None
            return mon, after
        elif kind in ("safari", "bug_contest"):
            gen = f.encounter_gen(arg.get("repel", False))
            cpu.rng = seed
            entry = dw.HGSS_GENERATE_SAFARI if kind == "safari" else dw.HGSS_GENERATE_BUG_CONTEST
            cpu.call(entry, f.field, f.lead, arg.get("rod", 0xFF), gen, arg.get("type", LAND), 1, f.setup,
                     watch=watch or {}, max_instructions=BUDGET)
            index = 0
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
    ("safari", "Safari Zone grass", {"type": LAND}, 66),
    ("safari", "Safari Zone, Synchronize lead", {"type": LAND}, 28),
    ("safari", "Safari Zone surfing", {"type": SURF}, 66),
    ("safari", "Safari Zone fishing, Super Rod", {"type": FISH, "rod": 2}, 66),
    ("safari", "Safari Zone, Cute Charm lead", {"type": LAND}, 56),
    ("bug_contest", "Bug-Catching Contest", {}, 66),
    ("bug_contest", "Bug-Catching Contest, Synchronize lead", {}, 28),
    ("roamer", "roaming Raikou", {"index": 0}, 66),
    ("roamer", "roaming Entei", {"index": 1}, 66),
    ("roamer", "roaming Latios", {"index": 3}, 66),
    ("gift", "starter (Cyndaquil L5)", {"species": 155, "level": 5}, 66),
    ("gift", "starter (Chikorita L5)", {"species": 152, "level": 5}, 66),
    ("gift", "Kanto starter (Squirtle L5)", {"species": 7, "level": 5}, 66),
    ("gift", "gift Eevee L5", {"species": 133, "level": 5}, 66),
    ("scripted", "scripted battle (Lugia L45)", {"species": 249, "level": 45}, 66),
    ("scripted", "scripted battle, Synchronize lead (Suicune L40)", {"species": 245, "level": 40}, 28),
    ("scripted", "Sudowoodo L20", {"species": 185, "level": 20}, 66),
    ("scripted", "Red Gyarados (forced shiny, left alone)", {"species": 130, "level": 30, "shiny": 1}, 66),
]


def check_starters(patched_cpu: DsCpu, vanilla_cpu: DsCpu, hook, rng: random.Random, count: int) -> tuple[int, int, int]:
    """The starter scene: CreateMon(mon, species, 5, 32, FALSE, 0, OT_ID_PLAYER_ID, 0) for Chikorita, Cyndaquil
    and Totodile in a row, through the hook's call-site entry. Each creation must match the unpatched
    CreateMon run from the state the hook committed for it, and a moved state must give a shiny."""
    create = dw.HGSS_ADDRESSES[dw.CREATE_MON]
    entry = dw.BLOCK_START + hook.entry_offsets["starter"]
    failures = made = shiny = 0
    Field(patched_cpu, 66), Field(vanilla_cpu, 66)                  # the save and profile stand-ins
    for _ in range(count):
        seed = rng.getrandbits(32)
        mark = patched_cpu.heap_mark()
        patched_cpu.rng = seed
        for species in (152, 155, 158):
            before, committed = patched_cpu.rng, []
            mon = patched_cpu.alloc(POKEMON_SIZE)
            # A call site's caller keeps r4-r11 and its stack across the call (the scene's loop does).
            kept = {reg: 0x0BAD0000 + n for n, reg in enumerate(KEPT_REGS)}
            for reg, value in kept.items():
                patched_cpu.uc.reg_write(reg, value)
            patched_cpu.call(entry, mon, species, 5, 32, 0, 0, 0, 0, max_instructions=BUDGET,
                             watch={create: lambda c: committed.append(c.rng)})
            changed = [n for n, (reg, value) in enumerate(kept.items()) if patched_cpu.uc.reg_read(reg) != value]
            stack_ok = patched_cpu.uc.reg_read(UC_ARM_REG_SP) == STACK_TOP - 16
            ours, after = decode_pokemon(patched_cpu.read(mon, POKEMON_SIZE)), patched_cpu.rng
            vmark = vanilla_cpu.heap_mark()
            vmon = vanilla_cpu.alloc(POKEMON_SIZE)
            vanilla_cpu.rng = committed[0]
            vanilla_cpu.call(create, vmon, species, 5, 32, 0, 0, 0, 0)
            replay, replay_after = decode_pokemon(vanilla_cpu.read(vmon, POKEMON_SIZE)), vanilla_cpu.rng
            vanilla_cpu.heap_release(vmark)
            problems = []
            if changed or not stack_ok:
                problems.append(f"the caller's registers r{', r'.join(str(4 + n) for n in changed)} / stack "
                                f"{'kept' if stack_ok else 'moved'} across the hook")
            if len(committed) != 1:
                problems.append(f"the real CreateMon ran {len(committed)} times")
            if (ours.raw, after) != (replay.raw, replay_after):
                problems.append("differs from the unpatched CreateMon run from the committed state")
            if committed[0] != before and not is_shiny(ours.pid):
                problems.append("committed a state whose starter is not shiny")
            made += 1
            shiny += is_shiny(ours.pid)
            if problems:
                failures += 1
                print(f"  FAIL starter {species} from {before:#010x}: {'; '.join(problems)}")
        patched_cpu.heap_release(mark)
    print(f"starter scene (all three, {count} times): {made} made, {shiny} shiny")
    # And through the scene's own task with its loop (the hook sits on its CreateMon call).
    fp, fv = Field(patched_cpu, 66), Field(vanilla_cpu, 66)
    scene_shiny = 0
    for _ in range(count):
        seed = rng.getrandbits(32)
        try:
            ours, state, stamps = run_starter_scene(patched_cpu, fp, seed)
            theirs, vstate, vstamps = run_starter_scene(vanilla_cpu, fv, seed)
        except Exception as error:                                     # a crash is a failure, not an abort
            failures += 1
            print(f"  FAIL starter scene from {seed:#010x}: {error}")
            continue
        problems = []
        if (state, stamps) != (vstate, vstamps) or state != 2:
            problems.append(f"the scene ended in state {state} with {stamps} stamps (game: {vstate}, {vstamps})")
        if [m.species for m in ours] != [152, 155, 158] or [m.level for m in ours] != [5, 5, 5]:
            problems.append(f"starters {[m.species for m in ours]} levels {[m.level for m in ours]}")
        scene_shiny += sum(is_shiny(m.pid) for m in ours)
        if problems:
            failures += 1
            print(f"  FAIL starter scene from {seed:#010x}: {'; '.join(problems)}")
    print(f"starter scene, the game's own task: {3 * count} starters, {scene_shiny} shiny")
    return failures, made, shiny


STARTER_TASK = 0x0209602C           # CreateStarter (choose_starter.c), the starter scene's task
SCENE_STAND_INS = {0x0205064C: "TaskManager_GetFieldSystem", 0x02050650: "TaskManager_GetEnvironment",
                   0x0200FA24: "BeginNormalPaletteFade", 0x0200FB5C: "IsPaletteFadeFinished",
                   0x0203B36C: "MapHeader_GetMapSec", 0x02028EA8: "Save_PlayerData_GetOptionsAddr",
                   0x0203F808: "ChooseStarter_LaunchApp", 0x0203E30C: "sub_0203E30C"}


def run_starter_scene(cpu: DsCpu, f: "Field", seed: int) -> tuple[list, int, int]:
    """The scene's own task at its creation step (state 1): the real loop makes all three starters."""
    env = cpu.alloc(8)
    cpu.write_u32(env, 1)
    options = cpu.alloc(0x10)
    results = {0x0205064C: f.field, 0x02050650: env, 0x0200FB5C: 1, 0x0203B36C: 5, 0x02028EA8: options}
    for address in SCENE_STAND_INS:
        cpu.hle(address, lambda address=address: results.get(address, 0))
    f.calls.clear()
    cpu.rng = seed
    cpu.call(STARTER_TASK, 0x0DEAD000, max_instructions=BUDGET)
    args = cpu.read_u32(env + 4)
    mons = [decode_pokemon(cpu.read(args + 8 + i * POKEMON_SIZE, POKEMON_SIZE)) for i in range(3)]
    return mons, cpu.read_u32(env), f.calls.get("trainer stamp", 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--odds", type=int, default=16)
    parser.add_argument("--count", type=int, default=40, help="encounters per scenario")
    parser.add_argument("--seed", type=int, default=2)
    parser.add_argument("--only", help="run only the scenarios whose name contains this text")
    parser.add_argument("--game", choices=sorted(k for k, g in dw.GAMES_BY_KEY.items() if g.entries is not None),
                        default="heartgold")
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
        entry = {"roamer": dw.HGSS_CREATE_ROAMER, "gift": dw.HGSS_ADDRESSES[dw.GIVE_MON], "wild": dw.HGSS_GENERATE_REGULAR, "safari": dw.HGSS_GENERATE_SAFARI,
                 "bug_contest": dw.HGSS_GENERATE_BUG_CONTEST, "scripted": dw.HGSS_GENERATE_SINGLE}[kind]
        left_alone = arg.get("battler") == 3 or arg.get("shiny")
        made = shiny = moved = 0
        most_loads = 0
        for _ in range(args.count):
            seed = rng.getrandbits(32)
            committed, creates = [], []
            fp.safari_loads = 0
            mon, after = run(patched_cpu, fp, kind, seed, arg, watch={
                entry + 6: lambda c: committed.append(c.rng),
                (dw.HGSS_ADDRESSES[dw.CREATE_MON] + 2 if kind in ("gift", "roamer") else dw.HGSS_CREATE + 2):
                    lambda c: creates.append(1)})
            patched_calls = dict(fp.calls)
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
            if kind == "gift" and patched_calls != fv.calls:
                problems.append(f"side effects {patched_calls} differ from the game's own {fv.calls}")
            if fp.safari_loads > 2:
                problems.append(f"the Safari slot list was loaded {fp.safari_loads} times (once per search, then the game's own)")
            most_loads = max(most_loads, fp.safari_loads)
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
        print(f"{name}: {made} made, {shiny} shiny, start moved {moved} times"
              + (f"; Safari list loads per encounter: at most {most_loads}" if kind == "safari" else ""))

    if not args.only or args.only in "starter scene":
        f, made, shiny = check_starters(patched_cpu, vanilla_cpu, hook, rng, args.count)
        failures += f
        searched += made
        shinies += shiny
    target = 1 - (1 - 1 / 8192) ** hook.attempts
    sigma = math.sqrt(max(searched * target * (1 - target), 1e-9))
    print(f"shiny rate (searched entries): {shinies} in {searched}, "
          f"expected {target * searched:.1f} +/- {2 * sigma:.1f} at 2 sigma")
    print(f"{time.time() - started:.0f} s; {'PASS' if failures == 0 else f'FAIL ({failures})'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
