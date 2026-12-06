#!/usr/bin/env python3
"""Build a harmless test ROM that proves the free-RAM plan on a real emulator.

The ROM gets one extra ARM9 autoload block, copied by the game's own boot code
to 0x023C8000-0x023E0000: main RAM above the game's heaps that nothing uses.
The block holds a tiny hook and fills the rest of the 96 KB with a pattern.

The hook runs each time a wild Pokemon is created (overlay 6, 0x0223C968),
checks the whole pattern, and sets the Pokemon's level:

- level 1:   the hook ran from the new block and all 96 KB were still intact
- level 100: something in the game overwrote part of the block

Level 1 (not something high) because the first wild Pokemon is the Starly in
the starter-selection battle, which you can't run from and must win.

Nothing else changes, so a playthrough with this ROM shows whether the space
stays untouched through battles, menus, saving, Poketch, PC and so on.

    python tools/build_space_test.py [--output .work/diamond_test.nds]
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kirapatch_ds.patcher import ThumbPatchBuilder, encode_thumb_bl  # noqa: E402
from kirapatch_ds.rom_layout import RomImage  # noqa: E402

DIAMOND_EU_REV5_SHA1 = "66d2fbfb0dbc1f86a3d726971196989b950092bc"

BLOCK_START = 0x023C8000
BLOCK_END = 0x023E0000
CANARY_START = BLOCK_START + 0x100
CANARY_KEY = 0x4B495241  # "KIRA"
LEVEL_INTACT, LEVEL_DAMAGED = 1, 100

OVERLAY_6 = 6
OVERLAY_6_RAM = 0x022396A0
WILD_CREATE_MON = 0x0223C968
# push {r4-r7,lr}; sub sp,#0x14; adds r7,r0,#0; movs r0,#0xb; str r1,[sp,#0xc]
WILD_CREATE_MON_PROLOGUE = bytes.fromhex("f0b585b0071c0b200391")
PATCH_AT = WILD_CREATE_MON + 2  # replaces "sub sp,#0x14; adds r7,r0,#0" with a BL


def canary_word(address: int) -> int:
    return address ^ CANARY_KEY


def build_hook() -> bytes:
    """Thumb code at BLOCK_START, entered by BL from inside the wild-creation prologue.

    It redoes the two replaced instructions, checks the pattern using only
    registers the prologue hasn't loaded yet (r4-r7), sets r1 (the level
    argument, stored right after the return) and returns.
    """
    t = ThumbPatchBuilder()
    t.emit_halfword(0xB085)                  # sub sp, #0x14       (replaced instruction)
    t.emit_ldr_literal(4, "canary_start")
    t.emit_ldr_literal(5, "canary_end")
    t.emit_ldr_literal(6, "canary_key")
    t.label("loop")
    t.emit_halfword(0x6827)                  # ldr r7, [r4]
    t.emit_halfword(0x4067)                  # eors r7, r4
    t.emit_halfword(0x42B7)                  # cmp r7, r6
    t.emit_b_cond("ne", "damaged")
    t.emit_halfword(0x3404)                  # adds r4, #4
    t.emit_halfword(0x42AC)                  # cmp r4, r5
    t.emit_b_cond("lo", "loop")
    t.emit_halfword(0x2100 | LEVEL_INTACT)   # movs r1, #1
    t.emit_b("done")
    t.label("damaged")
    t.emit_halfword(0x2100 | LEVEL_DAMAGED)  # movs r1, #100
    t.label("done")
    t.emit_halfword(0x1C07)                  # adds r7, r0, #0     (replaced instruction)
    t.emit_halfword(0x4770)                  # bx lr
    t.align(4)
    t.label("canary_start")
    t.emit_word(CANARY_START)
    t.label("canary_end")
    t.emit_word(BLOCK_END)
    t.label("canary_key")
    t.emit_word(CANARY_KEY)
    return t.build(BLOCK_START)


def build_payload() -> bytes:
    hook = build_hook()
    if len(hook) > CANARY_START - BLOCK_START:
        raise SystemExit("hook too large for its slot")
    payload = bytearray(hook + bytes(CANARY_START - BLOCK_START - len(hook)))
    for address in range(CANARY_START, BLOCK_END, 4):
        payload += struct.pack("<I", canary_word(address))
    return bytes(payload)


def build_rom(clean: bytes) -> tuple[bytes, list[str]]:
    if hashlib.sha1(clean).hexdigest() != DIAMOND_EU_REV5_SHA1:
        raise SystemExit("this test ROM is only for Pokemon - Diamond Version (Europe) (Rev 5)")
    rom = RomImage(clean)
    moved = rom.add_arm9_autoload(BLOCK_START, build_payload())

    file_id = rom.overlay_file_id(OVERLAY_6)
    overlay = bytearray(rom.file_data(file_id))
    at = WILD_CREATE_MON - OVERLAY_6_RAM
    if overlay[at:at + len(WILD_CREATE_MON_PROLOGUE)] != WILD_CREATE_MON_PROLOGUE:
        raise SystemExit("overlay 6 does not have the expected wild-creation prologue")
    overlay[PATCH_AT - OVERLAY_6_RAM:PATCH_AT - OVERLAY_6_RAM + 4] = encode_thumb_bl(PATCH_AT, BLOCK_START)
    rom.write_file(file_id, bytes(overlay))
    return rom.finalize(), moved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--rom", type=Path, help="clean dump (default: found in .nds/ by checksum)")
    parser.add_argument("--output", type=Path, default=ROOT / ".work" / "diamond_test.nds")
    args = parser.parse_args()
    if args.rom:
        clean = args.rom.read_bytes()
    else:
        sys.path.insert(0, str(ROOT / "tools"))
        from ds_cpu import find_rom
        clean = find_rom().read_bytes()
    patched, moved = build_rom(clean)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched)
    print(f"Moved to the end of the ROM: {', '.join(moved) or 'nothing'}")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
