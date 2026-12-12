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
import struct
from dataclasses import dataclass, field, replace

from .patcher import ThumbPatchBuilder, encode_thumb_bl
from . import __version__
from .rom_layout import MAIN_RAM, RomImage, read_autoload_blocks, read_module_params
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
ENCOUNTER_PARAMS = 0x0223D2DC     # builds the encounter parameters from the lead (egg? ability?) and the save
GET_MON_DATA = 0x020671BC         # decrypts the Pokemon's data on every call
NATURE_ROLL = 0x0223C78C          # overlay 6: Synchronize reads the lead's personality
ABILITY_SUPPRESS = 0x0223CF78     # overlay 6: Intimidate / Keen Eye read the lead's level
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
    # Hooked at one call to `start` instead of at its opening (HeartGold/SoulSilver's starter
    # scene calls CreateMon itself): the call goes to the hook, which then calls `start`.
    call_site: int | None = None

    @property
    def hook_offset(self) -> int:
        """Where the `bl` goes: right after the push that saves lr."""
        return len(self.prologue) - 4


ENTRIES = (
    Entry("wild", WILD_ENCOUNTER, RADAR_CHAIN, bytes.fromhex("f0b585b00391"), 0x14, 3, 4, "battler3",
          {WILD_CREATE: "create", SLOT_ABILITY_CHECK: "slot_ability_check", ABILITY_SUPPRESS: "ability_suppress"}),
    Entry("radar_chain", RADAR_CHAIN, RADAR_PATCH, bytes.fromhex("f0b583b0051c"), 0x14, 4, 4, "r3",
          {WILD_CREATE: "create", RADAR_SHINY: "stub_nothing"}),
    Entry("radar_patch", RADAR_PATCH, HONEY_TREE, bytes.fromhex("f0b585b0041c"), 0x14, 4, 5, None,
          {WILD_CREATE: "create", SLOT_ABILITY_CHECK: "slot_ability_check", RADAR_CHAIN_SET: "stub_nothing",
           RADAR_CHAIN_STEP: "stub_nothing", RADAR_CHAIN_RESET: "stub_nothing"}),
    Entry("honey", HONEY_TREE, SCRIPTED, bytes.fromhex("f0b589b0051c"), 0x14, 0, 4, None,
          {WILD_CREATE: "create", HONEY_TREE_CLEAR: "stub_nothing", ENCOUNTER_PARAMS: "encounter_params"}),
    Entry("scripted", SCRIPTED, 0x0223CDB8, bytes.fromhex("f8b588b0051c"), 0x18, 0, 4, None,
          {WILD_CREATE: "create", ENCOUNTER_PARAMS: "encounter_params"}),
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
        CREATE_WITH_GENDER_NATURE_LETTER: "create_with_gender_nature_letter",
        # Cute Charm reads the lead's gender: once per search, not a decryption on every dry run.
        GET_MON_DATA: "stub_mon_data", NATURE_ROLL: "nature_roll"}),
    # Synchronize, Intimidate and Keen Eye read the lead the same way: once per search.
    "nature_roll": (NATURE_ROLL, 0x0223C7E8, {GET_MON_DATA: "stub_mon_data"}),
    "ability_suppress": (ABILITY_SUPPRESS, 0x0223CFD0, {GET_MON_DATA: "stub_mon_data"}),
    "create_with_gender_nature_letter": (CREATE_WITH_GENDER_NATURE_LETTER, GEN_PERSONALITY_BY_GENDER_NATURE, {
        CREATE_MON: "stub_create_mon", GEN_PERSONALITY_BY_GENDER_NATURE: "gen_personality"}),
    "gen_personality": (GEN_PERSONALITY_BY_GENDER_NATURE, 0x02066EA4, {GET_MON_BASE_STAT: "stub_base_stat"}),
    "slot_ability_check": (SLOT_ABILITY_CHECK, 0x0223CF14, {SLOT_TYPE_PICK: "slot_type_pick"}),
    "slot_type_pick": (SLOT_TYPE_PICK, SLOT_ABILITY_CHECK, {GET_MON_BASE_STAT: "stub_base_stat"}),
    "egg_parent": (EGG_PARENT, EGG_PID, {GET_BOX_MON_DATA: "stub_box_data", GET_BOX_MON_GENDER: "stub_box_gender"}),
    # The lead's egg flag and ability, read once per search instead of decrypting the lead on every dry run.
    "encounter_params": (ENCOUNTER_PARAMS, 0x0223D354, {GET_MON_DATA: "stub_mon_data"}),
}


@dataclass(frozen=True)
class Game:
    """One exact dump. Addresses above are Diamond's; another revision differs only
    where `moved` says, each range checked against its own bytes (symbol_map.py)."""
    key: str
    name: str
    sha1: str
    moved: tuple[tuple[int, int, int], ...] = ()   # (start, end, shift) of code that sits elsewhere
    mt_index: int = MT_INDEX
    addresses: dict = field(default_factory=dict)  # Diamond address -> this game's (tools/map_game.py)
    overlays: dict = field(default_factory=lambda: dict(OVERLAYS))   # overlay -> load address
    # A game whose encounter code was rewritten (HeartGold, SoulSilver) brings its own entries,
    # helpers and app categories, already at its own addresses.
    entries: tuple | None = None
    helpers: dict | None = None
    categories: dict | None = None
    base: str = ""                # a twin's: the key of the profile whose program it runs (its bench is that one's)

    def at(self, address: int) -> int:
        """Where Diamond's `address` is in this game."""
        if address in self.addresses:
            return self.addresses[address]
        if address == MT_INDEX:
            return self.mt_index
        for start, end, shift in self.moved:
            if start <= address < end:
                return address + shift
        return address


DIAMOND_EU_REV5 = Game("diamond", "Pokemon - Diamond Version (Europe) (Rev 5)", DIAMOND_EU_REV5_SHA1)
# Pearl's overlay 6 wild code sits 12 bytes later (from at least 0x0223C78C to
# 0x0223D354); the Mersenne Twister's index sits 8 bytes later. Everything else the
# hook uses (38 ARM9 functions, overlay 5, the RNG state, the MT state, the save) is
# at the same address, matched function by function.
PEARL_EU_REV5 = Game("pearl", "Pokemon - Pearl Version (Europe) (Rev 5)", "b5652db288c75417de159d93d297689c885dbbd1",
                     moved=((0x0223C78C, 0x0223D355, 0xC),), mt_index=0x02105BB0)   # end included: 0x0223D354 ends a copied function
# Platinum's code is rearranged: every address the hook uses comes from tools/map_game.py
# (same instructions as Diamond's, or the calls and pointers of such a match, or an anchor
# found by its call pattern and the decompilation). Regenerate with `python tools/map_game.py platinum`.
PLATINUM_EU_ADDRESSES = {
    0x0200aa50: 0x0200b32c,
    0x02016998: 0x02018144,
    0x020169d8: 0x02018184,
    0x02016a18: 0x020181c4,
    0x0201b9ec: 0x0201d2e8,
    0x0201ba10: 0x0201d30c,
    0x0201ba1c: 0x0201d318,
    0x0201ba60: 0x0201d35c,
    0x02020c2c: 0x02022974,
    0x02021a20: 0x020237bc,
    0x020225f8: 0x020245a4,
    0x020238f4: 0x02025e38,
    0x020239a0: 0x02025f04,
    0x020239bc: 0x02025f20,
    0x02023c48: 0x020261ec,
    0x02023cb8: 0x02026270,
    0x02023cc8: 0x02026280,
    0x0202c144: 0x0202f180,
    0x0204a048: 0x020548b0,
    0x0204a0c8: 0x02054930,
    0x0205dd40: 0x02069434,
    0x0205e080: 0x02069774,
    0x0205e480: 0x02069b74,
    0x02066978: 0x02073c2c,
    0x020669c0: 0x02073c74,
    0x02066acc: 0x02073d80,
    0x02066b64: 0x02073e18,
    0x02066d90: 0x02074044,
    0x02066dd4: 0x02074088,
    0x02066e74: 0x02074128,
    0x02066ea4: 0x02074158,
    0x020671bc: 0x02074470,
    0x020672bc: 0x02074570,
    0x02067830: 0x02074b30,
    0x02068678: 0x020759f0,
    0x02068884: 0x02075bfc,
    0x020689e8: 0x02075d74,
    0x02068aac: 0x02075e38,
    0x0206a014: 0x02077e64,
    0x0206b900: 0x0207a048,
    0x0206b9b0: 0x0207a0fc,
    0x0206bb1c: 0x0207a268,
    0x0208089c: 0x0209304c,
    0x020d17a0: 0x020c81e4,
    0x020d180c: 0x020c81d4,
    0x020d18fc: 0x020c80c8,
    0x020d1944: 0x020c8080,
    0x020d1c94: 0x020c7da0,
    0x02105ba8: 0x02100834,
    0x021c4d48: 0x021bfb14,
    0x021c4d4c: 0x021bfb18,
    0x021ec8a8: 0x021e6684,
    0x021ec944: 0x021e6720,
    0x021ec99c: 0x021e6778,
    0x021ecf14: 0x021e6cf0,
    0x021ed00c: 0x021e6de8,
    0x021f51d0: 0x021effe4,
    0x021f522c: 0x021f0040,
    0x0223c854: 0x02241bac,
    0x0223c968: 0x02241cc0,
    0x0223ca6c: 0x02241dc4,
    0x0223cbd4: 0x02241f2c,
    0x0223cc24: 0x02241f7c,
    0x0223ccdc: 0x02242034,
    0x0223cd7c: 0x022420d4,
    0x0223cdb8: 0x02242110,
    0x0223ce44: 0x0224219c,
    0x0223ced4: 0x0224222c,
    0x0223cf14: 0x0224226c,
    0x0223d1bc: 0x02242514,
    0x0223d2dc: 0x02242634,
    0x0223d354: 0x022426ac,
    0x0223c78c: 0x02241ae4,
    0x0223c7e8: 0x02241b40,
    0x0223cf78: 0x022422d0,
    0x0223cfd0: 0x02242328,
}
PLATINUM_EU = Game("platinum", "Pokemon - Platinum Version (Europe)", "8d15cd443d4e83e20493c79d3f9dc408c4f51ae0",
                   mt_index=PLATINUM_EU_ADDRESSES[MT_INDEX], addresses=PLATINUM_EU_ADDRESSES,
                   overlays={OVERLAY_5: 0x021D0D80, OVERLAY_6: 0x0223E140})

# ---- HeartGold / SoulSilver (EU, IPKE/IPGE revision 10). Their encounter code was rewritten
# (notes/heartgold_soulsilver.md), so they bring their own entries; the overlay functions are
# those of pret's pokeheartgold (src/field/encounter_check.c), whose rebuilt overlays are byte
# for byte these dumps' overlays. ARM9 addresses come from tools/map_game.py (same instructions
# as Diamond, or calls of such a match) and from the call order of the decompiled functions.
# SoulSilver's copied functions are byte for byte HeartGold's, at the same addresses.
HGSS_OVERLAY_2 = 2
HGSS_OVERLAY_2_RAM = 0x02245B80
HGSS_GENERATE_REGULAR = 0x02247B64     # FieldSystem_GenerateRegularEncounter: grass, surf, fishing, Rock Smash, Headbutt
HGSS_GENERATE_SAFARI = 0x02247DA0
HGSS_GENERATE_BUG_CONTEST = 0x02247ED8
HGSS_GENERATE_SINGLE = 0x02247F30      # FieldSystem_GenerateSingleWildPokemon: scripted battles
HGSS_CREATE = 0x02247A18               # generateWildNonShinyAndAddToParty: every wild Pokemon
HGSS_WILD_NATURE = 0x02247854          # getWildMonNature (Synchronize)
HGSS_DIV = 0x020F2998                  # the library's signed division: r0 / r1, quotient r0, remainder r1
HGSS_ADD_TO_BATTLE = 0x0224855C        # addGeneratedMonToBattleSetupParty (held item, Unown form, party)
HGSS_SLOT_ABILITY_CHECK = 0x02248150   # EncounterSlot_AbilityInfluenceOnSlotChoiceCheck (Magnet Pull, Static)
HGSS_SLOT_TYPE_PICK = 0x022480C0       # chooseAbilityCoercedSlot
HGSS_ENCOUNTER_PARAMS = 0x02248618     # EncounterGenState_Init: the lead's egg flag and ability, the save
HGSS_ABILITY_SUPPRESS = 0x022481EC     # DoesAbilitySuppressEncounter (Intimidate, Keen Eye): reads the lead's level
HGSS_SAFARI_LOAD_SLOTS = 0x020974C4    # SafariZoneAreaSet_LoadAreaEncounters: a file read, then 10 slots on the heap
SAFARI_SLOTS_SIZE = 10 * 8
HGSS_STARTER_CREATE_CALL = 0x020960E6  # the starter scene's CreateMon call (choose_starter.c, all three starters)
HGSS_CREATE_MON_END = 0x0206DED0
HGSS_CREATE_ROAMER = 0x020676EC        # Save_CreateRoamerByID: Raikou, Entei, Latios/Latias, once
HGSS_ROAMER_TRAINER_ID = 0x02028F88    # PlayerProfile_GetTrainerID_VisibleHalf
HGSS_SET_ROAMER_DATA = 0x0202DAB8
HGSS_ROAMER_PLACE = 0x02067830         # RoamerLocationSetRandom (after the creation)
HGSS_ADDRESSES = {
    RNG_STATE: 0x021D15A8,             # LCRNG_Next (0x0201FD44) loads 0x021D15A4 and uses [ptr, #4]
    MT_STATE: 0x021D15AC, MT_INDEX: 0x0210F6CC,
    LC_RANDOM: 0x0201FD44, MT_RANDOM: 0x0201FDB8, P_RANDOM: 0x0201FD68,
    CREATE_MON: 0x0206DE38, CREATE_WITH_NATURE: 0x0206E108,
    CREATE_WITH_GENDER_NATURE_LETTER: 0x0206E14C, GEN_PERSONALITY_BY_GENDER_NATURE: 0x0206E1EC,
    GET_BOX_MON_DATA: 0x0206E640, GET_MON_BASE_STAT: 0x0206FBE8, GET_NATURE: 0x0206FE2C, CALC_SHINY: 0x02070068,
    ALLOC_MON_ZEROED: 0x0206DD2C, ZERO_MON_DATA: 0x0206DCE4, GET_MON_DATA: 0x0206E540,
    SET_MON_DATA: 0x0206EC40, HEAP_FREE: 0x0201AB0C,
    # Gifts and eggs (src/script_pokemon_util.c, src/get_egg.c, src/daycare.c, src/save.c)
    GIVE_MON: 0x020541DC, STAMP_TRAINER: 0x020720FC, PARTY_ADD_MON: 0x02074524,
    SET_EGG_STATS: 0x0206C8B8, SPECIES_NAME: 0x0200BCDC, STRING_DELETE: 0x02026380,
    PLAYER_NAME_STRING: 0x02028F68, STAMP_EGG_TRAINER: 0x0208F260,          # MonSetTrainerMemo
    EGG_PID: 0x0206C274, EGG_PARENT: 0x0206C1E4, SET_EGG_PID: 0x02029334,  # GenerateEggPID, Daycare_EverstoneCheck
    MASUDA_CHECK: 0x02029344, SAVE_GET: 0x020272B0,                         # SaveData_Get (sSaveDataPtr, save.c)
    SAVE_PROFILE_GET: 0x02028E9C, PROFILE_TRAINER_ID: 0x02028F84,
}
_H = HGSS_ADDRESSES
HGSS_ENTRIES = (
    # Same opening as Diamond's wild entry: push {r4-r7,lr}; sub sp,#0x14; str r1,[sp,#0xc].
    # Stack arguments: encounter type, battler, battle setup. Battler 3 is a double battle's second Pokemon.
    Entry("wild", HGSS_GENERATE_REGULAR, HGSS_GENERATE_SAFARI, bytes.fromhex("f0b585b00391"), 0x14, 3, 4, "battler3",
          {HGSS_CREATE: "create", HGSS_SLOT_ABILITY_CHECK: "slot_ability_check",
           HGSS_ABILITY_SUPPRESS: "ability_suppress"}),
    # (fieldSystem, leadMon, rodType, encounterGen, encType, battler, battleSetup); always the enemy's
    # first Pokemon. Creation repeats up to 4 times until one IV is 31 (forceOnePerfectIV).
    Entry("safari", HGSS_GENERATE_SAFARI, HGSS_GENERATE_BUG_CONTEST, bytes.fromhex("f0b587b0071c"), 0x14, 3, 4, None,
          {HGSS_SAFARI_LOAD_SLOTS: "stub_safari_slots", _H[HEAP_FREE]: "stub_nothing", HGSS_CREATE: "create_perfect",
           HGSS_SLOT_ABILITY_CHECK: "slot_ability_check", HGSS_ABILITY_SUPPRESS: "ability_suppress",
           HGSS_DIV: "fast_div"}),
    # The contest's slot and level rolls (BugContest_GetEncounterSlot, in the contest's overlay) run
    # as the game's own, allocating and freeing their slot as the game does.
    Entry("bug_contest", HGSS_GENERATE_BUG_CONTEST, HGSS_GENERATE_SINGLE, bytes.fromhex("78b583b00e1c"), 0x14, 3, 4, None,
          {HGSS_CREATE: "create_perfect"}),
    # GiveMon(heapID, save, species, level, form, ability, heldItem, ball, encounterType): starters and
    # gift Pokemon. The dry run needs no stack argument (form, ability, item and ball go to stand-ins).
    Entry("gift", _H[GIVE_MON], 0x02054278, bytes.fromhex("f8b588b00e1c"), 0x18, 0, 4, None,
          {_H[ALLOC_MON_ZEROED]: "stub_alloc_mon", _H[ZERO_MON_DATA]: "stub_nothing",
           _H[CREATE_MON]: "stub_create_mon_rolled", _H[STAMP_TRAINER]: "stub_stamp_trainer",
           _H[SET_MON_DATA]: "stub_set_mon_data", _H[PARTY_ADD_MON]: "stub_return_zero", _H[HEAP_FREE]: "stub_nothing"}),
    # SetEggStats(mon, species, metLocation, profile, trainerMemoStrat, eggLocation): gift eggs (the
    # Togepi egg); a Manaphy egg is left alone.
    Entry("gift_egg", _H[SET_EGG_STATS], 0x0206C9B0, bytes.fromhex("0fb470b588b00e1c"), 0x20, 2, 4, "manaphy",
          {_H[GET_MON_BASE_STAT]: "stub_base_stat", _H[CREATE_MON]: "stub_create_mon_rolled",
           _H[SET_MON_DATA]: "stub_set_mon_data", _H[SPECIES_NAME]: "stub_alloc_mon", _H[STRING_DELETE]: "stub_nothing",
           _H[PLAYER_NAME_STRING]: "stub_alloc_mon", _H[STAMP_EGG_TRAINER]: "stub_stamp_trainer"}),
    # GenerateEggPID(daycare): the daycare egg's personality, from the Mersenne Twister (same
    # instructions as Diamond's); the Everstone check rolls the LCRNG once or twice.
    Entry("daycare", _H[EGG_PID], 0x0206C2CC, bytes.fromhex("f8b500900025"), 0x18, 0, 4, None,
          {_H[MT_RANDOM]: "stub_mt_counted", _H[SET_EGG_PID]: "stub_record_egg_pid", _H[EGG_PARENT]: "egg_parent",
           _H[GET_BOX_MON_DATA]: "stub_box_data", _H[GET_NATURE]: "fast_nature"}, search="search_mt"),
    # The starter scene creates Chikorita, Cyndaquil and Totodile back to back (CreateMon, then the
    # player as trainer) before the player picks one; each creation gets its own search. The dry run
    # is CreateMon with everything but the personality roll stood in, judged against the player's ID.
    Entry("starter", _H[CREATE_MON], HGSS_CREATE_MON_END, bytes.fromhex("0fb478b58bb0051c"), 0x10, 4, 4, None,
          {_H[ZERO_MON_DATA]: "stub_nothing", 0x0206DED0: "stub_create_mon_rolled_player",
           0x020725D8: "stub_nothing", _H[SET_MON_DATA]: "stub_set_mon_data", 0x0202B0C8: "stub_alloc_mon",
           _H[HEAP_FREE]: "stub_nothing", 0x0206E250: "stub_nothing"}, call_site=HGSS_STARTER_CREATE_CALL),
    # Save_CreateRoamerByID(saveData, idx): the roamer's PID is rolled once, against the visible
    # trainer ID, and every encounter rebuilds it with the full one, which decides the shiny. The
    # dry runs write nothing to the save.
    Entry("roamer", HGSS_CREATE_ROAMER, 0x020677F4, bytes.fromhex("f0b587b00491"), 0x14, 0, 4, None,
          {HGSS_SET_ROAMER_DATA: "stub_nothing", _H[ALLOC_MON_ZEROED]: "stub_alloc_mon",
           _H[ZERO_MON_DATA]: "stub_nothing", HGSS_ROAMER_TRAINER_ID: "stub_roamer_trainer_id",
           _H[CREATE_MON]: "stub_create_mon_rolled", _H[GET_MON_DATA]: "stub_return_zero",
           _H[HEAP_FREE]: "stub_nothing", HGSS_ROAMER_PLACE: "stub_nothing"}),
    # (fieldSystem, species, level, shiny, battleSetup): a forced shiny (r3) is the game's own and left alone.
    Entry("scripted", HGSS_GENERATE_SINGLE, 0x02247F9C, bytes.fromhex("f0b58bb0051c"), 0x14, 1, 4, "r3",
          {HGSS_CREATE: "create", HGSS_ENCOUNTER_PARAMS: "encounter_params"}),
)
HGSS_HELPERS = {
    "create": (HGSS_CREATE, HGSS_GENERATE_REGULAR, {
        _H[ALLOC_MON_ZEROED]: "stub_alloc_mon", _H[ZERO_MON_DATA]: "stub_nothing", _H[GET_MON_BASE_STAT]: "stub_base_stat",
        _H[GET_MON_DATA]: "stub_mon_data", HGSS_WILD_NATURE: "wild_nature",
        _H[CREATE_WITH_GENDER_NATURE_LETTER]: "create_with_gender_nature_letter", _H[SET_MON_DATA]: "stub_set_mon_data",
        HGSS_ADD_TO_BATTLE: "stub_add_to_battle", _H[HEAP_FREE]: "stub_nothing",
        _H[CREATE_WITH_NATURE]: "fast_create_with_nature"}),
    # The same function for the Safari Zone and the contest: the IVs are rolled and read back.
    "create_perfect": (HGSS_CREATE, HGSS_GENERATE_REGULAR, {
        _H[ALLOC_MON_ZEROED]: "stub_alloc_mon", _H[ZERO_MON_DATA]: "stub_nothing", _H[GET_MON_BASE_STAT]: "stub_base_stat",
        _H[GET_MON_DATA]: "stub_mon_data_ivs", HGSS_WILD_NATURE: "wild_nature",
        _H[CREATE_WITH_GENDER_NATURE_LETTER]: "create_with_gender_nature_letter", _H[SET_MON_DATA]: "stub_set_mon_data",
        HGSS_ADD_TO_BATTLE: "stub_add_to_battle", _H[HEAP_FREE]: "stub_nothing",
        _H[CREATE_WITH_NATURE]: "fast_create_with_nature_ivs"}),
    "wild_nature": (HGSS_WILD_NATURE, 0x022478A4, {_H[GET_MON_DATA]: "stub_mon_data", HGSS_DIV: "fast_div"}),
    "create_with_gender_nature_letter": (_H[CREATE_WITH_GENDER_NATURE_LETTER], _H[GEN_PERSONALITY_BY_GENDER_NATURE], {
        _H[CREATE_MON]: "stub_create_mon", _H[GEN_PERSONALITY_BY_GENDER_NATURE]: "gen_personality"}),
    "gen_personality": (_H[GEN_PERSONALITY_BY_GENDER_NATURE], 0x0206E21C, {_H[GET_MON_BASE_STAT]: "stub_base_stat"}),
    "slot_ability_check": (HGSS_SLOT_ABILITY_CHECK, 0x022481EC, {HGSS_SLOT_TYPE_PICK: "slot_type_pick"}),
    "slot_type_pick": (HGSS_SLOT_TYPE_PICK, HGSS_SLOT_ABILITY_CHECK, {_H[GET_MON_BASE_STAT]: "stub_base_stat"}),
    "encounter_params": (HGSS_ENCOUNTER_PARAMS, 0x02248698, {_H[GET_MON_DATA]: "stub_mon_data"}),
    "egg_parent": (_H[EGG_PARENT], _H[EGG_PID], {_H[GET_BOX_MON_DATA]: "stub_box_data"}),
    # The lead's level, read once per search instead of decrypting the lead on every dry run.
    "ability_suppress": (HGSS_ABILITY_SUPPRESS, 0x02248244, {_H[GET_MON_DATA]: "stub_mon_data"}),
}
HGSS_CATEGORIES = {"wild": ("wild", "safari", "bug_contest"), "legendaries": ("scripted", "roamer"),
                   "gifts": ("starter", "gift"), "eggs": ("gift_egg", "daycare")}
_HGSS = dict(mt_index=HGSS_ADDRESSES[MT_INDEX], addresses=HGSS_ADDRESSES, overlays={HGSS_OVERLAY_2: HGSS_OVERLAY_2_RAM},
             entries=HGSS_ENTRIES, helpers=HGSS_HELPERS, categories=HGSS_CATEGORIES)
HEARTGOLD_EU = Game("heartgold", "Pokemon - HeartGold Version (Europe)", "eb47ab4ba0326ae842135f62c7ec68cf85c9785f", **_HGSS)
SOULSILVER_EU = Game("soulsilver", "Pokemon - SoulSilver Version (Europe)", "27a25c23aa1c0ecabe48a30a004b96c9dbc97730", **_HGSS)

# The US releases: every ARM9 byte and every overlay the hook uses are identical to the EU
# English releases (they share the game codes; the header's revision byte and a few data files,
# mostly text, differ). Each is still its own profile, found by its own checksum, and the patcher
# checks every function it touches against the dump's own bytes.
def twin(game: Game, key: str, name: str, sha1: str) -> Game:
    """Another dump of `game`'s code: its profile under its own checksum (tools/add_dump.py finds these)."""
    return replace(game, key=key, name=name, sha1=sha1, base=game.base or game.key)


DIAMOND_US = twin(DIAMOND_EU_REV5, "diamond-us", "Pokemon - Diamond Version (USA) (Rev 5)",
                  "a46233d8b79a69ea87aa295a0efad5237d02841e")
PEARL_US = twin(PEARL_EU_REV5, "pearl-us", "Pokemon - Pearl Version (USA) (Rev 5)",
                "99083bf15ec7c6b81b4ba241ee10abd9e80999ac")
PLATINUM_US = twin(PLATINUM_EU, "platinum-us", "Pokemon - Platinum Version (USA)",
                   "ce81046eda7d232513069519cb2085349896dec7")
HEARTGOLD_US = twin(HEARTGOLD_EU, "heartgold-us", "Pokemon - HeartGold Version (USA)",
                    "4fcded0e2713dc03929845de631d0932ea2b5a37")   # the dump pret's pokeheartgold rebuilds
SOULSILVER_US = twin(SOULSILVER_EU, "soulsilver-us", "Pokemon - SoulSilver Version (USA)",
                     "f8dc38ea20c17541a43b58c5e6d18c1732c7e582")

GAMES = {g.sha1: g for g in (DIAMOND_EU_REV5, PEARL_EU_REV5, PLATINUM_EU, HEARTGOLD_EU, SOULSILVER_EU,
                             DIAMOND_US, PEARL_US, PLATINUM_US, HEARTGOLD_US, SOULSILVER_US)}
GAMES_BY_KEY = {g.key: g for g in GAMES.values()}

# Program fingerprints (program_fingerprint): the ARM9 binary and every overlay, decompressed. A dump
# whose fingerprint is one of these runs, byte for byte, the program of a dump checked on the bench,
# so it is patched the same way under its own checksum, whatever its data files (text, maps) hold.
PROGRAMS = {
    "67c7386830d73f421c4bfcfaf97acad8d7051eb6": "diamond",       # Diamond EU and US, Rev 5
    "6172c0a482150008a57020bba0c17dce25206fd1": "pearl",         # Pearl EU and US, Rev 5
    "66e564159dce8f390f50ba6d94b69b9edcef36c2": "platinum",      # Platinum EU
    "132ea9d888e804a36086d5e1a85f0e05715beda6": "platinum-us",   # Platinum US (overlay 94 differs from EU)
    "dd9ef3543d84104302412f8a9940a121ee2afe31": "heartgold",     # HeartGold EU and US
    "ddf3d05046f275d2f3e51b0f67b03c4bc66d9635": "soulsilver",    # SoulSilver EU and US
}
# The game code's last letter is the language: English releases (US and European) share "E".
LANGUAGES = {"E": "English", "P": "English", "D": "German", "F": "French", "I": "Italian", "S": "Spanish",
             "J": "Japanese", "K": "Korean"}


def program_fingerprint(rom: bytes) -> str:
    image = RomImage(rom)
    digest = hashlib.sha1(image.arm9_code)
    for overlay in range(image.u32(0x54) // 32):
        digest.update(image.overlay_code(overlay)[1])
    return digest.hexdigest()


def game_for(rom: bytes, sha1: str | None = None) -> Game | None:
    """The profile for a dump: a supported one by checksum, or a twin by program fingerprint, or None."""
    sha1 = sha1 or hashlib.sha1(rom).hexdigest()
    if sha1 in GAMES:
        return GAMES[sha1]
    try:
        base = PROGRAMS.get(program_fingerprint(rom))
    except (ValueError, IndexError, struct.error):
        return None
    if base is None:
        return None
    code, revision = rom[0x0C:0x10].decode("ascii", "replace"), rom[0x1E]
    series = GAMES_BY_KEY[base].name.split(" (")[0]
    language = LANGUAGES.get(code[3:], f"code {code}")
    name = f"{series} ({language}, version {revision})"
    return twin(GAMES_BY_KEY[base], f"{base.removesuffix('-us')}-{code.lower()}-v{revision}", name, sha1)


def entries_for(game: Game) -> tuple[Entry, ...]:
    if game.entries is not None:
        return game.entries
    return tuple(replace(e, start=game.at(e.start), end=game.at(e.end),
                         redirects={game.at(k): v for k, v in e.redirects.items()}) for e in ENTRIES)


def helpers_for(game: Game) -> dict:
    if game.helpers is not None:
        return game.helpers
    return {n: (game.at(s), game.at(e), {game.at(k): v for k, v in r.items()}) for n, (s, e, r) in HELPERS.items()}


CODE_SIZE = 0x700                 # hook code and literals; the copies follow
OWN_CODE_SIZE = 0x900             # the same for a game with its own entries (HeartGold, SoulSilver)


def code_size(game: "Game") -> int:
    return CODE_SIZE if game.entries is None else OWN_CODE_SIZE
VARS_SIZE = 0x20                  # +0 reached, +4 personality, +8 OT ID, +0xC (unused), +0x10 MT draws,
                                  # +0x14 parent-data entries
DUMMY_MON_SIZE = 0x10             # what the copied AllocMonZeroed returns; never written
# Base data the dry runs need (gender ratio, types), cached: the game reads it
# from the cartridge on every GetMonBaseStat call, which made a search take
# seconds on a real DS. Entries: (0x80000000 | species << 8 | field, value).
CACHE_ENTRIES = 256               # a hash table (stub_base_stat): the slot is 8 bits of the hashed key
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
    scratch: int = 0          # HeartGold/SoulSilver: the Safari Zone's slot list, once per search


def _layout(table_bytes: int, game: Game) -> Layout:
    address = BLOCK_START + code_size(game)
    copies = {}
    for name, start, end in ([(e.name, e.start, e.end) for e in entries_for(game)]
                             + [(n, s, e) for n, (s, e, _) in helpers_for(game).items()]):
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
    end = box_cache + 12 * BOX_CACHE_ENTRIES
    if game.entries is None:
        return Layout(copies, table, vars_, dummy, cache, mt_snapshot, box_cache, end)
    return Layout(copies, table, vars_, dummy, cache, mt_snapshot, box_cache, end + SAFARI_SLOTS_SIZE, end)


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


def _module(overlays: dict[int, bytes], address: int, rams: dict | None = None) -> int | None:
    """The overlay that holds `address`, or None for ARM9."""
    for overlay, ram in (rams or OVERLAYS).items():
        if ram <= address < ram + len(overlays[overlay]):
            return overlay
    return None


def _function(arm9: bytes, overlays: dict[int, bytes], start: int, end: int, rams: dict | None = None) -> bytes:
    overlay = _module(overlays, start, rams)
    if overlay is not None:
        ram = (rams or OVERLAYS)[overlay]
        return overlays[overlay][start - ram:end - ram]
    return arm9[start - 0x02000000:end - 0x02000000]


def _emit_entry(t: ThumbPatchBuilder, e: Entry) -> None:
    """Per-entry stub: frame, stack arguments, skip check, then the shared search.

    Frame (sp after `sub sp,#0x20`): [0..0xc] stack arguments for the dry runs,
    [0x10] s0, [0x14] budget, [0x18] dry-run copy, [0x1c] this entry's tail,
    [0x20..0x2c] r0-r3, [0x30] lr, [0x34 + push_size ...] the caller's stack arguments.
    """
    t.label(f"entry_{e.name}")
    if e.call_site is not None:
        t.emit_halfword(0xB4F0)                     # push {r4-r7}: a caller keeps these across a call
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
    if e.call_site is not None:                     # the called function, with the original arguments,
        t.emit_halfword(0xB008)                     # add sp,#0x20       registers, stack and lr
        t.emit_halfword(0x9804)                     # ldr r0,[sp,#0x10]: the caller's lr
        t.emit_halfword(0x4686)                     # mov lr,r0
        t.emit_halfword(0x9C05)                     # ldr r4,[sp,#0x14]
        t.emit_halfword(0x9D06)                     # ldr r5,[sp,#0x18]
        t.emit_halfword(0x9E07)                     # ldr r6,[sp,#0x1c]
        t.emit_halfword(0x9F08)                     # ldr r7,[sp,#0x20]
        t.emit_ldr_literal(0, f"lit_target_{e.name}")
        t.emit_halfword(0x9008)                     # str r0,[sp,#0x20]: [r0-r3, target] move up over r4-r7
        for k in range(3, -1, -1):
            t.emit_halfword(0x9800 | k)             # ldr r0,[sp,#4k]
            t.emit_halfword(0x9004 + k)             # str r0,[sp,#0x10+4k]
        t.emit_halfword(0xB004)                     # add sp,#0x10
        t.emit_halfword(0xBD0F)                     # pop {r0-r3,pc}
        return
    t.emit_halfword(0xB008)                         # add sp,#0x20
    t.emit_halfword(0xBC0F | (1 << e.ret_reg))      # pop {r0-r3, ret_reg}: ret_reg = return into the entry
    t.data += e.prologue[e.hook_offset:]            # the two replaced instructions
    t.emit_halfword(0x4700 | (e.ret_reg << 3))      # bx ret_reg


# ---- A few ARM-mode instructions, for the two hot loops (Thumb on the ARM9 has no
# multiply-high, so `x % 25` there needs the game's slow software division).
NATURE_MAGIC, NATURE_SHIFT = 0x51EB851F, 3   # floor(x / 25) == (x * MAGIC) >> 35 for every 32-bit x
# pid % 25 == n  <=>  ((pid - n) * INV25) mod 2^32 <= (2^32 - 1 - n) // 25. x -> (x - n) * INV25 is a
# bijection of the 32-bit numbers that sends n + 25k to k, so exactly those pids land at or under the bound.
INV25 = 0xC28F5C29                            # 25 * INV25 == 1 mod 2^32
NATURE_BOUND = 0x0A3D70A3                     # (2^32 - 1 - n) // 25 for n <= 20; one less for n = 21..24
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
def arm_mul(rd, rm, rs): return 0xE0000090 | (rd << 16) | (rs << 8) | rm                      # rd = rm * rs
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


def _emit_nature_loop(a: "_ArmBlock") -> None:
    """CreateMonWithNature's personality loop: two LCRandom rolls (low half first) until pid % 25 is
    the nature. In: r4 nature, r6 RNG state, r7/r8 the LCG. Out: r0 pid, r6 the state after it.
    9 instructions a roll (a divisibility test, not a remainder); r1-r3 and r12 are used."""
    a.ldr_literal(12, INV25)
    a.ldr_literal(3, NATURE_BOUND)
    a.op(0xE3540014)                         # cmp r4,#20
    a.op(0x82433001)                         # subhi r3,r3,#1
    a.here("loop")
    a.op(arm_mla(6, 6, 7, 8))                # state = state * mul + add
    a.op(arm_mov(0, 6, LSR, 16))             # low half
    a.op(arm_mla(6, 6, 7, 8))
    a.op(arm_mov(1, 6, LSR, 16))             # high half
    a.op(arm_orr(0, 0, 1, LSL, 16))          # pid
    a.op(arm_sub(1, 0, 4))
    a.op(arm_mul(1, 1, 12))                  # (pid - nature) * INV25
    a.op(arm_cmp(1, 3))
    a.b(0x8, "loop")                         # bhi: pid % 25 isn't the nature yet


def _emit_fast_math(t: ThumbPatchBuilder, vars_address: int, rng_state: int = RNG_STATE,
                    with_ivs: bool = False, mt: tuple[int, int, int] | None = None, div: int | None = None) -> None:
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
    a.ldr_literal(5, rng_state)
    a.op(arm_ldr(6, 5))                      # r6 = RNG state
    a.ldr_literal(7, LCG_MUL)
    a.ldr_literal(8, LCG_ADD)
    _emit_nature_loop(a)
    a.op(arm_str(6, 5))                      # the RNG where the loop left it
    a.ldr_literal(1, vars_address)
    a.op(arm_str(0, 1, 4))                   # record the personality
    a.op(arm_mov_imm(2, 1))
    a.op(arm_str(2, 1))                      # reached
    a.op(arm_pop(0x41F0))                    # pop {r4-r8,lr}
    a.op(ARM_BX_LR)
    a.finish()
    if mt is not None:
        _emit_fast_mt(t, vars_address, *mt)
    if div is not None:
        _emit_fast_div(t, div)
    if not with_ivs:
        return

    # The same, then CreateMon's two IV rolls, recorded as iv1 | iv2 << 16 at vars+0x1C: the
    # Safari Zone and the Bug-Catching Contest create up to 4 times until one IV is 31.
    a = _ArmBlock(t, "fast_create_with_nature_ivs")
    a.op(arm_push(0x41F0))
    a.op(arm_ldr(4, 13, 24))
    a.ldr_literal(5, rng_state)
    a.op(arm_ldr(6, 5))
    a.ldr_literal(7, LCG_MUL)
    a.ldr_literal(8, LCG_ADD)
    _emit_nature_loop(a)
    a.op(arm_mla(6, 6, 7, 8))                # IVs: HP, Attack, Defense
    a.op(arm_mov(1, 6, LSR, 16))
    a.op(arm_mla(6, 6, 7, 8))                # IVs: Speed, Sp. Attack, Sp. Defense
    a.op(arm_mov(2, 6, LSR, 16))
    a.op(arm_orr(1, 1, 2, LSL, 16))
    a.op(arm_str(6, 5))                      # the RNG where CreateMon leaves it
    a.ldr_literal(2, vars_address)
    a.op(arm_str(1, 2, 0x1C))
    a.op(arm_str(0, 2, 4))                   # the personality
    a.op(arm_mov_imm(3, 1))
    a.op(arm_str(3, 2))                      # reached
    a.op(arm_pop(0x41F0))
    a.op(ARM_BX_LR)
    a.finish()


def _emit_fast_div(t: ThumbPatchBuilder, game_div: int) -> None:
    """fast_div: the library's signed division (quotient r0, remainder r1) for the dry runs' hot
    divisors, LCRandom() % 25 (natures) and % 10 (the Safari Zone's rolls), by multiplying with the
    exact reciprocal; a negative dividend or any other divisor goes to the game's own routine."""
    a = _ArmBlock(t, "fast_div")
    a.op(0xE3500000)                         # cmp r0,#0
    a.b(0xB, "div_game")                     # blt: the game's own
    a.op(0xE3510019)                         # cmp r1,#25
    a.b(0x0, "div_25")
    a.op(0xE351000A)                         # cmp r1,#10
    a.b(0x0, "div_10")
    a.here("div_game")
    a.ldr_literal(12, game_div)
    a.op(0xE12FFF1C)                         # bx r12 (it returns to our caller)
    a.here("div_25")
    a.ldr_literal(12, NATURE_MAGIC)          # floor(x / 25) == (x * 0x51EB851F) >> 35
    a.b(0xE, "div_mul")
    a.here("div_10")
    a.ldr_literal(12, 0xCCCCCCCD)            # floor(x / 10) == (x * 0xCCCCCCCD) >> 35
    a.here("div_mul")
    a.op(arm_umull(2, 3, 0, 12))
    a.op(arm_mov(3, 3, LSR, 3))              # quotient
    a.op(arm_mul(2, 3, 1))
    a.op(arm_sub(1, 0, 2))                   # remainder
    a.op(arm_mov(0, 3))
    a.op(ARM_BX_LR)
    a.finish()


MT_MAG = 0x9908B0DF
MT_UPPER = 0xE2000102       # and r0,r0,#0x80000000
MT_LOWER = 0xE3C11102       # bic r1,r1,#0x80000000


def _emit_fast_mt(t: ThumbPatchBuilder, vars_address: int, mt_state: int, mt_index: int, mt_random: int) -> None:
    """stub_mt_counted: MTRandom for the daycare dry runs, counted (vars+0x10).

    The game's own Mersenne Twister (math_util.c), in ARM: the same twist over all 624 words
    when the index reaches 624, the same tempering, on the game's own state and index, so the
    MT ends exactly where the game's function would leave it. The game's Thumb version spends
    about 70 instructions per twisted word; an Everstone search draws ~25 times per candidate.
    An unseeded MT (index above 624) is left to the game's own function.
    """
    a = _ArmBlock(t, "stub_mt_counted")
    a.op(arm_push(0x41F0))                   # push {r4-r8,lr}
    a.ldr_literal(4, mt_state)
    a.ldr_literal(5, mt_index)
    a.op(arm_ldr(6, 5))                      # r6 = index
    a.ldr_literal(3, MT_WORDS)
    a.op(arm_cmp(6, 3))
    a.b(0x3, "mt_temper")                    # blo: a word left
    a.b(0x8, "mt_game")                      # bhi: unseeded, the game's own function
    a.ldr_literal(8, MT_MAG)
    a.op(arm_mov(7, 4))                      # p = &mt[0]
    a.ldr_literal(1, 4 * 397)
    a.op(arm_add(6, 4, 1))                   # q = &mt[397]
    a.ldr_literal(3, MT_WORDS - 397)

    def twist_word(next_from_p: bool) -> None:
        a.op(arm_ldr(0, 7))                  # mt[i]
        a.op(arm_ldr(1, 7, 4) if next_from_p else arm_ldr(1, 4))   # mt[i+1] (mt[0] for the last word)
        a.op(MT_UPPER)
        a.op(MT_LOWER)
        a.op(arm_orr(0, 0, 1))               # y
        a.op(0xE4962004 if next_from_p else arm_ldr(2, 6))          # ldr r2,[q],#4 / ldr r2,[q]
        a.op(_arm_dp(0b0001, 2, 2, 0, LSR, 1))                       # eor r2,r2,y,lsr #1
        a.op(0xE3100001)                     # tst y,#1
        a.op(0x10222008)                     # eorne r2,r2,r8 (MAG)

    a.here("mt_twist_a")                     # i = 0..226: q runs from mt[397]
    twist_word(True)
    a.op(0xE4872004)                         # str r2,[p],#4
    a.op(0xE2533001)                         # subs r3,r3,#1
    a.b(0x1, "mt_twist_a")
    a.op(arm_mov(6, 4))                      # i = 227..622: q runs from mt[0]
    a.ldr_literal(3, 396)
    a.here("mt_twist_b")
    twist_word(True)
    a.op(0xE4872004)
    a.op(0xE2533001)
    a.b(0x1, "mt_twist_b")
    twist_word(False)                        # i = 623: next is mt[0], q is mt[396]
    a.op(arm_str(2, 7))
    a.op(arm_mov_imm(6, 0))                  # index = 0
    a.here("mt_temper")
    a.op(0xE7940106)                         # ldr r0,[mt, index, lsl #2]
    a.op(0xE2866001)                         # add r6,r6,#1
    a.op(arm_str(6, 5))
    a.op(_arm_dp(0b0001, 0, 0, 0, LSR, 11))  # y ^= y >> 11
    a.ldr_literal(2, 0x9D2C5680)
    a.op(_arm_dp(0b0000, 1, 2, 0, LSL, 7))   # (y << 7) & 0x9D2C5680
    a.op(_arm_dp(0b0001, 0, 0, 1))           # eor r0,r0,r1
    a.ldr_literal(2, 0xEFC60000)
    a.op(_arm_dp(0b0000, 1, 2, 0, LSL, 15))  # (y << 15) & 0xEFC60000
    a.op(_arm_dp(0b0001, 0, 0, 1))           # eor r0,r0,r1
    a.op(_arm_dp(0b0001, 0, 0, 0, LSR, 18))  # y ^= y >> 18
    a.here("mt_count")
    a.ldr_literal(1, vars_address)
    a.op(arm_ldr(2, 1, 0x10))
    a.op(0xE2822001)                         # add r2,r2,#1
    a.op(arm_str(2, 1, 0x10))
    a.op(arm_pop(0x41F0))
    a.op(ARM_BX_LR)
    a.here("mt_game")
    a.ldr_literal(12, mt_random | 1)
    a.op(0xE12FFF3C)                         # blx r12
    a.b(0xE, "mt_count")
    a.finish()


def _emit_hgss_stand_ins(t: ThumbPatchBuilder, at) -> None:
    """HeartGold/SoulSilver only (built when their entries use them)."""
    # GetMonData during a dry run: the placeholder Pokemon's IVs come from the IV roll the
    # create stand-in recorded; anything else (the lead) goes to the per-search cache.
    t.label("stub_mon_data_ivs")
    t.emit_ldr_literal(3, "mtlit_dummy")
    t.emit_halfword(0x4298)                 # cmp r0,r3
    t.emit_b_cond("eq", "ivs_of_dummy")
    t.emit_b("stub_mon_data")
    t.label("ivs_of_dummy")
    t.emit_halfword(0x3946)                 # subs r1,#70: MON_DATA_HP_IV .. MON_DATA_SPDEF_IV -> 0..5
    t.emit_ldr_literal(2, "mtlit_vars")
    t.emit_halfword(0x69D0)                 # ldr r0,[r2,#0x1c]: iv1 | iv2 << 16
    t.emit_halfword(0x2903)                 # cmp r1,#3
    t.emit_b_cond("lo", "ivs_shift")
    t.emit_halfword(0x0C00)                 # lsrs r0,r0,#16
    t.emit_halfword(0x3903)                 # subs r1,#3
    t.label("ivs_shift")
    t.emit_halfword(0x008A)                 # lsls r2,r1,#2
    t.emit_halfword(0x1852)                 # adds r2,r2,r1: 5 * index
    t.emit_halfword(0x40D0)                 # lsrs r0,r2
    t.emit_halfword(0x211F)                 # movs r1,#31
    t.emit_halfword(0x4008)                 # ands r0,r1
    t.emit_halfword(0x4770)                 # bx lr
    # CreateBoxMon in a starter's dry run: its personality roll (low half first), recorded with the
    # player's trainer ID (the scene stamps the player as trainer right after).
    t.label("stub_create_mon_rolled_player")
    t.emit_halfword(0xB510)                 # push {r4,lr}
    t.emit_halfword(0x9802)                 # ldr r0,[sp,#8]: has a fixed personality?
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("ne", "player_fixed")
    t.emit_bl(at(LC_RANDOM))
    t.emit_halfword(0x1C04)                 # adds r4,r0,#0
    t.emit_bl(at(LC_RANDOM))
    t.emit_halfword(0x0400)                 # lsls r0,r0,#16
    t.emit_halfword(0x4320)                 # orrs r0,r4
    t.emit_b("player_record")
    t.label("player_fixed")
    t.emit_halfword(0x9803)                 # ldr r0,[sp,#0xc]
    t.label("player_record")
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x6048)                 # str r0,[r1,#4]
    t.emit_halfword(0x2001)                 # movs r0,#1
    t.emit_halfword(0x6008)                 # str r0,[r1]
    t.emit_bl(at(SAVE_GET))
    t.emit_bl(at(SAVE_PROFILE_GET))
    t.emit_bl(at(PROFILE_TRAINER_ID))
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x6088)                 # str r0,[r1,#8]
    t.emit_halfword(0xBD10)                 # pop {r4,pc}
    # PlayerProfile_GetTrainerID_VisibleHalf(profile) in a roamer's dry run: record the full trainer ID
    # (the one its battles give it) and return the visible half as the game does.
    t.label("stub_roamer_trainer_id")
    t.emit_halfword(0xB500)                 # push {lr}
    t.emit_bl(at(PROFILE_TRAINER_ID))
    t.emit_ldr_literal(1, "mtlit_vars")
    t.emit_halfword(0x6088)                 # str r0,[r1,#8]
    t.emit_halfword(0x0400)                 # lsls r0,r0,#16
    t.emit_halfword(0x0C00)                 # lsrs r0,r0,#16
    t.emit_halfword(0xBD00)                 # pop {pc}
    # SafariZoneAreaSet_LoadAreaEncounters(areaSet, area, type, time, heapID): the game's own
    # load (a file read) once per search, kept in the hook's block; the copy's frees do nothing.
    t.label("stub_safari_slots")
    t.emit_halfword(0xB51F)                 # push {r0-r4,lr}
    t.emit_ldr_literal(4, "mtlit_vars")
    t.emit_halfword(0x69A0)                 # ldr r0,[r4,#0x18]: loaded this search?
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("ne", "safari_loaded")
    t.emit_halfword(0xB082)                 # sub sp,#8
    t.emit_halfword(0x9808)                 # ldr r0,[sp,#0x20]: heapID
    t.emit_halfword(0x9000)                 # str r0,[sp]
    t.emit_halfword(0x9802)                 # ldr r0,[sp,#8]
    t.emit_halfword(0x9903)                 # ldr r1,[sp,#0xc]
    t.emit_halfword(0x9A04)                 # ldr r2,[sp,#0x10]
    t.emit_halfword(0x9B05)                 # ldr r3,[sp,#0x14]
    t.emit_bl(HGSS_SAFARI_LOAD_SLOTS)
    t.emit_halfword(0xB002)                 # add sp,#8
    t.emit_halfword(0x1C01)                 # adds r1,r0,#0
    t.emit_ldr_literal(2, "mtlit_safari_slots")
    t.emit_halfword(0x2300 | SAFARI_SLOTS_SIZE // 4)   # movs r3,#words
    t.label("safari_copy")
    t.emit_halfword(0xC910)                 # ldmia r1!,{r4}
    t.emit_halfword(0xC210)                 # stmia r2!,{r4}
    t.emit_halfword(0x3B01)                 # subs r3,#1
    t.emit_b_cond("ne", "safari_copy")
    t.emit_bl(at(HEAP_FREE))                # r0: the game's allocation
    t.emit_ldr_literal(4, "mtlit_vars")
    t.emit_halfword(0x2001)                 # movs r0,#1
    t.emit_halfword(0x61A0)                 # str r0,[r4,#0x18]
    t.label("safari_loaded")
    t.emit_ldr_literal(0, "mtlit_safari_slots")
    t.emit_halfword(0xB004)                 # add sp,#0x10
    t.emit_halfword(0xBD10)                 # pop {r4,pc}


def _emit_daycare_search(t: ThumbPatchBuilder, at=lambda a: a) -> None:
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
    t.emit_bl(at(SAVE_GET))
    t.emit_bl(at(SAVE_PROFILE_GET))
    t.emit_bl(at(PROFILE_TRAINER_ID))
    t.emit_halfword(0x9004)                 # str r0,[sp,#0x10]: the player's trainer ID
    t.emit_halfword(0x9808)                 # ldr r0,[sp,#0x20]: the daycare
    t.emit_bl(at(MASUDA_CHECK))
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
    t.emit_bl(at(CALC_SHINY))
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("ne", "mt_found")
    t.emit_halfword(0x9805)                 # ldr r0,[sp,#0x14]: Masuda?
    t.emit_halfword(0x2800)                 # cmp r0,#0
    t.emit_b_cond("eq", "mt_next")
    t.emit_halfword(0x2004)                 # movs r0,#4: the game re-derives up to 4 times
    t.emit_halfword(0x9000)                 # str r0,[sp]
    t.label("mt_masuda")
    t.emit_halfword(0x1C38)                 # adds r0,r7,#0
    t.emit_bl(at(P_RANDOM))
    t.emit_halfword(0x1C07)                 # adds r7,r0,#0
    t.emit_halfword(0x9804)                 # ldr r0,[sp,#0x10]
    t.emit_halfword(0x1C39)                 # adds r1,r7,#0
    t.emit_bl(at(CALC_SHINY))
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
    t.emit_bl(at(MT_RANDOM))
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
    # The parents' data, read through the game's own functions once per search:
    # each read decrypts the Pokemon, and the parents don't change during a search.
    t.label("stub_box_gender")              # GetBoxMonGender(mon)
    t.emit_ldr_literal(3, "mtlit_get_box_gender")
    t.emit_ldr_literal(1, "mtlit_gender_key")
    t.emit_b("box_cached")
    t.label("stub_mon_data")                # GetMonData(mon, field, NULL): numeric fields only here
    t.emit_ldr_literal(3, "mtlit_get_mon_data")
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


def build_wild_hook(arm9: bytes, overlays: dict[int, bytes], odds: int, game: Game = DIAMOND_EU_REV5) -> WildHook:
    attempts = attempts_for_odds(odds)
    if attempts < 2:
        raise ValueError("these odds need no search; leave the game unpatched")
    window, stride = search_window(attempts)
    span = search_span(window)
    bits = span.bit_length() - 1
    if (1 << bits) != span or bits > 32:
        raise ValueError("span must be a power of two")
    layout = _layout(8 * bits, game)
    entries, helpers = entries_for(game), helpers_for(game)
    A = game.at
    # Stand-ins only some games need are built only for them, so the others' hook stays as tested.
    used = {n for e in entries for n in e.redirects.values()} | {n for _, _, r in helpers.values() for n in r.values()}

    t = ThumbPatchBuilder()
    rng = "lit_rng"
    for e in entries:
        _emit_entry(t, e)

    # ---- the shared search.
    t.label("search")
    t.emit_ldr_literal(1, "lit_vars")
    t.emit_halfword(0x2000)                 # movs r0,#0
    t.emit_halfword(0x6148)                 # str r0,[r1,#0x14]: no Pokemon data read yet this search
    if "stub_safari_slots" in used:
        t.emit_halfword(0x6188)             # str r0,[r1,#0x18]: the Safari slot list isn't loaded yet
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
    t.emit_bl(A(LC_RANDOM))                    # personality = LCRandom() | LCRandom() << 16 (low half first)
    t.emit_halfword(0x1C04)                 # adds r4,r0,#0
    t.emit_bl(A(LC_RANDOM))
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
    t.emit_bl(A(PROFILE_TRAINER_ID))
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
    # GetMonBaseStat(species, field), cached in a small hash table: base data never changes, and
    # the game reads it from the cartridge on every call. Open addressing from a hashed slot, up to
    # 8 probes; a full run of 8 reuses its last slot. With Static or Magnet Pull a dry run looks up
    # both types of every slot, so a lookup has to take a few instructions, not a scan.
    t.label("stub_base_stat")
    t.emit_halfword(0xB5F0)                 # push {r4-r7,lr}
    t.emit_halfword(0x0204)                 # lsls r4,r0,#8
    t.emit_halfword(0x430C)                 # orrs r4,r1
    t.emit_halfword(0x2201)                 # movs r2,#1
    t.emit_halfword(0x07D2)                 # lsls r2,r2,#31
    t.emit_halfword(0x4314)                 # orrs r4,r2: key (never 0)
    t.emit_ldr_literal(5, "lit_golden")
    t.emit_halfword(0x4365)                 # muls r5,r4
    t.emit_halfword(0x0E2D)                 # lsrs r5,r5,#24: the key's slot
    t.emit_ldr_literal(6, "lit_cache")
    t.emit_halfword(0x2708)                 # movs r7,#8: probes
    t.label("cache_probe")
    t.emit_halfword(0x00EA)                 # lsls r2,r5,#3
    t.emit_halfword(0x1992)                 # adds r2,r2,r6
    t.emit_halfword(0x6813)                 # ldr r3,[r2]
    t.emit_halfword(0x42A3)                 # cmp r3,r4
    t.emit_b_cond("eq", "cache_hit")
    t.emit_halfword(0x2B00)                 # cmp r3,#0: empty
    t.emit_b_cond("eq", "cache_fill")
    t.emit_halfword(0x3501)                 # adds r5,#1
    t.emit_halfword(0x23FF)                 # movs r3,#255
    t.emit_halfword(0x401D)                 # ands r5,r3
    t.emit_halfword(0x3F01)                 # subs r7,#1
    t.emit_b_cond("ne", "cache_probe")
    t.label("cache_fill")
    t.emit_halfword(0x1C16)                 # adds r6,r2,#0: the slot to fill
    t.emit_bl(A(GET_MON_BASE_STAT))         # miss: the game's own lookup (r0, r1 unchanged)
    t.emit_halfword(0x6034)                 # str r4,[r6]
    t.emit_halfword(0x6070)                 # str r0,[r6,#4]
    t.emit_halfword(0xBDF0)                 # pop {r4-r7,pc}
    t.label("cache_hit")
    t.emit_halfword(0x6850)                 # ldr r0,[r2,#4]
    t.emit_halfword(0xBDF0)                 # pop {r4-r7,pc}
    t.label("stub_add_to_battle")           # ov06_0223D1BC: report success, add nothing
    t.emit_halfword(0x2001)
    t.label("stub_nothing")                 # ZeroMonData, Heap_Free, radar and honey-tree updates
    t.emit_halfword(0x4770)

    t.align(4)
    literals = [
        ("lit_rng", A(RNG_STATE)),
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
        ("lit_manaphy", MANAPHY),
        ("lit_mt_attempts", attempts),
        ("lit_mt_state", A(MT_STATE)),
        ("lit_mt_index", game.mt_index),
        ("lit_mt_snapshot", layout.mt_snapshot),
        ("lit_mt_snapshot_index", layout.mt_snapshot + 4 * MT_WORDS),
        ("lit_box_cache", layout.box_cache),
        ("lit_get_box_data", A(GET_BOX_MON_DATA) | 1),
        ("lit_get_box_gender", A(GET_BOX_MON_GENDER) | 1),
        ("lit_get_mon_data", A(GET_MON_DATA) | 1),
        ("lit_gender_key", 0xFFFF),
    ]
    if layout.scratch:
        literals.append(("lit_safari_slots", layout.scratch))
    for e in entries:
        if e.call_site is not None:
            literals.append((f"lit_target_{e.name}", e.start | 1))
        literals.append((f"lit_copy_{e.name}", layout.copies[e.name] | 1))
        literals.append((f"lit_tail_{e.name}", BLOCK_START + t.labels[f"tail_{e.name}"] | 1))
    for label, value in literals:
        t.label(label)
        t.emit_word(value)
    # The daycare search and the fast loops follow, with their own literals
    # (Thumb literal loads reach only about 1 KB forward).
    _emit_daycare_search(t, A)
    if {"stub_mon_data_ivs", "stub_safari_slots", "stub_roamer_trainer_id", "stub_create_mon_rolled_player"} & used:
        _emit_hgss_stand_ins(t, A)
    t.align(4)
    for label, value in literals:
        t.label("mt" + label)
        t.emit_word(value)
    _emit_fast_math(t, layout.vars, A(RNG_STATE), with_ivs="fast_create_with_nature_ivs" in used,
                    mt=(A(MT_STATE), game.mt_index, A(MT_RANDOM)) if "stub_mt_counted" in used else None,
                    div=HGSS_DIV if "fast_div" in used else None)
    code = t.build(BLOCK_START)
    if len(code) > code_size(game):
        raise ValueError("hook code overlaps the copied functions")

    def target(name: str) -> int:
        return layout.copies[name] if name in layout.copies else BLOCK_START + t.labels[name]

    payload = bytearray(layout.end - BLOCK_START)
    payload[:len(code)] = code
    copies = [(e.name, e.start, e.end, e.redirects) for e in entries]
    copies += [(name, start, end, redirects) for name, (start, end, redirects) in helpers.items()]
    for name, start, end, redirects in copies:
        original = _function(arm9, overlays, start, end, game.overlays)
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
    entry_offsets = {e.name: t.labels[f"entry_{e.name}"] for e in entries}
    return WildHook(odds, attempts, window, stride, span, layout, entry_offsets, bytes(payload))


# What the app's switches turn on: each category is the hook entries it wires in.
# A category that is off keeps the game's own code at its entries, byte for byte.
CATEGORIES = {
    "wild": ("wild",),                      # grass, surfing, fishing, swarms
    "radar": ("radar_chain", "radar_patch"),
    "honey": ("honey",),
    "legendaries": ("scripted",),           # legendaries, story Pokemon, Diamond/Pearl's first battle
    "gifts": ("gift",),                     # starters, Eevee, fossils
    "eggs": ("gift_egg", "daycare"),
}


# The last 32 bytes of the hook block: who made the patch and how. Copied to RAM with the hook and
# never run; it lets the app recognise a ROM it already patched (patched_info).
SIGNATURE = struct.Struct("<4s3BxIH2x16s")    # "KPDS", version, odds, category mask, game key


def _signature(odds: int, categories: set[str], game: Game) -> bytes:
    version = [int(part) for part in __version__.split(".")[:3]]
    mask = sum(1 << i for i, name in enumerate(sorted(CATEGORIES)) if name in categories)
    return SIGNATURE.pack(b"KPDS", *version, odds, mask, game.key.encode("ascii")[:16])


def patched_info(rom: bytes) -> dict | None:
    """A ROM KiraPatch DS already patched: {version, odds, categories, game}, or None for any other ROM.
    Patches made before 1.1.1 carry no signature: then only "version" is there, as None."""
    try:
        arm9 = RomImage(rom).arm9_code
        start = read_module_params(arm9).autoload_start
        for block in read_autoload_blocks(arm9):
            if block.destination == BLOCK_START:
                data = arm9[start - MAIN_RAM:start - MAIN_RAM + block.size]
                break
            start += block.size
        else:
            return None
    except (ValueError, IndexError, struct.error):
        return None
    if len(data) < SIGNATURE.size or data[-SIGNATURE.size:][:4] != b"KPDS":
        return {"version": None}
    _, major, minor, patch, odds, mask, key = SIGNATURE.unpack(data[-SIGNATURE.size:])
    return {"version": f"{major}.{minor}.{patch}", "odds": odds,
            "categories": [name for i, name in enumerate(sorted(CATEGORIES)) if mask >> i & 1],
            "game": key.rstrip(b"\0").decode("ascii", "replace")}


def patch_wild(clean: bytes, odds: int, categories: set[str] | frozenset[str] | None = None) -> tuple[bytes, WildHook]:
    """A supported dump (see GAMES) with the hook at the given odds, for the given categories (all by default)."""
    if categories is None:
        categories = set(CATEGORIES)
    unknown = set(categories) - set(CATEGORIES)
    if unknown:
        raise ValueError(f"unknown categories: {', '.join(sorted(unknown))}")
    if not categories:
        raise ValueError("choose at least one kind of Pokemon")
    game = game_for(clean)
    if game is None:
        raise ValueError("this dump is not one KiraPatch DS has been checked against")
    game_categories = game.categories or CATEGORIES        # a category the game doesn't have is skipped
    enabled = {name for category in categories if category in game_categories for name in game_categories[category]}
    if not enabled:
        raise ValueError("none of the chosen kinds of Pokemon exist in this game")
    rom = RomImage(clean)
    files = {overlay: rom.overlay_file_id(overlay) for overlay in game.overlays}
    for overlay, ram in game.overlays.items():
        if rom.u32(rom.u32(0x50) + 32 * overlay + 4) != ram:
            raise ValueError(f"overlay {overlay} does not load at {ram:#x}")
    compressed = {overlay for overlay in game.overlays if rom.u32(rom.u32(0x50) + 32 * overlay + 0x1C) >> 24 & 1}
    overlays = {overlay: bytearray(rom.overlay_code(overlay)[1]) for overlay in game.overlays}
    arm9 = rom.arm9_code
    frozen = {overlay: bytes(data) for overlay, data in overlays.items()}
    entries = entries_for(game)
    for e in entries:
        if _function(arm9, frozen, e.start, e.start + len(e.prologue), game.overlays) != e.prologue:
            raise ValueError(f"{game.name} does not have the expected {e.name} entry")
    hook = build_wild_hook(arm9, frozen, odds, game)
    payload = hook.payload + _signature(odds, {c for c in categories if c in game_categories}, game)
    if BLOCK_START + len(payload) > BLOCK_END:
        raise ValueError("the hook does not fit in the free block")
    rom.add_arm9_autoload(BLOCK_START, payload)        # code before the autoload data keeps its place
    arm9_offset = rom.u32(0x20)
    for e in entries:
        if e.name not in enabled:
            continue
        site = e.start + e.hook_offset if e.call_site is None else e.call_site
        bl = encode_thumb_bl(site, BLOCK_START + hook.entry_offsets[e.name])
        if e.call_site is not None:
            original = _function(arm9, frozen, site, site + 4, game.overlays)
            if original != encode_thumb_bl(site, e.start):
                raise ValueError(f"{game.name} does not call {e.name}'s function at {site:#x}")
        overlay = _module(frozen, site, game.overlays)
        if overlay is not None:
            at = site - game.overlays[overlay]
            overlays[overlay][at:at + 4] = bl
        else:
            at = arm9_offset + site - 0x02000000
            rom.data[at:at + 4] = bl
    for overlay, data in overlays.items():
        if overlay in compressed:
            rom.write_overlay(overlay, bytes(data))       # stored decompressed from now on
        else:
            rom.write_file(files[overlay], bytes(data))
    return rom.finalize(), hook


def patch_diamond_wild(clean: bytes, odds: int) -> tuple[bytes, WildHook]:
    """Kept for the tools; any supported dump works (see patch_wild)."""
    return patch_wild(clean, odds)
