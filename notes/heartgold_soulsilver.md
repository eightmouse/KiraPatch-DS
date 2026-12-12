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

## The hook (first version)

`diamond_wild.py` HGSS profile: entries `wild` (FieldSystem_GenerateRegularEncounter, battler 3 skipped) and `scripted` (FieldSystem_GenerateSingleWildPokemon, forced shiny skipped). Copies: the creation function, Synchronize nature, Cute Charm creation and its PID helper, the Magnet Pull/Static slot pick, EncounterGenState_Init and DoesAbilitySuppressEncounter, the last two with `GetMonData` sent to the per-search cache (Intimidate/Keen Eye decrypted the lead on every dry run: 66M instructions at 1/2, now 2.3M).

Free RAM: the HG/SS heaps (`0xD200 + 0x23600 + 0x10 + 0x11D000`, `src/system.c`) start after the highest overlay (`0x0226EC40`) and end about `0x023BC550`, so the hook block (`0x023C8000`) is clear by about 47 KB (Diamond: 175 KB).

Bench (`tools/check_hgss.py`, both games, 1/16 and 1/2): grass, surfing, fishing, Rock Smash, Headbutt, Synchronize, Cute Charm, Static, Hustle, repel, Intimidate, the second Pokemon of a double battle (left alone), scripted battles, the Red Gyarados (left alone): every Pokemon byte-identical to the unpatched game from the committed state, creation code run once. An exhaustive replay of the hook's candidate list (60 encounters) agrees with the hook's commit every time. Cost of a full search at 1/2: about 5M instructions; Static/Magnet Pull leads up to about 17M (the base-stat cache's linear scan; shared with D/P/Pt, a follow-up).

Shiny rate note: the unpatched game's own rate per encounter is a little under 1/8192 (Method 1 with the nature loop: about 1/8473 for the test trainer ID), and a Cute Charm lead's gender-locked PIDs are almost never shiny, so the bench's 1/8192-based expectation runs a few percent high for every game.

Melon: the 1/2 test ROM boots through the intro (decompressed ARM9 plus the uncompressed overlay 2).

## Everything else (second version)

- **Safari Zone** (`FieldSystem_GenerateSafariEncounter`): the area's slot list is a file read (`SafariZoneAreaSet_LoadAreaEncounters`, `0x020974C4`); the dry runs load it once per search into the hook's block (`stub_safari_slots`, flag at vars+0x18 reset at each search). Creation repeats up to 4 times until one IV is 31: `fast_create_with_nature_ivs` also makes CreateMon's two IV rolls and records them (vars+0x1C), and `stub_mon_data_ivs` answers the placeholder's IV reads from them (CreateMonWithNature = PID loop + 2 IV draws, checked on the bench, 40 of 40).
- **Bug-Catching Contest** (`FieldSystem_GenerateBugContestEncounter_Internal`): same IV loop; the contest's slot and level rolls (`BugContest_GetEncounterSlot`, overlay 24 at `0x022598C0`) run as the game's own, allocating and freeing their slot.
- **Starters**: not `GiveMon`. The starter scene (`choose_starter.c`, task at `0x0209602C`) creates Chikorita, Cyndaquil and Totodile back to back with `CreateMon` (one call site, `0x020960E6`), stamps the player as trainer, and adds the one picked. That call is hooked (a call-site entry: the hook searches, then calls `CreateMon` with the original arguments and return address), so each starter gets its own search; the dry run is `CreateMon` with everything but the personality roll stood in, judged against the player's trainer ID. Found after the first emulator test (no shiny starters in 10+ resets at 1/2): the bench had only checked `GiveMon`.
- **Gifts**: `GiveMon` `0x020541DC` (same opening as Diamond's; Diamond's stand-ins). **Gift eggs**: `SetEggStats` `0x0206C8B8` (Manaphy left alone). **Daycare eggs**: `GenerateEggPID` `0x0206C274` (same instructions as Diamond's), `Daycare_EverstoneCheck` `0x0206C1E4` (one or two LCRNG rolls; the search saves and restores the LCRNG), Masuda check `0x02029344`, `SaveData_Get` `0x020272B0` (the earlier of two identical accessors; its global is written by `SaveData_New` in save.c).
- **Roamers**: `Save_CreateRoamerByID` `0x020676EC` rolls the PID once (CreateMon against the visible trainer ID); battles rebuild the roamer with the full trainer ID, which decides the shiny. The dry run records the full ID (`stub_roamer_trainer_id`) and writes nothing to the save (`SetRoamerData`, `RoamerLocationSetRandom` stood in).
- Code area: HG/SS's hook code is about 0x700 bytes, so games with their own entries get 0x800 (`OWN_CODE_SIZE`); stand-ins only HG/SS use are built only for them. Diamond/Pearl/Platinum output is byte-identical to before.

Bench: `check_hgss.py` (wild, Safari, contest, gifts, roamers, scripted) and `check_eggs.py --game heartgold|soulsilver` (gift and daycare eggs, the game's MT matches the Python model): both games pass at 1/16 and 1/2.

## Emulator and PKHeX (2026-12-09, HeartGold EU, test ROMs at 1/2)

- Wild encounters: 4 shiny in the first 15, then odds that looked right; no pauses or freezes.
- Starters: after the register fix, about half the starters shiny over many resets (1 or 2 of the 3 balls each time).
- PKHeX.Core 26.3.6.0 (`tools/pkhex_check_save.py`, reads SAV4HGSS): shiny Totodile L5 (Static Encounter, Method 1), shiny Pidgey L2 and L4 and shiny Sentret L2 (Wild Encounter, Grass, Method 1): all legal. The unpatched-ROM save's Cyndaquil is legal too.

## Search cost (1.1)

Safari Zone grass at 1/2, HeartGold EU, measured by basic-block sizes on the harness: mean 8.7M, worst 13.2M instructions before; mean 7.0M, worst 10.6M after.

- The personality loop (`_emit_nature_loop`, all games) tests `pid % 25 == nature` as a divisibility check: `((pid - n) * INV25) mod 2^32 <= (2^32 - 1 - n) // 25`. `x -> (x - n) * INV25` is a bijection of the 32-bit numbers that sends `n + 25k` to `k`, so exactly the right pids pass. 9 instructions a roll instead of 12.
- `fast_div` stands in for the library's signed division (`0x020F2998`, quotient r0, remainder r1) in `getWildMonNature` and the Safari copy: the hot divisors are 25 (natures, ~24,000 calls in three Safari searches) and 10 (the Safari copy's own roll, ~7,800); both by an exact reciprocal, anything else goes to the game's routine. The copies reach the routine with `blx`; a redirected `blx` becomes a `bl` to the Thumb entry of the stand-in.
- What's left is the game's own work: about 3 creations per candidate (CreateMonWithNature: ~25 personality rolls each), then the copied loop's six IV reads per creation.
