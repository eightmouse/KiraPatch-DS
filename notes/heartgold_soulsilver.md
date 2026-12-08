# HeartGold / SoulSilver (EU) notes

Dumps: `IPKE` / `IPGE`, revision 10 (the English EU release shares the US game code, as Diamond's ADAE does).

## Compression

Unlike Diamond, Pearl and Platinum, HG/SS store ARM9 (`compressed_static_end` = `0x020BA314`) and 127 of 129 overlays BLZ-compressed. `RomImage.arm9_code` and `RomImage.overlay_code()` decompress; every overlay decodes to its overlay-table size. The patcher's `add_arm9_autoload` still refuses compressed ARM9: patching HG/SS needs either a decompressed ARM9 written back (clear `compressed_static_end`) or a block placed after decompression.

## RNG (HeartGold EU, decompressed ARM9)

- LCRNG_Next `0x0201FD44`: loads the pointer `0x021D15A4`, uses `[ptr, #4]`, so the state is `0x021D15A8` (Platinum's layout).
- MT state `0x021D15AC`, MT index `0x0210F6CC` (from MTRNG_Next's literal pool at `0x0201FE9C`).
- `0x0201FD68` is the pure `x * 0x6C078965 + 1` helper, not a stateful RNG.

## What carries over from Diamond (same instructions)

CreateMonWithNature `0x0206E108`, CalcShininess `0x02070068`, GetBoxMonData `0x0206E640`, CreateBoxMon `0x0206DED0`, the daycare egg PID routine `0x0206C274`, daycare init `0x020292B0`, the slot type pick `0x022480C0` (overlay 2). SoulSilver matches the same set.

## Where Pokemon are made (pret pokeheartgold, `src/field/encounter_check.c` unless noted)

Every wild Pokemon goes through **`generateWildNonShinyAndAddToParty`** (nature roll, then `CreateMonWithNature`, or `CreateMonWithGenderNatureLetter` for Cute Charm). The slot and level rolls happen in its callers, so like Diamond the hook belongs at the callers, so that the dry run includes the slot and level draws:

- `FieldSystem_GenerateRegularEncounter`: grass, surfing, fishing, Rock Smash, Headbutt.
- `FieldSystem_GenerateSafariEncounter` and `FieldSystem_GenerateBugContestEncounter_Internal`: `forceOnePerfectIV`, so creation repeats up to 4 times until one IV is 31; the dry run must copy that loop.
- `FieldSystem_GenerateSingleWildPokemon`: scripted battles (`SetupAndStartWildBattle`, fateful battles, the first battle) in `src/encounter.c`. Its `shiny` path (`generateWildShinyAndAddToParty`, e.g. the Red Gyarados) is already shiny and stays untouched.
- Gifts: `GiveMon` / `GiveEgg` in `src/script_pokemon_util.c`. Daycare eggs: `src/daycare.c` (MT, Masuda check `Save_Daycare_MasudaCheck`).
- Roamers: the PID is made once, when the roamer is created (`src/field_roamer.c`, `CreateMon(..., OT_ID_PRESET, PlayerProfile_GetTrainerID_VisibleHalf)`), and reused for every encounter (`initRoamingWildmon`). It is created against the visible trainer ID only; check how that interacts with the shiny check before hooking.
- Leave alone: Pal Park (`Task_PalParkEncounter`), Pokewalker, in-game trades (`npc_trade.c`), Mystery Gift.
