"""Shiny odds for Diamond's wild encounters, the KiraPatch way.

At the start of the wild-encounter function (overlay 6, `0x0223CA6C`) the hook:

1. reads the RNG state `s0`; attempt 0 is the game's own attempt from `s0`
2. dry-runs further candidate states. Each dry run is the game's own code:
   copies of the encounter function, the creation step and the two PID
   helpers, run from the candidate state. Only the calls that would build the
   Pokemon or hand it to the battle are replaced, by a stand-in that records
   the personality value the game chose. Slot, level, lead abilities,
   Synchronize, Cute Charm, repel and the PID loop all run as the game runs
   them.
3. commits the first candidate whose Pokemon is shiny (or `s0` if none is
   found, if the game's own attempt is already shiny, or if the game's own
   attempt would be cancelled by a repel, Intimidate or Keen Eye)
4. hands over to the game's untouched function, from the committed state

Nothing is added to the game's own chain of rolls, and the shiny check is not
touched: the Pokemon is exactly what the unpatched game makes from the
committed state. The second Pokemon of a double battle is left alone, since
the game makes it straight after the first, from where the first ended.

Candidates follow the Gen 3 KiraPatch: spread over a window at a position
hashed from `s0`, so encounters close together test unrelated states.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from .patcher import ThumbPatchBuilder, encode_thumb_bl
from .rom_layout import RomImage
from .thumb_reloc import relocate_thumb

DIAMOND_EU_REV5_SHA1 = "66d2fbfb0dbc1f86a3d726971196989b950092bc"

LCG_MUL, LCG_ADD = 0x41C64E6D, 0x6073
SHINY_ONE_IN = 8192
MAX_ATTEMPTS = 1 << 16
# Candidates that the game would cancel (repel, Intimidate, Keen Eye) don't
# count as attempts, but the search still stops after this many dry runs per attempt.
MAX_ITERATION_FACTOR = 4

BLOCK_START = 0x023C8000          # free main RAM (notes/diamond_eu_rev5.md)
BLOCK_END = 0x023E0000

RNG_STATE = 0x021C4D48
OVERLAY_6 = 6
OVERLAY_6_RAM = 0x022396A0

WILD_ENCOUNTER = 0x0223CA6C       # the hooked entry
WILD_CREATE = 0x0223C968
CREATE_WITH_NATURE = 0x02066D90
CREATE_WITH_GENDER_NATURE_LETTER = 0x02066DD4
CREATE_MON = 0x02066ACC
ALLOC_MON_ZEROED = 0x020669C0
ZERO_MON_DATA = 0x02066978
SET_MON_DATA = 0x02067830
ADD_WILD_TO_BATTLE = 0x0223D1BC
HEAP_FREE = 0x02016A18
GET_MON_BASE_STAT = 0x02068678    # loads the species' base data from the cartridge on every call
SLOT_ABILITY_CHECK = 0x0223CED4   # Magnet Pull / Static
SLOT_TYPE_PICK = 0x0223CE44
GEN_PERSONALITY_BY_GENDER_NATURE = 0x02066E74

# (start, end) of each function the dry run copies. The ROM checksum fixes their bytes.
COPIED = {
    "wild_encounter": (WILD_ENCOUNTER, 0x0223CBD4),
    "wild_create": (WILD_CREATE, WILD_ENCOUNTER),
    "create_with_nature": (CREATE_WITH_NATURE, CREATE_WITH_GENDER_NATURE_LETTER),
    "create_with_gender_nature_letter": (CREATE_WITH_GENDER_NATURE_LETTER, GEN_PERSONALITY_BY_GENDER_NATURE),
    "slot_type_pick": (SLOT_TYPE_PICK, SLOT_ABILITY_CHECK),
    "slot_ability_check": (SLOT_ABILITY_CHECK, 0x0223CF14),
    "gen_personality": (GEN_PERSONALITY_BY_GENDER_NATURE, 0x02066EA4),
}

# The hook replaces `sub sp,#0x14; str r1,[sp,#0xc]` right after the entry's push.
HOOK_SITE = WILD_ENCOUNTER + 2
ENTRY_BYTES = bytes.fromhex("f0b585b003910027")    # push {r4-r7,lr}; sub sp,#0x14; str r1,[sp,#0xc]; movs r7,#0

# Block layout (offsets from BLOCK_START).
COPY_OFFSETS = {
    "wild_encounter": 0x400,
    "wild_create": 0x580,
    "create_with_nature": 0x690,
    "create_with_gender_nature_letter": 0x6E0,
    "slot_type_pick": 0x780,
    "slot_ability_check": 0x810,
    "gen_personality": 0x850,
}
TABLE_OFFSET = 0x880              # LCG jumps of 2^k steps, 8 bytes each
VARS_OFFSET = 0x980               # +0 reached, +4 personality, +8 next cache slot
DUMMY_MON_OFFSET = 0x9C0          # what the copied AllocMonZeroed returns; never written
# Base data the dry runs need (gender ratio, types), cached: the game reads it
# from the cartridge on every GetMonBaseStat call, which made a search take
# seconds on a real DS. Entries: (0x80000000 | species << 8 | field, value).
CACHE_OFFSET = 0xA00
CACHE_ENTRIES = 64
BLOCK_SIZE = 0xC00


def lcg_jump(steps: int) -> tuple[int, int]:
    """(mul, add) that advance the LCG by `steps` in one multiply-add."""
    mul, add, jm, ja = LCG_MUL, LCG_ADD, 1, 0
    steps &= 0xFFFFFFFF
    while steps:
        if steps & 1:
            jm, ja = (jm * mul) & 0xFFFFFFFF, (ja * mul + add) & 0xFFFFFFFF
        add = (add * (mul + 1)) & 0xFFFFFFFF
        mul = (mul * mul) & 0xFFFFFFFF
        steps >>= 1
    return jm, ja


def attempts_for_odds(odds: int) -> int:
    """Attempts n (vanilla's own included) with 1 - (1 - 1/8192)^n closest to 1/odds."""
    if odds < 1 or odds > SHINY_ONE_IN:
        raise ValueError(f"odds must be between 1 and {SHINY_ONE_IN}")
    if odds == 1:
        return MAX_ATTEMPTS
    p, target = 1 / SHINY_ONE_IN, 1 / odds
    raw = math.log1p(-target) / math.log1p(-p)
    low, high = max(1, math.floor(raw)), max(1, math.ceil(raw))
    best = min((low, high), key=lambda n: abs(1 - (1 - p) ** n - target))
    return min(best, MAX_ATTEMPTS)


def search_window(attempts: int) -> tuple[int, int]:
    """(window, stride): candidates sit at (i * stride) mod window past the hashed start."""
    window = 1 << 16
    while window < attempts * 1024 and window < 1 << 24:
        window <<= 1
    return window, int(window * 0.6180339887) | 1


def search_span(window: int) -> int:
    """The window starts at a position hashed from s0, this many steps ahead at most."""
    return max(window * 16, 1 << 22)


@dataclass(frozen=True)
class WildHook:
    odds: int
    attempts: int
    window: int
    stride: int
    span: int
    payload: bytes          # the autoload block for BLOCK_START

    @property
    def vars_address(self) -> int:
        return BLOCK_START + VARS_OFFSET


def _function(arm9: bytes, overlay6: bytes, start: int, end: int) -> bytes:
    if OVERLAY_6_RAM <= start < OVERLAY_6_RAM + len(overlay6):
        return overlay6[start - OVERLAY_6_RAM:end - OVERLAY_6_RAM]
    return arm9[start - 0x02000000:end - 0x02000000]


def build_wild_hook(arm9: bytes, overlay6: bytes, odds: int) -> WildHook:
    attempts = attempts_for_odds(odds)
    if attempts < 2:
        raise ValueError("these odds need no search; leave the game unpatched")
    window, stride = search_window(attempts)
    span = search_span(window)
    bits = span.bit_length() - 1
    if (1 << bits) != span or bits > 32:
        raise ValueError("span must be a power of two")

    def at(name: str) -> int:
        return BLOCK_START + COPY_OFFSETS[name]

    t = ThumbPatchBuilder()
    rng = "lit_rng"

    # ---- hook: entered by `bl` from 0x0223CA6E, after the entry's push {r4-r7,lr}.
    # Frame: [sp+0..8] stack arguments for the dry runs, [sp+0xc] s0,
    # [sp+0x10] dry-run budget, [sp+0x20..0x2c] r0-r3, [sp+0x30] lr,
    # [sp+0x48..0x50] the caller's stack arguments (kind, battler, battle).
    t.label("hook")
    t.emit_halfword(0xB50F)                 # push {r0-r3,lr}
    t.emit_halfword(0xB088)                 # sub sp,#0x20
    for i in range(3):
        t.emit_halfword(0x9812 + i)         # ldr r0,[sp,#0x48+4i]
        t.emit_halfword(0x9000 + i)         # str r0,[sp,#4i]
    t.emit_halfword(0x9801)                 # ldr r0,[sp,#4]: battler
    t.emit_halfword(0x2803)                 # cmp r0,#3: second Pokemon of a double battle
    t.emit_b_cond("eq", "run")
    t.emit_ldr_literal(1, rng)
    t.emit_halfword(0x680F)                 # ldr r7,[r1]: s0
    t.emit_halfword(0x9703)                 # str r7,[sp,#0xc]
    t.emit_halfword(0x1C38)                 # adds r0,r7,#0
    t.emit_bl("eval")                       # attempt 0: the game's own
    t.emit_halfword(0x2801)                 # cmp r0,#1: made, not shiny?
    t.emit_b_cond("ne", "commit_s0")        # shiny already, or cancelled: the game's own
    # r6 = advance(s0, hash(s0)), the start of this encounter's window.
    t.emit_ldr_literal(0, "lit_golden")
    t.emit_halfword(0x4378)                 # muls r0,r7
    t.emit_halfword(0x0800 | ((32 - bits) << 6))   # lsrs r0,r0,#(32-bits)
    t.emit_halfword(0x1C3E)                 # adds r6,r7,#0
    t.emit_ldr_literal(4, "lit_table")
    t.label("hash_loop")
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("eq", "hash_done")
    t.emit_halfword(0x0840)                 # lsrs r0,r0,#1
    t.emit_b_cond("cc", "hash_skip")
    t.emit_halfword(0x6821)                 # ldr r1,[r4]
    t.emit_halfword(0x434E)                 # muls r6,r1
    t.emit_halfword(0x6861)                 # ldr r1,[r4,#4]
    t.emit_halfword(0x1876)                 # adds r6,r6,r1
    t.label("hash_skip")
    t.emit_halfword(0x3408)                 # adds r4,#8
    t.emit_b("hash_loop")
    t.label("hash_done")
    t.emit_halfword(0x2500)                 # movs r5,#0: offset in the window
    t.emit_ldr_literal(7, "lit_attempts")   # candidates left to count
    t.emit_ldr_literal(0, "lit_budget")
    t.emit_halfword(0x9004)                 # str r0,[sp,#0x10]
    t.label("next_candidate")
    t.emit_ldr_literal(1, "lit_stride")
    t.emit_halfword(0x186D)                 # adds r5,r5,r1
    t.emit_ldr_literal(1, "lit_window")
    t.emit_halfword(0x428D)                 # cmp r5,r1
    t.emit_b_cond("lo", "no_wrap")
    t.emit_halfword(0x1A6D)                 # subs r5,r5,r1
    t.emit_ldr_literal(1, "lit_wrap_mul")
    t.emit_halfword(0x434E)                 # muls r6,r1
    t.emit_ldr_literal(1, "lit_wrap_add")
    t.emit_halfword(0x1876)                 # adds r6,r6,r1
    t.emit_b("try")
    t.label("no_wrap")
    t.emit_ldr_literal(1, "lit_step_mul")
    t.emit_halfword(0x434E)                 # muls r6,r1
    t.emit_ldr_literal(1, "lit_step_add")
    t.emit_halfword(0x1876)                 # adds r6,r6,r1
    t.label("try")
    t.emit_halfword(0x1C30)                 # adds r0,r6,#0
    t.emit_bl("eval")
    t.emit_halfword(0x2802)                 # cmp r0,#2: shiny?
    t.emit_b_cond("eq", "commit_r6")
    t.emit_halfword(0x9904)                 # ldr r1,[sp,#0x10]
    t.emit_halfword(0x3901)                 # subs r1,#1
    t.emit_halfword(0x9104)                 # str r1,[sp,#0x10]
    t.emit_b_cond("eq", "commit_s0")        # budget spent
    t.emit_halfword(0x2800)                 # cmp r0,#0: cancelled, doesn't count
    t.emit_b_cond("eq", "next_candidate")
    t.emit_halfword(0x3F01)                 # subs r7,#1
    t.emit_b_cond("ne", "next_candidate")
    t.label("commit_s0")
    t.emit_halfword(0x9803)                 # ldr r0,[sp,#0xc]
    t.emit_b("commit")
    t.label("commit_r6")
    t.emit_halfword(0x1C30)                 # adds r0,r6,#0
    t.label("commit")
    t.emit_ldr_literal(1, rng)
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.label("run")                          # the game's own function, from here on untouched
    t.emit_halfword(0xB008)                 # add sp,#0x20
    t.emit_halfword(0xBC1F)                 # pop {r0-r4}: r4 = return into 0x0223CA72
    t.emit_halfword(0xB085)                 # sub sp,#0x14      (replaced)
    t.emit_halfword(0x9103)                 # str r1,[sp,#0xc]  (replaced)
    t.emit_halfword(0x4720)                 # bx r4

    # ---- eval(state): one dry run. Returns 0 cancelled, 1 made but not shiny, 2 shiny.
    # Frame: the hook's frame starts at sp+0x18.
    t.label("eval")
    t.emit_halfword(0xB510)                 # push {r4,lr}
    t.emit_halfword(0xB084)                 # sub sp,#0x10
    t.emit_ldr_literal(1, rng)
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_ldr_literal(4, "lit_vars")
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6020)                 # str r0,[r4]: not reached yet
    for i in range(3):
        t.emit_halfword(0x9806 + i)         # ldr r0,[sp,#0x18+4i]
        t.emit_halfword(0x9000 + i)         # str r0,[sp,#4i]
    for reg in range(4):
        t.emit_halfword(0x9800 | (reg << 8) | (0x0E + reg))   # ldr rN,[sp,#0x38+4N]
    t.emit_bl(at("wild_encounter"))
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6821)                 # ldr r1,[r4]
    t.emit_halfword(0x2900)                 # cmp r1,#0
    t.emit_b_cond("eq", "eval_done")        # cancelled before creation
    t.emit_halfword(0x6860)                 # ldr r0,[r4,#4]: personality
    t.emit_halfword(0x9910)                 # ldr r1,[sp,#0x40]: encounter params
    t.emit_halfword(0x6809)                 # ldr r1,[r1]: the OT ID the game gives the Pokemon
    t.emit_halfword(0x4048)                 # eors r0,r1
    t.emit_halfword(0x0C01)                 # lsrs r1,r0,#16
    t.emit_halfword(0x0400)                 # lsls r0,r0,#16
    t.emit_halfword(0x0C00)                 # lsrs r0,r0,#16
    t.emit_halfword(0x4048)                 # eors r0,r1
    t.emit_halfword(0x2808)                 # cmp r0,#8
    t.emit_halfword(0x2001)                 # movs r0,#1 (keeps C)
    t.emit_b_cond("hs", "eval_done")
    t.emit_halfword(0x2002)                 # movs r0,#2
    t.label("eval_done")
    t.emit_halfword(0xB004)                 # add sp,#0x10
    t.emit_halfword(0xBD10)                 # pop {r4,pc}

    # ---- stand-ins for the calls a dry run must not make.
    t.label("stub_create_mon")              # CreateMon: record the personality (stack argument 2)
    t.emit_halfword(0x9801)                 # ldr r0,[sp,#4]
    t.emit_ldr_literal(1, "lit_vars")
    t.emit_halfword(0x6048)                 # str r0,[r1,#4]
    t.emit_halfword(0x2001)                 # movs r0,#1
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_halfword(0x4770)                 # bx lr
    t.label("stub_alloc_mon")               # AllocMonZeroed: a placeholder nobody writes
    t.emit_ldr_literal(0, "lit_dummy")
    t.emit_halfword(0x4770)
    t.label("stub_base_stat")               # GetMonBaseStat(species, field), cached
    t.emit_halfword(0xB570)                 # push {r4-r6,lr}
    t.emit_halfword(0x0204)                 # lsls r4,r0,#8
    t.emit_halfword(0x430C)                 # orrs r4,r1
    t.emit_halfword(0x2201)                 # movs r2,#1
    t.emit_halfword(0x07D2)                 # lsls r2,r2,#31
    t.emit_halfword(0x4314)                 # orrs r4,r2: key
    t.emit_ldr_literal(5, "lit_cache")
    t.emit_ldr_literal(6, "lit_cache_end")
    t.label("cache_scan")
    t.emit_halfword(0x682A)                 # ldr r2,[r5]
    t.emit_halfword(0x42A2)                 # cmp r2,r4
    t.emit_b_cond("eq", "cache_hit")
    t.emit_halfword(0x3508)                 # adds r5,#8
    t.emit_halfword(0x42B5)                 # cmp r5,r6
    t.emit_b_cond("lo", "cache_scan")
    t.emit_bl(GET_MON_BASE_STAT)            # miss: the game's own lookup (r0, r1 unchanged)
    t.emit_ldr_literal(5, "lit_cache_next")
    t.emit_halfword(0x682E)                 # ldr r6,[r5]: offset of the slot to fill
    t.emit_ldr_literal(2, "lit_cache")
    t.emit_halfword(0x1992)                 # adds r2,r2,r6
    t.emit_halfword(0x6014)                 # str r4,[r2]
    t.emit_halfword(0x6050)                 # str r0,[r2,#4]
    t.emit_halfword(0x3608)                 # adds r6,#8
    t.emit_ldr_literal(1, "lit_cache_bytes")
    t.emit_halfword(0x428E)                 # cmp r6,r1
    t.emit_b_cond("lo", "cache_store")
    t.emit_halfword(0x2600)                 # movs r6,#0
    t.label("cache_store")
    t.emit_halfword(0x602E)                 # str r6,[r5]
    t.emit_halfword(0xBD70)                 # pop {r4-r6,pc}
    t.label("cache_hit")
    t.emit_halfword(0x6868)                 # ldr r0,[r5,#4]
    t.emit_halfword(0xBD70)                 # pop {r4-r6,pc}
    t.label("stub_add_to_battle")           # ov06_0223D1BC: report success, add nothing
    t.emit_halfword(0x2001)
    t.label("stub_nothing")                 # ZeroMonData, SetMonData, Heap_Free
    t.emit_halfword(0x4770)

    t.align(4)
    for label, value in (
        ("lit_rng", RNG_STATE),
        ("lit_golden", 0x9E3779B1),
        ("lit_table", BLOCK_START + TABLE_OFFSET),
        ("lit_attempts", attempts - 1),
        ("lit_budget", (attempts - 1) * MAX_ITERATION_FACTOR),
        ("lit_stride", stride),
        ("lit_window", window),
        ("lit_wrap_mul", lcg_jump(stride - window)[0]),
        ("lit_wrap_add", lcg_jump(stride - window)[1]),
        ("lit_step_mul", lcg_jump(stride)[0]),
        ("lit_step_add", lcg_jump(stride)[1]),
        ("lit_vars", BLOCK_START + VARS_OFFSET),
        ("lit_dummy", BLOCK_START + DUMMY_MON_OFFSET),
        ("lit_cache", BLOCK_START + CACHE_OFFSET),
        ("lit_cache_end", BLOCK_START + CACHE_OFFSET + 8 * CACHE_ENTRIES),
        ("lit_cache_bytes", 8 * CACHE_ENTRIES),
        ("lit_cache_next", BLOCK_START + VARS_OFFSET + 8),
    ):
        t.label(label)
        t.emit_word(value)
    code = t.build(BLOCK_START)
    if len(code) > min(COPY_OFFSETS.values()):
        raise ValueError("hook code overlaps the copied functions")

    def stub(name: str) -> int:
        return BLOCK_START + t.labels[name]

    redirects = {
        "wild_encounter": {WILD_CREATE: at("wild_create"), SLOT_ABILITY_CHECK: at("slot_ability_check")},
        "wild_create": {
            ALLOC_MON_ZEROED: stub("stub_alloc_mon"),
            ZERO_MON_DATA: stub("stub_nothing"),
            SET_MON_DATA: stub("stub_nothing"),
            HEAP_FREE: stub("stub_nothing"),
            ADD_WILD_TO_BATTLE: stub("stub_add_to_battle"),
            CREATE_WITH_NATURE: at("create_with_nature"),
            CREATE_WITH_GENDER_NATURE_LETTER: at("create_with_gender_nature_letter"),
            GET_MON_BASE_STAT: stub("stub_base_stat"),
        },
        "create_with_nature": {CREATE_MON: stub("stub_create_mon")},
        "create_with_gender_nature_letter": {CREATE_MON: stub("stub_create_mon"),
                                             GEN_PERSONALITY_BY_GENDER_NATURE: at("gen_personality")},
        "slot_ability_check": {SLOT_TYPE_PICK: at("slot_type_pick")},
        "slot_type_pick": {GET_MON_BASE_STAT: stub("stub_base_stat")},
        "gen_personality": {GET_MON_BASE_STAT: stub("stub_base_stat")},
    }

    payload = bytearray(BLOCK_SIZE)
    payload[:len(code)] = code
    for name, (start, end) in COPIED.items():
        original = _function(arm9, overlay6, start, end)
        if len(original) != end - start:
            raise ValueError(f"{name}: not found")
        copy, calls = relocate_thumb(original, start, at(name), redirects[name])
        used = {target for _, _, target in calls}
        missing = [hex(t) for t in redirects[name].values() if t not in used]
        if missing:
            raise ValueError(f"{name}: expected calls not found ({', '.join(missing)})")
        offset = COPY_OFFSETS[name]
        payload[offset:offset + len(copy)] = copy
    for k in range(bits):
        mul, add = lcg_jump(1 << k)
        payload[TABLE_OFFSET + 8 * k:TABLE_OFFSET + 8 * k + 8] = mul.to_bytes(4, "little") + add.to_bytes(4, "little")
    for name, (start, end) in COPIED.items():
        later = [o for o in COPY_OFFSETS.values() if o > COPY_OFFSETS[name]] + [TABLE_OFFSET]
        if COPY_OFFSETS[name] + (end - start) > min(later):
            raise ValueError(f"{name}: copy overlaps what follows it")
    if TABLE_OFFSET + 8 * bits > VARS_OFFSET:
        raise ValueError("jump table too long")
    return WildHook(odds, attempts, window, stride, span, bytes(payload))


def patch_diamond_wild(clean: bytes, odds: int) -> tuple[bytes, WildHook]:
    """Pokemon - Diamond Version (Europe) (Rev 5) with the wild hook at the given odds."""
    if hashlib.sha1(clean).hexdigest() != DIAMOND_EU_REV5_SHA1:
        raise ValueError("this patch is only for Pokemon - Diamond Version (Europe) (Rev 5)")
    rom = RomImage(clean)
    overlay_file = rom.overlay_file_id(OVERLAY_6)
    overlay6 = bytearray(rom.file_data(overlay_file))
    entry = WILD_ENCOUNTER - OVERLAY_6_RAM
    if overlay6[entry:entry + len(ENTRY_BYTES)] != ENTRY_BYTES:
        raise ValueError("overlay 6 does not have the expected wild-encounter entry")
    hook = build_wild_hook(rom.arm9, bytes(overlay6), odds)
    rom.add_arm9_autoload(BLOCK_START, hook.payload)
    site = HOOK_SITE - OVERLAY_6_RAM
    overlay6[site:site + 4] = encode_thumb_bl(HOOK_SITE, BLOCK_START)
    rom.write_file(overlay_file, bytes(overlay6))
    return rom.finalize(), hook
