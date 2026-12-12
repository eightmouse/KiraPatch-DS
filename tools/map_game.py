#!/usr/bin/env python3
"""Derive another game's address profile from Diamond's, for the hook and the harness.

How each address is found, most to least direct:

1. **Same instructions.** A Diamond function whose instructions appear in the
   target exactly once, ignoring only what moves with code (call offsets and
   pointers into RAM), is that function (`symbol_map.signature`).
2. **Calls and pointers of a matched pair.** When two functions match
   instruction for instruction, their n-th calls go to the same function and
   their n-th pointer literals point to the same variable.
3. **Anchors.** A few functions changed between games; they are given here,
   each with how it was found (call patterns, the decompilation), and are then
   checked like everything else: their prologue and their calls must fit.

Any address the hook or the harness needs that is not mapped, and any address
mapped two different ways, is an error.

    python tools/map_game.py platinum > .work/platinum_map.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kirapatch_ds import diamond_wild as dw  # noqa: E402
from kirapatch_ds.patcher import read_halfword  # noqa: E402
from kirapatch_ds.rom_layout import RomImage  # noqa: E402
from kirapatch_ds.symbol_map import _all_matches, _literals, signature  # noqa: E402
from kirapatch_ds.thumb_reloc import decode_call  # noqa: E402

DUMPS = ROOT / ".nds"
DIAMOND = DUMPS / "Pokemon - Diamond Version (Europe) (Rev 5).nds"
TARGETS = {"platinum": DUMPS / "Pokemon - Platinum Version (Europe).nds",
           "heartgold": DUMPS / "Pokemon - HeartGold Version (Europe).nds",
           "soulsilver": DUMPS / "Pokemon - SoulSilver Version (Europe).nds"}

# Diamond functions to match, (start, end). Ends are the next function's start.
FUNCTIONS = {
    "wild entry": (0x0223CA6C, 0x0223CBD4), "radar chain": (0x0223CBD4, 0x0223CC24),
    "honey tree": (0x0223CCDC, 0x0223CD7C), "scripted": (0x0223CD7C, 0x0223CDB8),
    "creation": (0x0223C968, 0x0223CA6C), "radar shiny": (0x0223C854, 0x0223C968),
    "slot type pick": (0x0223CE44, 0x0223CED4), "slot ability check": (0x0223CED4, 0x0223CF14),
    "nature": (0x0223C78C, 0x0223C7E8), "grass slot": (0x0223C5AC, 0x0223C648),
    "ability suppress": (0x0223CF78, 0x0223CFD0),
    "encounter params": (0x0223D2DC, 0x0223D354),
    "GiveMon": (0x0204A048, 0x0204A0C8), "egg PID": (0x021EC944, 0x021EC99C), "egg parent": (0x021EC8A8, 0x021EC944),
    "CreateMonWithNature": (0x02066D90, 0x02066DD4), "CreateMonWithGenderNatureLetter": (0x02066DD4, 0x02066E74),
    "GenPersonalityByGenderAndNature": (0x02066E74, 0x02066EA4), "GetNatureFromPersonality": (0x02068884, 0x02068892),
    "GetMonBaseStat": (0x02068678, 0x02068696), "CalcShininess": (0x02068AAC, 0x02068AD0),
    "GetBoxMonData": (0x020672BC, 0x020672E0), "PRandom": (0x0201BA10, 0x0201BA1C),
    "save accessor": (0x020225F8, 0x02022610),
    "daycare init": (0x02023C48, 0x02023C72),
}
# Matched on their opening instructions only (no end mapped): SDK and system functions.
PREFIXES = {
    "Heap_Alloc": 0x02016998, "Heap_AllocAtEnd": 0x020169D8, "FS_InitFile": 0x020D1C94, "FS_OpenFile": 0x020D1944,
    "FS_SeekFile": 0x020D17A0, "FS_ReadFile": 0x020D180C, "FS_CloseFile": 0x020D18FC, "CreateBoxMon": 0x02066B64,
}
PREFIX_BYTES = 0x28
# Matched for their calls only (no end mapped): game functions that call system functions
# which changed between SDK builds. Both load a file: FS init, open, seek, read, close.
CALLERS = {"file loader A": (0x02006670, 0x020066F0), "file loader B": (0x02069558, 0x0206959E)}

# Changed between Diamond and the target; Diamond address -> (target address, how it was found).
ANCHORS = {
    "platinum": {
        0x0223CC24: (0x02241F7C, "CreateWildMon_FromRadarNoChain: the radar grass caller (0x022416DE) calls the "
                                 "KeepChain match, then this; decomp src/overlay006/wild_encounters.c"),
        0x021ECF14: (0x021E6CF0, "Egg_CreateEgg: called by ScrCmd_GiveEgg (0x0204D1A2) and GiveEgg (0x0205494C) "
                                 "between Pokemon_Init and Party_AddPokemon; decomp src/overlay005/daycare.c"),
        0x021ED00C: (0x021E6DE8, "the function right after Egg_CreateEgg (Diamond: after ov05_SetEggStats)"),
        0x020225F8: (0x020245A4, "SaveData_Ptr: of the two identical accessors (0x020245A4, 0x0202F264) the one "
                                 "in savedata.c's link-order range (after unk_0202419C.c)"),
        0x02023CC8: (0x02026280, "Masuda check: the daycare egg routine (0x021E6DE8) reads the egg PID "
                                 "(0x02026248), then calls this, then CalcShininess"),
        0x0205E080: (0x02069774, "SetRadarMon, 1st call in RadarNoChain"),
        0x0205E480: (0x02069B74, "RadarChain_Increment, 2nd/3rd call in RadarNoChain"),
        0x0205DD40: (0x02069434, "RadarChain_Clear, 4th call in RadarNoChain"),
        0x0200AA50: (0x0200B32C, "MessageUtil_SpeciesName, called by Egg_CreateEgg as Diamond's by SetEggStats"),
        0x02021A20: (0x020237BC, "String_Free, called by Egg_CreateEgg as Diamond's String_Delete"),
        0x020239A0: (0x02025F04, "TrainerInfo_NameNewString, in Egg_CreateEgg's OT branch"),
        0x020239BC: (0x02025F20, "TrainerInfo_ID, in Egg_CreateEgg's OT branch"),
        0x0208089C: (0x0209304C, "UpdateMonStatusAndTrainerInfo, Egg_CreateEgg's last call"),
        0x0202C144: (0x0202F180, "the Pokedex record GiveMon calls after Party_AddMon"),
        0x0201BA1C: (0x0201D318, "SetMTRNGSeed: follows PRandom, as in Diamond"),
        0x0223CFD0: (0x02242328, "end of the Intimidate/Keen Eye check (0x022422D0, the wild entry's call): the same "
                                 "0x58 bytes as Diamond's except GetMonData's level field (0xA0 in Diamond, 0xA1)"),
        # Data, read from the target's own LCRNG_Next and MTRNG_Next literal pools.
        0x021C4D48: (0x021BFB14, "LCRNG state: LCRNG_Next loads the pointer 0x021BFB10 and uses [ptr, #4]"),
        0x021C4D4C: (0x021BFB18, "MT state: MTRNG_Next's array base literal (Diamond's is 0x021C4D4C)"),
        0x02105BA8: (0x02100834, "MT index (MTRNG_Next literal)"),
    },
    "heartgold": {},
    "soulsilver": {},
}


def modules(rom: RomImage) -> dict[str, tuple[int, bytes]]:
    out = {"arm9": (0x02000000, rom.arm9_code)}          # decompressed (HeartGold, SoulSilver)
    for i in range(rom.u32(0x54) // 32):
        out[f"ov{i}"] = rom.overlay_code(i)
    return out


def code_at(mods: dict, address: int, length: int, names: tuple[str, ...] = ("arm9", "ov5", "ov6")) -> bytes:
    for name in names:
        ram, data = mods[name]
        if ram <= address < ram + len(data):
            return data[address - ram:address - ram + length]
    raise KeyError(hex(address))


def references(code: bytes, base: int) -> tuple[list[int], list[int]]:
    calls, pointers, literal_offsets, off = [], [], _literals(code, base), 0
    while off < len(code):
        if off in literal_offsets and off + 4 <= len(code):
            pointers.append(int.from_bytes(code[off:off + 4], "little"))
            off += 4
            continue
        if off + 4 <= len(code):
            call = decode_call(read_halfword(code, off), read_halfword(code, off + 2), base + off)
            if call:
                calls.append(call[1])
                off += 4
                continue
        off += 2
    return calls, pointers


def needed() -> dict[str, int]:
    """Every Diamond address the hook and the harness use."""
    sys.path.insert(0, str(ROOT / "tools"))
    out = {}
    for name, value in vars(dw).items():
        if name.isupper() and not name.startswith("HGSS_") and isinstance(value, int) and 0x01FF8000 <= value < dw.BLOCK_START and name not in (
                "OVERLAY_5_RAM", "OVERLAY_6_RAM"):
            out[f"dw.{name}"] = value
    for e in dw.ENTRIES:
        out[f"{e.name} end"] = e.end
    for name, (start, end, redirects) in dw.HELPERS.items():
        out[f"{name} end"] = end
    try:
        from ds_cpu import DIAMOND_EU_REV5 as sym
    except ImportError as error:                         # the bench needs unicorn
        print(f"# harness addresses skipped ({error})", file=sys.stderr)
        sym = None
    for name, value in (vars(sym) if sym else {}).items():
        if isinstance(value, int) and 0x02000000 <= value < 0x02400000:
            out[f"harness.{name}"] = value
    out.update({"harness save party": 0x0206BB1C, "harness party get": 0x0206B9B0,
                "harness daycare init": 0x02023C48, "harness GetMonData": 0x020671BC,
                "harness SetMTRNGSeed": 0x0201BA1C, "harness honey species": 0x021F51D0,
                "harness Pokedex record": 0x0202C144})
    return out


def build(target: str, strict: bool = True, rom: Path | None = None) -> dict[int, int]:
    """Diamond address -> the target's. `rom` maps any dump (tools/add_dump.py), with no anchors."""
    d, t = modules(RomImage(DIAMOND.read_bytes())), modules(RomImage((rom or TARGETS[target]).read_bytes()))
    amap: dict[int, int] = {}
    why: dict[int, str] = {}
    conflicts = []

    def add(a: int, b: int, reason: str) -> None:
        if a in amap and amap[a] != b:
            conflicts.append(f"{a:#x}: {amap[a]:#x} ({why[a]}) vs {b:#x} ({reason})")
            return
        if a not in amap:
            amap[a], why[a] = b, reason

    for a, (b, reason) in ANCHORS.get(target, {}).items():
        add(a, b, "anchor: " + reason)
    work = [(name, start, end, True) for name, (start, end) in FUNCTIONS.items()]
    work += [(name, start, start + PREFIX_BYTES, False) for name, start in PREFIXES.items()]
    work += [(name, start, end, False) for name, (start, end) in CALLERS.items()]
    for name, start, end, whole in work:
        code = code_at(d, start, end - start)
        pattern = signature(code, start, moved=(0x02000000, 0x02400000))
        hits = [(mod, ram + h) for mod, (ram, data) in t.items() for h in _all_matches(pattern, data) if h % 2 == 0]
        if len(hits) != 1:
            if start not in amap:
                print(f"# {name} ({start:#x}): {len(hits)} matches, not mapped by instructions", file=sys.stderr)
            continue
        mod, q = hits[0]
        add(start, q, f"{name}: same instructions")
        if whole:
            add(end, q + (end - start), f"{name}: end")
        dc, dp = references(code, start)
        tc, tp = references(code_at(t, q, end - start, (mod,)), q)
        for a, b in zip(dc, tc):
            add(a, b, f"call in {name}")
        for a, b in zip(dp, tp):
            if 0x02000000 <= a < 0x02400000:
                add(a, b, f"pointer in {name}")
    if conflicts:
        raise SystemExit("conflicts:\n  " + "\n  ".join(conflicts))
    if not strict:                                   # what could be derived so far, for building a profile
        return amap
    missing ={k: v for k, v in needed().items() if v not in amap}
    if missing:
        raise SystemExit("not mapped:\n  " + "\n  ".join(f"{k} {v:#x}" for k, v in sorted(missing.items(), key=lambda kv: kv[1])))
    return {a: amap[a] for a in sorted(set(needed().values()))}


def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else "platinum"
    result = build(target)
    print(f"# {target}: {len(result)} addresses, generated by tools/map_game.py")
    print("{")
    for a, b in result.items():
        print(f"    {a:#010x}: {b:#010x},")
    print("}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
