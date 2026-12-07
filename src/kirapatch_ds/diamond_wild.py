"""Shiny odds for Diamond's wild Pokemon, the KiraPatch way.

Every wild Pokemon is made by one creation step (overlay 6, `0x0223C968`),
reached through five entry points:

- `0x0223CA6C` grass, surfing and fishing (swarms only change its table)
- `0x0223CC24` the Poke Radar's shaking grass
- `0x0223CBD4` Poke Radar chains (a radar shiny patch uses the game's own
  guaranteed-shiny code instead and is left alone)
- `0x0223CCDC` honey trees
- `0x0223CD7C` scripted wild battles: legendaries, story Pokemon, the first battle

Gift Pokemon (the starters, Eevee, fossils) come from `GiveMon` (`0x0204A048`,
ARM9), and gift eggs (Riolu, Happiny) from `ov05_SetEggStats` (`0x021ECF14`);
both call `CreateMon` with a random personality and get the same hook. The
Manaphy egg (species 490, from Pokemon Ranger) is left alone.

Daycare eggs take their personality from the Mersenne Twister instead, when
`ov05_021EC944` stores it in the daycare. That entry gets its own search over
the Mersenne Twister (see `_emit_daycare_search`).

At the start of each entry the hook:

1. reads the RNG state `s0`; attempt 0 is the game's own attempt from `s0`
2. dry-runs further candidate states. Each dry run is the game's own code:
   copies of the entry, the creation step and the personality helpers, run
   from the candidate state. Only the calls that would build the Pokemon, hand
   it to the battle, or update the radar chain or the honey tree are replaced,
   by stand-ins; one of them records the personality value the game chose and
   the OT ID it gives the Pokemon. Slot, level, lead abilities, Synchronize,
   Cute Charm, repel and the PID loop all run as the game runs them.
3. commits the first candidate whose Pokemon is shiny (or `s0` if none is
   found, if the game's own attempt is already shiny, or if the game's own
   attempt would be cancelled by a repel, Intimidate or Keen Eye)
4. hands over to the game's untouched entry, from the committed state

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
from dataclasses import dataclass, field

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
OVERLAY_5 = 5
OVERLAY_5_RAM = 0x021D74E0
OVERLAYS = {OVERLAY_5: OVERLAY_5_RAM, OVERLAY_6: OVERLAY_6_RAM}

WILD_ENCOUNTER = 0x0223CA6C
RADAR_CHAIN = 0x0223CBD4
RADAR_PATCH = 0x0223CC24
HONEY_TREE = 0x0223CCDC
SCRIPTED = 0x0223CD7C
WILD_CREATE = 0x0223C968
RADAR_SHINY = 0x0223C854
ADD_WILD_TO_BATTLE = 0x0223D1BC
SLOT_ABILITY_CHECK = 0x0223CED4   # Magnet Pull / Static
SLOT_TYPE_PICK = 0x0223CE44
CREATE_WITH_NATURE = 0x02066D90
CREATE_WITH_GENDER_NATURE_LETTER = 0x02066DD4
GEN_PERSONALITY_BY_GENDER_NATURE = 0x02066E74
CREATE_MON = 0x02066ACC
ALLOC_MON_ZEROED = 0x020669C0
ZERO_MON_DATA = 0x02066978
SET_MON_DATA = 0x02067830
HEAP_FREE = 0x02016A18
GET_MON_BASE_STAT = 0x02068678    # loads the species' base data from the cartridge on every call
RADAR_CHAIN_SET = 0x0205E080      # Poke Radar chain bookkeeping
RADAR_CHAIN_STEP = 0x0205E480
RADAR_CHAIN_RESET = 0x0205DD40
HONEY_TREE_CLEAR = 0x021F522C     # overlay 5: the tree is used up
MON_DATA_OT_ID = 7
GIVE_MON = 0x0204A048             # every gift Pokemon, starters included (script command 0x96)
STAMP_TRAINER = 0x0206A014        # ball, met data and the player as original trainer
PARTY_ADD_MON = 0x0206B900
PROFILE_TRAINER_ID = 0x020239BC
LC_RANDOM = 0x0201B9EC
SET_EGG_STATS = 0x021ECF14        # overlay 5: gift eggs (and the Manaphy egg, left alone)
EGG_PID = 0x021EC944              # overlay 5: the daycare egg's personality, from the Mersenne Twister
SPECIES_NAME = 0x0200AA50         # allocates a string
STRING_DELETE = 0x02021A20
PLAYER_NAME_STRING = 0x020239A0   # allocates a string
STAMP_EGG_TRAINER = 0x0208089C
SAVE_GET = 0x020225F8             # the save data (sSaveDataPtr)
SAVE_PROFILE_GET = 0x020238F4
SET_EGG_PID = 0x02023CB8
MASUDA_CHECK = 0x02023CC8         # parents of different languages
CALC_SHINY = 0x02068AAC           # CalcShininessByOtIdAndPersonality(otid, pid)
P_RANDOM = 0x0201BA10             # pid * 1812433253 + 1: the Masuda re-derivation
MT_RANDOM = 0x0201BA60
MT_STATE = 0x021C4D4C             # 624 words
MT_INDEX = 0x02105BA8
MT_WORDS = 624
MANAPHY = 490
GET_NATURE = 0x02068884           # GetNatureFromPersonality: pid % 25 through the slow software division
EGG_PARENT = 0x021EC8A8           # overlay 5: which parent passes its nature (Everstone, a 50% LCRNG roll)
GET_BOX_MON_DATA = 0x020672BC     # decrypts the Pokemon's data on every call
GET_BOX_MON_GENDER = 0x020689E8
BOX_CACHE_ENTRIES = 16            # the parents' data a daycare search reads, per search


@dataclass(frozen=True)
class Entry:
    """One entry point into wild creation, hooked right after its push."""
    name: str
    start: int
    end: int
    prologue: bytes           # the push(es), then the two instructions the hook replaces
    push_size: int            # bytes the entry's pushes put on the stack
    stack_args: int           # stack arguments the entry reads (passed on to the dry runs)
    ret_reg: int              # a pushed register the replaced instructions leave alone
    skip: str | None = None   # "battler3": 2nd Pokemon of a double; "r3": radar shiny patch; "manaphy"
    redirects: dict[int, str] = field(default_factory=dict)
    search: str = "search"    # "search" (LCRNG) or "search_mt" (Mersenne Twister)

    @property
    def hook_offset(self) -> int:
        """Where the `bl` goes: right after the push that saves lr."""
        return len(self.prologue) - 4


ENTRIES = (
    Entry("wild", WILD_ENCOUNTER, RADAR_CHAIN, bytes.fromhex("f0b585b00391"), 0x14, 3, 4, "battler3",
          {WILD_CREATE: "create", SLOT_ABILITY_CHECK: "slot_ability_check"}),
    Entry("radar_chain", RADAR_CHAIN, RADAR_PATCH, bytes.fromhex("f0b583b0051c"), 0x14, 4, 4, "r3",
          {WILD_CREATE: "create", RADAR_SHINY: "stub_nothing"}),
    Entry("radar_patch", RADAR_PATCH, HONEY_TREE, bytes.fromhex("f0b585b0041c"), 0x14, 4, 5, None,
          {WILD_CREATE: "create", SLOT_ABILITY_CHECK: "slot_ability_check", RADAR_CHAIN_SET: "stub_nothing",
           RADAR_CHAIN_STEP: "stub_nothing", RADAR_CHAIN_RESET: "stub_nothing"}),
    Entry("honey", HONEY_TREE, SCRIPTED, bytes.fromhex("f0b589b0051c"), 0x14, 0, 4, None,
          {WILD_CREATE: "create", HONEY_TREE_CLEAR: "stub_nothing"}),
    Entry("scripted", SCRIPTED, 0x0223CDB8, bytes.fromhex("f8b588b0051c"), 0x18, 0, 4, None,
          {WILD_CREATE: "create"}),
    Entry("gift", GIVE_MON, 0x0204A0C8, bytes.fromhex("f8b588b00e1c"), 0x18, 3, 4, None,
          {ALLOC_MON_ZEROED: "stub_alloc_mon", ZERO_MON_DATA: "stub_nothing", CREATE_MON: "stub_create_mon_rolled",
           STAMP_TRAINER: "stub_stamp_trainer", SET_MON_DATA: "stub_set_mon_data", PARTY_ADD_MON: "stub_return_zero",
           HEAP_FREE: "stub_nothing"}),
    Entry("gift_egg", SET_EGG_STATS, 0x021ED00C, bytes.fromhex("0fb470b588b00e1c"), 0x20, 2, 4, "manaphy",
          {GET_MON_BASE_STAT: "stub_base_stat", CREATE_MON: "stub_create_mon_rolled",
           SET_MON_DATA: "stub_set_mon_data", SPECIES_NAME: "stub_alloc_mon", STRING_DELETE: "stub_nothing",
           PLAYER_NAME_STRING: "stub_alloc_mon", STAMP_EGG_TRAINER: "stub_stamp_trainer"}),
    Entry("daycare", EGG_PID, 0x021EC99C, bytes.fromhex("f8b500900025"), 0x18, 0, 4, None,
          {MT_RANDOM: "stub_mt_counted", SET_EGG_PID: "stub_record_egg_pid", EGG_PARENT: "egg_parent",
           GET_BOX_MON_DATA: "stub_box_data", GET_NATURE: "fast_nature"}, search="search_mt"),
)

# Helper functions copied for the dry runs: name -> (start, end, redirects).
HELPERS = {
    "create": (WILD_CREATE, WILD_ENCOUNTER, {
        ALLOC_MON_ZEROED: "stub_alloc_mon", ZERO_MON_DATA: "stub_nothing", SET_MON_DATA: "stub_set_mon_data",
        HEAP_FREE: "stub_nothing", ADD_WILD_TO_BATTLE: "stub_add_to_battle", GET_MON_BASE_STAT: "stub_base_stat",
        CREATE_WITH_NATURE: "fast_create_with_nature",
        CREATE_WITH_GENDER_NATURE_LETTER: "create_with_gender_nature_letter"}),
    "create_with_gender_nature_letter": (CREATE_WITH_GENDER_NATURE_LETTER, GEN_PERSONALITY_BY_GENDER_NATURE, {
        CREATE_MON: "stub_create_mon", GEN_PERSONALITY_BY_GENDER_NATURE: "gen_personality"}),
    "gen_personality": (GEN_PERSONALITY_BY_GENDER_NATURE, 0x02066EA4, {GET_MON_BASE_STAT: "stub_base_stat"}),
    "slot_ability_check": (SLOT_ABILITY_CHECK, 0x0223CF14, {SLOT_TYPE_PICK: "slot_type_pick"}),
    "slot_type_pick": (SLOT_TYPE_PICK, SLOT_ABILITY_CHECK, {GET_MON_BASE_STAT: "stub_base_stat"}),
    "egg_parent": (EGG_PARENT, EGG_PID, {GET_BOX_MON_DATA: "stub_box_data", GET_BOX_MON_GENDER: "stub_box_gender"}),
}

CODE_SIZE = 0x600                 # hook code and literals; the copies follow
VARS_SIZE = 0x20                  # +0 reached, +4 personality, +8 OT ID, +0xC next cache slot, +0x10 MT draws,
                                  # +0x14 parent-data entries
DUMMY_MON_SIZE = 0x10             # what the copied AllocMonZeroed returns; never written
# Base data the dry runs need (gender ratio, types), cached: the game reads it
# from the cartridge on every GetMonBaseStat call, which made a search take
# seconds on a real DS. Entries: (0x80000000 | species << 8 | field, value).
CACHE_ENTRIES = 64
MT_SNAPSHOT_SIZE = 4 * (MT_WORDS + 1)   # the Mersenne Twister's state and index, saved during a daycare search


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
class Layout:
    copies: dict[str, int]    # name -> address of the copied function
    table: int
    vars: int
    dummy: int
    cache: int
    mt_snapshot: int
    box_cache: int
    end: int


def _layout(table_bytes: int) -> Layout:
    address = BLOCK_START + CODE_SIZE
    copies = {}
    for name, start, end in [(e.name, e.start, e.end) for e in ENTRIES] + [(n, s, e) for n, (s, e, _) in HELPERS.items()]:
        address += (start - address) % 4                  # same position modulo 4 as the original
        copies[name] = address
        address += end - start
    address = (address + 3) & ~3
    table = address
    vars_ = table + table_bytes
    dummy = vars_ + VARS_SIZE
    cache = dummy + DUMMY_MON_SIZE
    mt_snapshot = cache + 8 * CACHE_ENTRIES
    box_cache = mt_snapshot + MT_SNAPSHOT_SIZE
    return Layout(copies, table, vars_, dummy, cache, mt_snapshot, box_cache, box_cache + 12 * BOX_CACHE_ENTRIES)


@dataclass(frozen=True)
class WildHook:
    odds: int
    attempts: int
    window: int
    stride: int
    span: int
    layout: Layout
    entry_offsets: dict[str, int]   # where each entry's stub starts in the block
    payload: bytes            # the autoload block for BLOCK_START


def _module(overlays: dict[int, bytes], address: int) -> int | None:
    """The overlay that holds `address`, or None for ARM9."""
    for overlay, ram in OVERLAYS.items():
        if ram <= address < ram + len(overlays[overlay]):
            return overlay
    return None


def _function(arm9: bytes, overlays: dict[int, bytes], start: int, end: int) -> bytes:
    overlay = _module(overlays, start)
    if overlay is not None:
        ram = OVERLAYS[overlay]
        return overlays[overlay][start - ram:end - ram]
    return arm9[start - 0x02000000:end - 0x02000000]


def _emit_entry(t: ThumbPatchBuilder, e: Entry) -> None:
    """Per-entry stub: frame, stack arguments, skip check, then the shared search.

    Frame (sp after `sub sp,#0x20`): [0..0xc] stack arguments for the dry runs,
    [0x10] s0, [0x14] budget, [0x18] dry-run copy, [0x1c] this entry's tail,
    [0x20..0x2c] r0-r3, [0x30] lr, [0x34 + push_size ...] the caller's stack arguments.
    """
    t.label(f"entry_{e.name}")
    t.emit_halfword(0xB50F)                         # push {r0-r3,lr}
    t.emit_halfword(0xB088)                         # sub sp,#0x20
    for i in range(e.stack_args):
        t.emit_halfword(0x9800 | ((0x34 + e.push_size) // 4 + i))   # ldr r0,[sp,#caller arg i]
        t.emit_halfword(0x9000 | i)                 # str r0,[sp,#4i]
    if e.skip == "battler3":
        t.emit_halfword(0x9801)                     # ldr r0,[sp,#4]: battler
        t.emit_halfword(0x2803)                     # cmp r0,#3
        t.emit_b_cond("eq", f"tail_{e.name}")
    elif e.skip == "r3":
        t.emit_halfword(0x980B)                     # ldr r0,[sp,#0x2c]: r3
        t.emit_halfword(0x2800)                     # cmp r0,#0
        t.emit_b_cond("ne", f"tail_{e.name}")
    elif e.skip == "manaphy":
        t.emit_halfword(0x9809)                     # ldr r0,[sp,#0x24]: r1, the species
        t.emit_ldr_literal(1, "lit_manaphy")
        t.emit_halfword(0x4288)                     # cmp r0,r1
        t.emit_b_cond("eq", f"tail_{e.name}")
    t.emit_ldr_literal(0, f"lit_copy_{e.name}")
    t.emit_halfword(0x9006)                         # str r0,[sp,#0x18]
    t.emit_ldr_literal(0, f"lit_tail_{e.name}")
    t.emit_halfword(0x9007)                         # str r0,[sp,#0x1c]
    t.emit_b(e.search)
    t.label(f"tail_{e.name}")                       # the game's own entry, from here on untouched
    t.emit_halfword(0xB008)                         # add sp,#0x20
    t.emit_halfword(0xBC0F | (1 << e.ret_reg))      # pop {r0-r3, ret_reg}: ret_reg = return into the entry
    t.data += e.prologue[e.hook_offset:]            # the two replaced instructions
    t.emit_halfword(0x4700 | (e.ret_reg << 3))      # bx ret_reg


# ---- A few ARM-mode instructions, for the two hot loops (Thumb on the ARM9 has no
# multiply-high, so `x % 25` there needs the game's slow software division).
NATURE_MAGIC, NATURE_SHIFT = 0x51EB851F, 3   # floor(x / 25) == (x * MAGIC) >> 35 for every 32-bit x
LSL, LSR = 0, 1


def _arm_dp(opcode: int, rd: int, rn: int, rm: int, shift: int = LSL, amount: int = 0, s: int = 0) -> int:
    return 0xE0000000 | (opcode << 21) | (s << 20) | (rn << 16) | (rd << 12) | (amount << 7) | (shift << 5) | rm


def arm_mov(rd, rm, shift=LSL, amount=0): return _arm_dp(0b1101, rd, 0, rm, shift, amount)
def arm_orr(rd, rn, rm, shift=LSL, amount=0): return _arm_dp(0b1100, rd, rn, rm, shift, amount)
def arm_add(rd, rn, rm, shift=LSL, amount=0): return _arm_dp(0b0100, rd, rn, rm, shift, amount)
def arm_sub(rd, rn, rm): return _arm_dp(0b0010, rd, rn, rm)
def arm_cmp(rn, rm): return _arm_dp(0b1010, 0, rn, rm, s=1)
def arm_mov_imm(rd, imm8): return 0xE3A00000 | (rd << 12) | imm8
def arm_mla(rd, rm, rs, rn): return 0xE0200090 | (rd << 16) | (rn << 12) | (rs << 8) | rm      # rd = rm * rs + rn
def arm_umull(lo, hi, rm, rs): return 0xE0800090 | (hi << 16) | (lo << 12) | (rs << 8) | rm
def arm_ldr(rd, rn, imm=0): return 0xE5900000 | (rn << 16) | (rd << 12) | imm
def arm_str(rd, rn, imm=0): return 0xE5800000 | (rn << 16) | (rd << 12) | imm
def arm_push(mask): return 0xE92D0000 | mask
def arm_pop(mask): return 0xE8BD0000 | mask
ARM_BX_LR = 0xE12FFF1E


class _ArmBlock:
    """ARM code entered from Thumb through a `bx pc` veneer; literals follow the code."""

    def __init__(self, t: ThumbPatchBuilder, label: str) -> None:
        t.align(4)
        t.label(label)                        # Thumb callers land here
        t.emit_halfword(0x4778)               # bx pc: on to the ARM code below, in ARM state
        t.emit_halfword(0x46C0)               # nop
        self.t, self.code, self.labels, self.fixups, self.literals = t, [], {}, [], {}

    def here(self, name: str) -> None:
        self.labels[name] = len(self.code)

    def op(self, word: int) -> None:
        self.code.append(word)

    def ldr_literal(self, rd: int, value: int) -> None:
        self.fixups.append(("lit", len(self.code), rd, value))
        self.code.append(0)

    def b(self, cond: int, name: str) -> None:
        self.fixups.append(("b", len(self.code), cond, name))
        self.code.append(0)

    def finish(self) -> None:
        values = list(dict.fromkeys(v for kind, _, _, v in self.fixups if kind == "lit"))
        lit_at = {v: len(self.code) + i for i, v in enumerate(values)}
        words = self.code + values
        for kind, at, a, v in self.fixups:
            if kind == "lit":
                words[at] = 0xE59F0000 | (a << 12) | ((lit_at[v] - at - 2) * 4)
            else:
                words[at] = (a << 28) | 0x0A000000 | ((self.labels[v] - at - 2) & 0xFFFFFF)
        for word in words:
            self.t.emit_word(word)


def _emit_fast_math(t: ThumbPatchBuilder, vars_address: int) -> None:
    """Stand-ins for the dry runs' two hot spots; same results, verified on the harness.

    fast_nature: GetNatureFromPersonality(pid) = pid % 25.
    fast_create_with_nature: CreateMonWithNature's personality loop (two LCRandom
    rolls, low half first, until pid % 25 is the nature; RNG left after the last
    roll), then the CreateMon stand-in's record. Arguments as CreateMonWithNature:
    r0 mon, r1 species, r2 level, r3 IVs, [sp] nature.
    """
    a = _ArmBlock(t, "fast_nature")
    a.ldr_literal(12, NATURE_MAGIC)
    a.op(arm_umull(1, 2, 0, 12))             # r2 = (pid * magic) >> 32
    a.op(arm_mov(2, 2, LSR, NATURE_SHIFT))   # q = pid / 25
    a.op(arm_add(1, 2, 2, LSL, 1))           # 3q
    a.op(arm_add(1, 2, 1, LSL, 3))           # 25q
    a.op(arm_sub(0, 0, 1))                   # pid - 25q
    a.op(ARM_BX_LR)
    a.finish()

    a = _ArmBlock(t, "fast_create_with_nature")
    a.op(arm_push(0x41F0))                   # push {r4-r8,lr}
    a.op(arm_ldr(4, 13, 24))                 # r4 = nature (stack argument)
    a.ldr_literal(5, RNG_STATE)
    a.op(arm_ldr(6, 5))                      # r6 = RNG state
    a.ldr_literal(7, LCG_MUL)
    a.ldr_literal(8, LCG_ADD)
    a.ldr_literal(12, NATURE_MAGIC)
    a.here("loop")
    a.op(arm_mla(6, 6, 7, 8))                # state = state * mul + add
    a.op(arm_mov(0, 6, LSR, 16))             # low half
    a.op(arm_mla(6, 6, 7, 8))
    a.op(arm_mov(1, 6, LSR, 16))             # high half
    a.op(arm_orr(0, 0, 1, LSL, 16))          # pid
    a.op(arm_umull(1, 2, 0, 12))
    a.op(arm_mov(2, 2, LSR, NATURE_SHIFT))
    a.op(arm_add(1, 2, 2, LSL, 1))
    a.op(arm_add(1, 2, 1, LSL, 3))
    a.op(arm_sub(1, 0, 1))                   # pid % 25
    a.op(arm_cmp(1, 4))
    a.b(0x1, "loop")                         # bne loop
    a.op(arm_str(6, 5))                      # the RNG where the loop left it
    a.ldr_literal(1, vars_address)
    a.op(arm_str(0, 1, 4))                   # record the personality
    a.op(arm_mov_imm(2, 1))
    a.op(arm_str(2, 1))                      # reached
    a.op(arm_pop(0x41F0))                    # pop {r4-r8,lr}
    a.op(ARM_BX_LR)
    a.finish()


def _emit_daycare_search(t: ThumbPatchBuilder) -> None:
    """The daycare egg's search, over the Mersenne Twister (MT).

    The egg's personality is one MT draw (or, with an Everstone, draws until the
    nature matches). Candidates are taken back to back: each dry run of the
    copied `ov05_021EC944` starts where the previous one stopped, so every
    candidate is a different personality, and a counting stand-in for MTRandom
    tracks the draws. Each result goes through the game's own Masuda step and
    shiny check against the player's trainer ID. On a shiny, the MT is restored
    from its snapshot and drawn up to that candidate; otherwise it stays where
    the search ended, a later state the game reaches anyway, so the next egg
    never searches the same draws again.

    With an Everstone the game also makes one LCRNG roll inside the dry run
    (`ov05_021EC8A8`: the Everstone passes the nature half the time). The LCRNG
    is saved first and put back before every dry run and before handing over,
    so each candidate sees the roll the real run will make and the LCRNG ends
    untouched.

    Frame as in `_emit_entry`; [0x0] Masuda countdown, [0x4] LCRNG, [0x10] trainer ID, [0x14] Masuda flag.
    """
    t.label("search_mt")
    t.emit_ldr_literal(1, "mtlit_rng")
    t.emit_halfword(0x6808)                 # ldr r0,[r1]
    t.emit_halfword(0x9001)                 # str r0,[sp,#4]: the LCRNG, kept
    t.emit_bl(SAVE_GET)
    t.emit_bl(SAVE_PROFILE_GET)
    t.emit_bl(PROFILE_TRAINER_ID)
    t.emit_halfword(0x9004)                 # str r0,[sp,#0x10]: the player's trainer ID
    t.emit_halfword(0x9808)                 # ldr r0,[sp,#0x20]: the daycare
    t.emit_bl(MASUDA_CHECK)
    t.emit_halfword(0x9005)                 # str r0,[sp,#0x14]
    t.emit_ldr_literal(0, "mtlit_mt_state")
    t.emit_ldr_literal(1, "mtlit_mt_snapshot")
    t.emit_bl("mt_copy")                    # snapshot the MT
    t.emit_ldr_literal(0, "mtlit_mt_index")
    t.emit_halfword(0x6800)                 # ldr r0,[r0]
    t.emit_ldr_literal(1, "mtlit_mt_snapshot_index")
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6108)                 # str r0,[r1,#0x10]: draws so far
    t.emit_halfword(0x6148)                 # str r0,[r1,#0x14]: no parent data read yet
    t.emit_ldr_literal(6, "mtlit_mt_attempts")
    t.label("mt_loop")
    t.emit_halfword(0x9801)                 # ldr r0,[sp,#4]
    t.emit_ldr_literal(1, "mtlit_rng")
    t.emit_halfword(0x6008)                 # str r0,[r1]: every dry run sees the real run's LCRNG
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x690D)                 # ldr r5,[r1,#0x10]: where this candidate starts
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6008)                 # str r0,[r1]: not recorded yet
    t.emit_halfword(0x9808)                 # ldr r0,[sp,#0x20]: the daycare
    t.emit_halfword(0x9C06)                 # ldr r4,[sp,#0x18]: the dry-run copy
    t.emit_halfword(0x47A0)                 # blx r4
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x6808)                 # ldr r0,[r1]
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("eq", "mt_run")           # nothing recorded: hand over as is
    t.emit_halfword(0x684F)                 # ldr r7,[r1,#4]: the personality
    t.emit_halfword(0x9804)                 # ldr r0,[sp,#0x10]
    t.emit_halfword(0x1C39)                 # adds r1,r7,#0
    t.emit_bl(CALC_SHINY)
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("ne", "mt_found")
    t.emit_halfword(0x9805)                 # ldr r0,[sp,#0x14]: Masuda?
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("eq", "mt_next")
    t.emit_halfword(0x2004)                 # movs r0,#4: the game re-derives up to 4 times
    t.emit_halfword(0x9000)                 # str r0,[sp]
    t.label("mt_masuda")
    t.emit_halfword(0x1C38)                 # adds r0,r7,#0
    t.emit_bl(P_RANDOM)
    t.emit_halfword(0x1C07)                 # adds r7,r0,#0
    t.emit_halfword(0x9804)                 # ldr r0,[sp,#0x10]
    t.emit_halfword(0x1C39)                 # adds r1,r7,#0
    t.emit_bl(CALC_SHINY)
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("ne", "mt_found")
    t.emit_halfword(0x9800)                 # ldr r0,[sp]
    t.emit_halfword(0x3801)                 # subs r0,#1
    t.emit_halfword(0x9000)                 # str r0,[sp]
    t.emit_b_cond("ne", "mt_masuda")
    t.label("mt_next")
    t.emit_halfword(0x3E01)                 # subs r6,#1
    t.emit_b_cond("ne", "mt_loop")
    t.emit_b("mt_run")                      # none shiny: the MT stays where the search ended
    t.label("mt_found")
    t.emit_ldr_literal(0, "mtlit_mt_snapshot")
    t.emit_ldr_literal(1, "mtlit_mt_state")
    t.emit_bl("mt_copy")                    # restore the MT
    t.emit_ldr_literal(0, "mtlit_mt_snapshot_index")
    t.emit_halfword(0x6800)                 # ldr r0,[r0]
    t.emit_ldr_literal(1, "mtlit_mt_index")
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.label("mt_burn")                      # draw up to the shiny candidate
    t.emit_halfword(0x2D00)                 # cmp r5,#0
    t.emit_b_cond("eq", "mt_run")
    t.emit_bl(MT_RANDOM)
    t.emit_halfword(0x3D01)                 # subs r5,#1
    t.emit_b("mt_burn")
    t.label("mt_run")
    t.emit_halfword(0x9801)                 # ldr r0,[sp,#4]
    t.emit_ldr_literal(1, "mtlit_rng")
    t.emit_halfword(0x6008)                 # str r0,[r1]: the LCRNG as it was
    t.emit_halfword(0x9807)                 # ldr r0,[sp,#0x1c]: this entry's tail
    t.emit_halfword(0x4700)                 # bx r0
    t.label("mt_copy")                      # copy 624 words from r0 to r1
    t.emit_halfword(0xB570)                 # push {r4-r6,lr}
    t.emit_halfword(0x2200 | (MT_WORDS // 4))   # movs r2,#156
    t.label("mt_copy_loop")
    t.emit_halfword(0xC878)                 # ldmia r0!,{r3-r6}
    t.emit_halfword(0xC178)                 # stmia r1!,{r3-r6}
    t.emit_halfword(0x3A01)                 # subs r2,#1
    t.emit_b_cond("ne", "mt_copy_loop")
    t.emit_halfword(0xBD70)                 # pop {r4-r6,pc}
    t.label("stub_mt_counted")              # MTRandom in the dry run: the real draw, counted
    t.emit_halfword(0xB500)                 # push {lr}
    t.emit_bl(MT_RANDOM)
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x690A)                 # ldr r2,[r1,#0x10]
    t.emit_halfword(0x3201)                 # adds r2,#1
    t.emit_halfword(0x610A)                 # str r2,[r1,#0x10]
    t.emit_halfword(0xBD00)                 # pop {pc}
    # The parents' data, read through the game's own functions once per search:
    # each read decrypts the Pokemon, and the parents don't change during a search.
    t.label("stub_box_gender")              # GetBoxMonGender(mon)
    t.emit_ldr_literal(3, "mtlit_get_box_gender")
    t.emit_ldr_literal(1, "mtlit_gender_key")
    t.emit_b("box_cached")
    t.label("stub_box_data")                # GetBoxMonData(mon, field, NULL): numeric fields only here
    t.emit_ldr_literal(3, "mtlit_get_box_data")
    t.label("box_cached")
    t.emit_halfword(0xB5F0)                 # push {r4-r7,lr}
    t.emit_halfword(0x1C06)                 # adds r6,r0,#0
    t.emit_halfword(0x1C0F)                 # adds r7,r1,#0
    t.emit_ldr_literal(4, "mtlit_box_cache")
    t.emit_ldr_literal(5, "mtlit_vars")
    t.emit_halfword(0x696D)                 # ldr r5,[r5,#0x14]: entries so far
    t.label("box_scan")
    t.emit_halfword(0x2D00)                 # cmp r5,#0
    t.emit_b_cond("eq", "box_miss")
    t.emit_halfword(0x6820)                 # ldr r0,[r4]
    t.emit_halfword(0x42B0)                 # cmp r0,r6
    t.emit_b_cond("ne", "box_next")
    t.emit_halfword(0x6860)                 # ldr r0,[r4,#4]
    t.emit_halfword(0x42B8)                 # cmp r0,r7
    t.emit_b_cond("ne", "box_next")
    t.emit_halfword(0x68A0)                 # ldr r0,[r4,#8]
    t.emit_halfword(0xBDF0)                 # pop {r4-r7,pc}
    t.label("box_next")
    t.emit_halfword(0x340C)                 # adds r4,#12
    t.emit_halfword(0x3D01)                 # subs r5,#1
    t.emit_b("box_scan")
    t.label("box_miss")
    t.emit_halfword(0x1C30)                 # adds r0,r6,#0
    t.emit_halfword(0x1C39)                 # adds r1,r7,#0 (r2 untouched)
    t.emit_halfword(0x4798)                 # blx r3: the game's own read
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x694A)                 # ldr r2,[r1,#0x14]
    t.emit_halfword(0x2A00 | BOX_CACHE_ENTRIES)   # cmp r2,#BOX_CACHE_ENTRIES
    t.emit_b_cond("hs", "box_done")
    t.emit_halfword(0x6026)                 # str r6,[r4]
    t.emit_halfword(0x6067)                 # str r7,[r4,#4]
    t.emit_halfword(0x60A0)                 # str r0,[r4,#8]
    t.emit_halfword(0x3201)                 # adds r2,#1
    t.emit_halfword(0x614A)                 # str r2,[r1,#0x14]
    t.label("box_done")
    t.emit_halfword(0xBDF0)                 # pop {r4-r7,pc}
    t.label("stub_record_egg_pid")          # Save_Daycare_SetEggPID(daycare, pid): record, store nothing
    t.emit_ldr_literal(2, "mtlit_vars")
    t.emit_halfword(0x6051)                 # str r1,[r2,#4]
    t.emit_halfword(0x2001)                 # movs r0,#1
    t.emit_halfword(0x6010)                 # str r0,[r2]
    t.emit_halfword(0x4770)                 # bx lr


def build_wild_hook(arm9: bytes, overlays: dict[int, bytes], odds: int) -> WildHook:
    attempts = attempts_for_odds(odds)
    if attempts < 2:
        raise ValueError("these odds need no search; leave the game unpatched")
    window, stride = search_window(attempts)
    span = search_span(window)
    bits = span.bit_length() - 1
    if (1 << bits) != span or bits > 32:
        raise ValueError("span must be a power of two")
    layout = _layout(8 * bits)

    t = ThumbPatchBuilder()
    rng = "lit_rng"
    for e in ENTRIES:
        _emit_entry(t, e)

    # ---- the shared search.
    t.label("search")
    t.emit_ldr_literal(1, rng)
    t.emit_halfword(0x680F)                 # ldr r7,[r1]: s0
    t.emit_halfword(0x9704)                 # str r7,[sp,#0x10]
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
    t.emit_halfword(0x9005)                 # str r0,[sp,#0x14]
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
    t.emit_halfword(0x9905)                 # ldr r1,[sp,#0x14]
    t.emit_halfword(0x3901)                 # subs r1,#1
    t.emit_halfword(0x9105)                 # str r1,[sp,#0x14]
    t.emit_b_cond("eq", "commit_s0")        # budget spent
    t.emit_halfword(0x2800)                 # cmp r0,#0: cancelled, doesn't count
    t.emit_b_cond("eq", "next_candidate")
    t.emit_halfword(0x3F01)                 # subs r7,#1
    t.emit_b_cond("ne", "next_candidate")
    t.label("commit_s0")
    t.emit_halfword(0x9804)                 # ldr r0,[sp,#0x10]
    t.emit_b("commit")
    t.label("commit_r6")
    t.emit_halfword(0x1C30)                 # adds r0,r6,#0
    t.label("commit")
    t.emit_ldr_literal(1, rng)
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_halfword(0x9807)                 # ldr r0,[sp,#0x1c]: this entry's tail
    t.emit_halfword(0x4700)                 # bx r0

    # ---- eval(state): one dry run. Returns 0 cancelled, 1 made but not shiny, 2 shiny.
    # The hook's frame starts at sp+0x18.
    t.label("eval")
    t.emit_halfword(0xB510)                 # push {r4,lr}
    t.emit_halfword(0xB084)                 # sub sp,#0x10
    t.emit_ldr_literal(1, rng)
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_ldr_literal(1, "lit_vars")
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6008)                 # str r0,[r1]: not reached yet
    for i in range(4):
        t.emit_halfword(0x9806 + i)         # ldr r0,[sp,#0x18+4i]
        t.emit_halfword(0x9000 + i)         # str r0,[sp,#4i]
    t.emit_halfword(0x9C0C)                 # ldr r4,[sp,#0x30]: the dry-run copy
    for reg in range(4):
        t.emit_halfword(0x9800 | (reg << 8) | (0x0E + reg))   # ldr rN,[sp,#0x38+4N]
    t.emit_halfword(0x47A0)                 # blx r4
    t.emit_ldr_literal(4, "lit_vars")
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6821)                 # ldr r1,[r4]
    t.emit_halfword(0x2900)                 # cmp r1,#0
    t.emit_b_cond("eq", "eval_done")        # cancelled before creation
    t.emit_halfword(0x6860)                 # ldr r0,[r4,#4]: personality
    t.emit_halfword(0x68A1)                 # ldr r1,[r4,#8]: the OT ID the game gives the Pokemon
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
    t.label("stub_create_mon_rolled")       # CreateMon in GiveMon: CreateBoxMon's personality rolls, recorded
    t.emit_halfword(0xB510)                 # push {r4,lr}
    t.emit_halfword(0x9802)                 # ldr r0,[sp,#8]: has a fixed personality?
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("ne", "rolled_fixed")
    t.emit_bl(LC_RANDOM)                    # personality = LCRandom() | LCRandom() << 16 (low half first)
    t.emit_halfword(0x1C04)                 # adds r4,r0,#0
    t.emit_bl(LC_RANDOM)
    t.emit_halfword(0x0400)                 # lsls r0,r0,#16
    t.emit_halfword(0x4320)                 # orrs r0,r4
    t.emit_b("rolled_record")
    t.label("rolled_fixed")
    t.emit_halfword(0x9803)                 # ldr r0,[sp,#0xc]: the fixed personality
    t.label("rolled_record")
    t.emit_ldr_literal(1, "lit_vars")
    t.emit_halfword(0x6048)                 # str r0,[r1,#4]
    t.emit_halfword(0x2001)                 # movs r0,#1
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_halfword(0xBD10)                 # pop {r4,pc}
    t.label("stub_stamp_trainer")           # sub_0206A014(mon, profile, ...): record the player's trainer ID
    t.emit_halfword(0xB500)                 # push {lr}
    t.emit_halfword(0x1C08)                 # adds r0,r1,#0
    t.emit_bl(PROFILE_TRAINER_ID)
    t.emit_ldr_literal(1, "lit_vars")
    t.emit_halfword(0x6088)                 # str r0,[r1,#8]
    t.emit_halfword(0xBD00)                 # pop {pc}
    t.label("stub_return_zero")             # Party_AddMon: report "not added", add nothing
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x4770)                 # bx lr
    t.label("stub_set_mon_data")            # SetMonData: record the OT ID, set nothing
    t.emit_halfword(0x2907)                 # cmp r1,#MON_DATA_OT_ID
    t.emit_b_cond("ne", "set_done")
    t.emit_halfword(0x6810)                 # ldr r0,[r2]
    t.emit_ldr_literal(1, "lit_vars")
    t.emit_halfword(0x6088)                 # str r0,[r1,#8]
    t.label("set_done")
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
    t.emit_ldr_literal(5, "lit_vars")
    t.emit_halfword(0x68EE)                 # ldr r6,[r5,#0xc]: offset of the slot to fill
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
    t.emit_halfword(0x60EE)                 # str r6,[r5,#0xc]
    t.emit_halfword(0xBD70)                 # pop {r4-r6,pc}
    t.label("cache_hit")
    t.emit_halfword(0x6868)                 # ldr r0,[r5,#4]
    t.emit_halfword(0xBD70)                 # pop {r4-r6,pc}
    t.label("stub_add_to_battle")           # ov06_0223D1BC: report success, add nothing
    t.emit_halfword(0x2001)
    t.label("stub_nothing")                 # ZeroMonData, Heap_Free, radar and honey-tree updates
    t.emit_halfword(0x4770)

    t.align(4)
    literals = [
        ("lit_rng", RNG_STATE),
        ("lit_golden", 0x9E3779B1),
        ("lit_table", layout.table),
        ("lit_attempts", attempts - 1),
        ("lit_budget", (attempts - 1) * MAX_ITERATION_FACTOR),
        ("lit_stride", stride),
        ("lit_window", window),
        ("lit_wrap_mul", lcg_jump(stride - window)[0]),
        ("lit_wrap_add", lcg_jump(stride - window)[1]),
        ("lit_step_mul", lcg_jump(stride)[0]),
        ("lit_step_add", lcg_jump(stride)[1]),
        ("lit_vars", layout.vars),
        ("lit_dummy", layout.dummy),
        ("lit_cache", layout.cache),
        ("lit_cache_end", layout.cache + 8 * CACHE_ENTRIES),
        ("lit_cache_bytes", 8 * CACHE_ENTRIES),
        ("lit_manaphy", MANAPHY),
        ("lit_mt_attempts", attempts),
        ("lit_mt_state", MT_STATE),
        ("lit_mt_index", MT_INDEX),
        ("lit_mt_snapshot", layout.mt_snapshot),
        ("lit_mt_snapshot_index", layout.mt_snapshot + 4 * MT_WORDS),
        ("lit_box_cache", layout.box_cache),
        ("lit_get_box_data", GET_BOX_MON_DATA | 1),
        ("lit_get_box_gender", GET_BOX_MON_GENDER | 1),
        ("lit_gender_key", 0xFFFF),
    ]
    for e in ENTRIES:
        literals.append((f"lit_copy_{e.name}", layout.copies[e.name] | 1))
        literals.append((f"lit_tail_{e.name}", BLOCK_START + t.labels[f"tail_{e.name}"] | 1))
    for label, value in literals:
        t.label(label)
        t.emit_word(value)
    # The daycare search and the fast loops follow, with their own literals
    # (Thumb literal loads reach only about 1 KB forward).
    _emit_daycare_search(t)
    t.align(4)
    for label, value in literals:
        t.label("mt" + label)
        t.emit_word(value)
    _emit_fast_math(t, layout.vars)
    code = t.build(BLOCK_START)
    if len(code) > CODE_SIZE:
        raise ValueError("hook code overlaps the copied functions")

    def target(name: str) -> int:
        return layout.copies[name] if name in layout.copies else BLOCK_START + t.labels[name]

    payload = bytearray(layout.end - BLOCK_START)
    payload[:len(code)] = code
    copies = [(e.name, e.start, e.end, e.redirects) for e in ENTRIES]
    copies += [(name, start, end, redirects) for name, (start, end, redirects) in HELPERS.items()]
    for name, start, end, redirects in copies:
        original = _function(arm9, overlays, start, end)
        if len(original) != end - start:
            raise ValueError(f"{name}: not found")
        resolved = {old: target(new) for old, new in redirects.items()}
        copy, calls = relocate_thumb(original, start, layout.copies[name], resolved)
        used = {t_ for _, _, t_ in calls}
        missing = [hex(t_) for t_ in resolved.values() if t_ not in used]
        if missing:
            raise ValueError(f"{name}: expected calls not found ({', '.join(missing)})")
        offset = layout.copies[name] - BLOCK_START
        payload[offset:offset + len(copy)] = copy
    for k in range(bits):
        mul, add = lcg_jump(1 << k)
        offset = layout.table - BLOCK_START + 8 * k
        payload[offset:offset + 8] = mul.to_bytes(4, "little") + add.to_bytes(4, "little")
    if layout.end > BLOCK_END:
        raise ValueError("the hook does not fit in the free block")
    entry_offsets = {e.name: t.labels[f"entry_{e.name}"] for e in ENTRIES}
    return WildHook(odds, attempts, window, stride, span, layout, entry_offsets, bytes(payload))


def patch_diamond_wild(clean: bytes, odds: int) -> tuple[bytes, WildHook]:
    """Pokemon - Diamond Version (Europe) (Rev 5) with the wild hook at the given odds."""
    if hashlib.sha1(clean).hexdigest() != DIAMOND_EU_REV5_SHA1:
        raise ValueError("this patch is only for Pokemon - Diamond Version (Europe) (Rev 5)")
    rom = RomImage(clean)
    files = {overlay: rom.overlay_file_id(overlay) for overlay in OVERLAYS}
    for overlay, ram in OVERLAYS.items():
        if rom.u32(rom.u32(0x50) + 32 * overlay + 4) != ram:
            raise ValueError(f"overlay {overlay} does not load at {ram:#x}")
    overlays = {overlay: bytearray(rom.file_data(file_id)) for overlay, file_id in files.items()}
    arm9 = rom.arm9
    frozen = {overlay: bytes(data) for overlay, data in overlays.items()}
    for e in ENTRIES:
        if _function(arm9, frozen, e.start, e.start + len(e.prologue)) != e.prologue:
            raise ValueError(f"the game does not have the expected {e.name} entry")
    hook = build_wild_hook(arm9, frozen, odds)
    rom.add_arm9_autoload(BLOCK_START, hook.payload)   # code before the autoload data keeps its place
    arm9_offset = rom.u32(0x20)
    for e in ENTRIES:
        site = e.start + e.hook_offset
        bl = encode_thumb_bl(site, BLOCK_START + hook.entry_offsets[e.name])
        overlay = _module(frozen, e.start)
        if overlay is not None:
            at = site - OVERLAYS[overlay]
            overlays[overlay][at:at + 4] = bl
        else:
            at = arm9_offset + site - 0x02000000
            rom.data[at:at + 4] = bl
    for overlay, data in overlays.items():
        rom.write_file(files[overlay], bytes(data))
    return rom.finalize(), hook
