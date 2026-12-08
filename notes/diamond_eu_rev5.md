# Pokemon - Diamond (EU) Rev 5 Notes

## Fingerprint

- Label: `Pokemon - Diamond (EU) Rev 5`
- Game code: `ADAE`
- CRC32: `0xDCF7050B`
- SHA-1: `66d2fbfb0dbc1f86a3d726971196989b950092bc`

## Confirmed ARM9 Findings

These are the main Diamond EU Rev 5 ARM9 addresses I have confirmed so far:

- `create_mon_wrapper`: `0x66ACC`
- `create_mon_core_callsite`: `0x66AF4`
- `create_mon_core`: `0x66B64`
- `shiny_xor_compare`: `0x66BCA`
- `shiny_reroll_branch`: `0x66BD2`
- `shiny_check_wrapper`: `0x68A88`
- `shiny_check_predicate`: `0x68AAC`
- `rng16_helper`: `0x1B9EC`
- `pid_mod_25_helper`: `0x68884`

## What Those Addresses Mean

The current working interpretation is:

- `0x66ACC` is the wrapper that sets up the create-mon helper call.
- `0x66AF4` is the only currently confirmed ARM9 callsite into `0x66B64`.
- `0x66B64` is the create-mon core I am currently hooking.
- `0x66BCA` is an exact PID/OTID shiny compare in the `xor < 8` form.
- `0x68AAC` is a smaller reusable shiny predicate that returns a boolean-like result.
- `0x68A88` is a wrapper around that predicate that reads the needed mon fields first.

## Hook Cave

The current working hook cave for this ROM is an internal ARM9 zero-filled region at `0xF5CBC` with `0x58` bytes available.

I also confirmed that ARM9 ends at `0x107724` and the next ROM section starts at `0x10B800`, leaving a post-ARM9 ROM gap of `0xDC` bytes. That external gap looked usable on paper, but it stalled in MelonDS during starter generation even for a passthrough trampoline, so I am no longer treating it as the safe primary cave for Diamond.

## Experimental Patch Status

I now have a Python patch path that can:

- validate the exact Diamond EU Rev 5 fingerprint
- redirect the `0x66AF4` callsite into a compact ARM9 hook
- write the hook into the internal ARM9 cave at `0xF5CBC`
- keep the ARM9 size field unchanged because the cave is already inside the loaded image
- recompute and write the DS header CRC16

This is still experimental, but it is now using the working internal-cave layout instead of the older post-ARM9 extension path.

## Development Test Odds

For active hook development, I am treating these as practical manual test rates:

- `1/16`
- `1/64`

I am not treating `1/4096` as a reasonable manual validation target while the hook is still being stabilized.

## Current Callsite Coverage Signals

The current tracked-callsite analysis reports:

- `create_mon_core`: 1 THUMB callsite in `arm9.bin`, which is the known wrapper-internal call at `0x66AF4`
- `create_mon_wrapper`: 24 THUMB callsites across `arm9.bin`, `overlay_0005`, `overlay_0006`, and `overlay_0070`
- `shiny_check_predicate`: 8 THUMB callsites across `arm9.bin`, `overlay_0005`, and `overlay_0006`
- `shiny_check_wrapper`: 1 THUMB callsite in `arm9.bin`

My current interpretation is that the working internal-cave hook is likely reaching more than just the opening starter path, because multiple ARM9 and overlay entry points funnel into the same wrapper. That is encouraging, but it is still not proof that every gift, static, and other generation context is covered.

## Callsite Fingerprints

The tracked-callsite report now records a few more concrete fields for each wrapper/helper hit:

- enclosing function start
- direct xref count into that function start
- wrapper return address (`callsite + 4 | 1` for THUMB callers)
- the last visible `r1`/`r2`/`r3` setup instructions before the call
- the last visible stack argument stores to `sp+0x0`, `sp+0x4`, `sp+0x8`, and `sp+0xC`

That extra metadata is already useful for pruning bad wild-encounter candidates.

High-confidence non-wild fingerprints:

- `0x0203ED2C` sets `r2 = #0x32`, which makes it a fixed-level-50 builder rather than an ordinary field-wild path.
- `0x02047814` contains two direct wrapper calls in one function and both use fixed low levels (`#5` and `#2`). That looks like a paired scripted battle builder, not a random field encounter.
- `0x02077894` and `0x02077CD4` both use fixed level `#5`, while `0x02077E90` uses fixed level `#1`. Those are scene- or mode-specific builders, not generic grass/cave/surf generation.
- `0x02082D60` copies explicit move/template data into the created mon after the wrapper call, which is strongly trainer/template-like rather than ordinary wild generation.
- the `overlay_0005` wrappers all use fixed level `#1` and then copy multiple post-create fields (`0x9A`, `0x9B`, move slots, and related data), which is again much more template-heavy than a normal wild path.
- `overlay_0006` function `0x022489D4` copies a very large block of structured data into the mon after creation (`0x46` through `0x4D`, then `0x13` through `0x17`, then `0x90`). That is high-confidence template/export behavior, not a plain wild encounter builder.

Remaining direct-call candidates with dynamic-looking level/species setup:

- `0x0204A048`
- `0x02060512`
- `0x0223C854`
- `0x021D80C8`

I still do not want to overclaim any of those as the exact wild path yet. They are simply the direct wrapper callers that do not collapse immediately into the fixed-level/template buckets above.

## Fixed-PID Reroll Constraint

A key runtime finding is that not every `create_mon_wrapper` caller is actually rerollable at the wrapper level. `create_mon_core` treats the first stack argument (`[sp,#0x0]` from the wrapper caller) as a mode flag: if it is non-zero, the core uses the caller-supplied personality value instead of generating a fresh random PID internally.

That means a wrapper-level reroll loop can spin forever on the exact same non-shiny result for those paths. I have now confirmed that several starter-scene candidates fall into that bucket:

- `0x02066D90 -> 0x02066DCF` passes `sp+0x0 = 1` and `sp+0x4 = generated_pid`
- `0x02066DD4 -> 0x02066E71` passes `sp+0x0 = 1` and `sp+0x4 = generated_pid`
- `0x021D80C8 -> 0x021D8119` passes `sp+0x0 = 1` and `sp+0x4 = [r5,#0x28]`
- `0x02077894 -> 0x020778D9` and `0x02077CD4 -> 0x02077DB5` also pass non-zero mode values and look like deterministic scene/display builders

Because of that, the hook now skips rerolls automatically whenever the wrapper call is in fixed-PID mode. That reduces fake hitches and keeps the diagnostics focused on genuinely random-PID creation paths.

## Likely Context Buckets

These are my current best context labels for the main callsite clusters.

High confidence:

- `overlay_0005` and `overlay_0006` contain scripted builders that explicitly reroll a candidate personality through `shiny_check_predicate` before they call `create_mon_wrapper`. That makes them look much more like trainer-side or other scripted non-wild generation paths than ordinary random encounters.
- the ARM9 cluster around `0x0206AE0C` is a multi-mon template builder. It calls `create_mon_wrapper` several times in one flow and then copies move/template data into the resulting mons, which is strongly consistent with trainer-party-like setup rather than a single wild encounter.
- `overlay_0070` is a tiny scene-specific overlay with a single `create_mon_wrapper` call and a local table-driven loop around it. That is clearly a scripted scene path, not a generic field-wide encounter path.

Medium confidence:

- `overlay_0070` is likely part of the opening starter and first-battle sequence, or another similarly early one-off scripted battle path. The confidence here comes from its tiny size, its single mon-creation caller, and the fact that the user-confirmed starter battle now works on the internal-cave builds.
- at least some of the remaining single-call ARM9 functions look like one-off scripted mon builders rather than the ordinary wild path, but I have not pinned them to exact scenes yet.

Still unpinned:

- the exact wild-encounter caller has not been isolated to one precise function yet
- gift, static, fossil, egg, and in-game trade contexts have not been individually traced yet
- because wild encounters already work on the live internal-cave patch, either one of the remaining dynamic-looking direct callers is the real field-wild path, or there is still an unproven upstream path that needs runtime filtering to separate it cleanly
- I should not claim full player-facing encounter coverage until those paths are tested or mapped more directly

## Current Runtime Status

I also now have an experimental caller-return filter in the patcher. It uses the wrapper's saved outer LR at `[sp,#0x3C]`, so I can generate ROMs that only reroll for one exact upstream caller at a time. That gives me a practical runtime path to prove whether a specific callsite bucket is driving starters, wilds, or other contexts without disturbing the rest of the game.

What is confirmed:

- analysis and profile detection are working
- the exact helper addresses above are stable for this ROM revision
- the internal-cave patch pipeline produces working starter generation in MelonDS
- the first starter battle can be entered and completed on the working internal-cave builds
- basic wild encounters also work, with a small expected hitch before encounter generation at `1/64`
- the patched ROM header CRC updates correctly without growing ARM9

What is not confirmed yet:

- direct shiny observation on the latest working test builds
- broader encounter-path coverage beyond the currently confirmed starter and wild entry points
- whether this exact hook path covers every shiny-relevant generation context I will eventually care about

## Test Notes So Far

Observed during emulator testing:

- the first post-ARM9 experimental starter hooks froze after starter selection in MelonDS while music kept playing
- a pure passthrough hook in that external post-ARM9 cave also stalled, which pointed away from the reroll logic and toward the cave strategy itself
- a pure passthrough hook moved into the internal ARM9 cave at `0xF5CBC` reached the starter battle cleanly and completed the first fight
- the real reroll builds `1/4096_v6` and `1/64_v6` also reached the starter battle cleanly on the internal cave path
- `1/64_v6` shows a small expected hitch before generation, and 20-30 wild encounters with no shiny is still statistically plausible at that rate

## Generation Map (rebuild, from the pret decompilation)

The pret `pokediamond` decompilation targets the US Diamond build, but its ARM9 and overlay 6 addresses match this EU Rev 5 dump byte for byte at every function checked below. That makes it the map for this revision.

RNG:

- `LCRandom` at `0x0201B9EC`: the Gen 3 LCRNG (`* 0x41C64E6D + 0x6073`), returns the high 16 bits
- RNG state at `0x021C4D48`
- unlike Gen 3, nothing advances it once per frame; only game events roll it

Shared creation (ARM9):

- `CreateMon` `0x02066ACC` -> `CreateBoxMon` `0x02066B64`: without a fixed PID, two rolls for the PID (low half first), then two rolls for the IVs. This is the starter path.
- `CreateMonWithNature` `0x02066D90`: rolls PIDs (two rolls each) until `PID % 25` is the nature, then `CreateMon` with that fixed PID (two IV rolls).
- `CreateMonWithGenderNatureLetter` `0x02066DD4`: Cute Charm and Unown.
- The previous analysis labelled `0x02066D90` and `0x02066DD4` as "starter-scene" fixed-PID callers. They are these generic helpers, used by every wild encounter.

Wild encounters (overlay 6, loaded at `0x022396A0`):

- `0x0223CA6C` is the wild-generation entry. In order: Magnet Pull / Static slot chance (`0x0223CED4`), slot roll (`0x0223C5AC` grass, `0x0223C648` surfing, `0x0223C694` fishing), level (`0x0223D27C` grass, `0x0223C7E8` others; Hustle / Pressure / Vital Spirit), the Intimidate / Keen Eye cancel roll (`0x0223CF78`) and the repel check (`0x0223D030`), then `0x0223C968`.
- `0x0223C968`: nature (Synchronize 50%, else `rand / 0xA3E`, `0x0223C78C`), then the PID loop and IVs via `CreateMonWithNature`, or the Cute Charm path.
- `0x0223D1BC`: after creation, the held-item roll and the Unown / Burmy form, then the Pokemon joins the battle party. These rolls follow the IVs in the game's own sequence.
- `0x0223C854`: the Poke Radar shiny path (`GenerateShinyPersonality`), separate from the above.
- `0x0223CBD4`, `0x0223CC24`, `0x0223CCDC`, `0x0223CD7C`: the other wild entry points (radar, swarms and similar, and two fixed setups), all ending in `0x0223C968`.

## CPU Harness

`tools/ds_cpu.py` runs the game's own code from any RNG state: ARM9 with its autoload sections and BSS, plus overlays 5 and 6, on Unicorn. The five Nitro SDK file calls are served from the ROM's own file table and the heap calls by a bump allocator, so base stats, EXP tables and names come through the game's own loaders.

`tools/check_harness.py` compares it with an independent model written from the decompilation. On 2,000 random states each, `CreateMon` (starter path), `CreateMonWithNature` and a full grass encounter through `0x0223CA6C` all match: slot, species, level, PID, IVs, OT ID and the RNG state after the IVs.

## Rebuild Plan

The current reroll hook calls `CreateBoxMon` again until it gets a shiny. That puts extra rolls in the middle of the game's sequence, the flaw the Gen 3 KiraPatch moved away from. The rebuild follows the KiraPatch design instead:

1. At the entry of the generation step (`0x0223CA6C` for wild encounters, the starter's `CreateMon` call for starters), read the RNG state.
2. Dry-run candidate states on a private copy: the game's own slot, level, ability and nature steps, then the PID loop, and check shininess against the trainer's ID.
3. Commit the first shiny candidate's state (or keep the original if none) and let the game's function run untouched.
4. Check the result and retry if it differs from the dry run.

Open questions before writing ARM code:

- candidate placement: Gen 4 boots from a date/time seed, so a committed state must stay a plausible number of rolls ahead of the current one
- the Poke Radar, swarms, honey trees, eggs, gifts and legendaries each need their own entry point

## Free Space For Hook Code

The `0x58`-byte cave at ARM9 `0xF5CBC` used by the 0.2.0 hook is suspect: it sits between data tables (small halfwords and code pointers), so its zeros are probably part of a table the game reads. The rebuild does not use it.

Nothing after overlay 6 is free either: overlays 19-51 load directly after it (`0x02252440` onwards) while the player is in the field.

Main RAM above the game's heaps is free:

- the main arena runs from `0x0225FFA0` (the end of the largest overlay) to `0x023E0000`
- at boot the game carves four heaps from the bottom of it (`0xD000 + 0x21000 + 0x1000 + 0x10D800` bytes, `game_init.c`), plus a few small tables, ending around `0x023A3000`
- nothing else takes memory from the main arena, so `0x023C8000`-`0x023E0000` (96 KB) is never handed out

New code gets there through the Nitro SDK's own boot mechanism: one more ARM9 autoload block (`src/kirapatch_ds/rom_layout.py`). The boot code (`crt0` `do_autoload`) copies each listed block to its destination before it clears BSS, so the block is in place on every boot and soft reset, with no loader code of our own. ARM9 grows by the block's size; the overlay table and the first overlay files move to free space at the end of the ROM.

Proof so far (`tools/build_space_test.py`): a test ROM fills the whole 96 KB with a pattern, and a hook on wild creation (`0x0223C968`) sets the level to 1 if the pattern is intact, 100 if not (first build used 77/1, but the first wild Pokemon is the starter-selection Starly, which can't be fled and must be beaten, so the intact marker has to be low). In the CPU harness: the block loads at `0x023C8000`, 200 wild encounters give the same Pokemon and RNG state as the clean ROM except the level (1), and a damaged pattern gives level 100. Byte for byte the test ROM differs from the clean dump only in the header, the two autoload-list words in the module parameters, the appended block, and four bytes of overlay 6.

melonDS, first build: the starter-selection Starly came out at level 77, so the block was loaded by the game's own boot code and the hook ran from it with the pattern intact at the first encounter. That battle can't be won at 77, hence the low marker.

melonDS, second build: the starter Starly and every later wild encounter came out at level 1, so the 96 KB stayed intact through the starter battle and ordinary field play. The space is proven; the rebuild's hooks go there.

Testing: all Diamond test ROMs are written to `.work/diamond_test.nds`, so melonDS keeps using the one save next to it (`.work/diamond_test.sav`, a game past the starter). A backup is in `.work/saves/`. Only tests of the starter itself need a new game.

## Wild Hook (rebuild)

Code: `src/kirapatch_ds/diamond_wild.py` (with `thumb_reloc.py`), test ROM `tools/build_wild_test.py`, check `tools/check_wild_hook.py`.

The hook replaces the 4 bytes after the push at the wild entry `0x0223CA6C` (`sub sp,#0x14; str r1,[sp,#0xc]`) with a `bl` into the free block. The entry's own push has already saved r4-r7 and lr, so the hook can use r4-r7 freely. When it is done it redoes the two replaced instructions and jumps to `0x0223CA72`: the real encounter runs at exactly the game's own stack depth.

Dry runs use the game's own code, copied into the block (`thumb_reloc.py` re-encodes every `bl`/`blx`; the copies keep their position modulo 4 so literal pools still work):

- `0x0223CA6C` (wild entry: Magnet Pull/Static, slot, level, Intimidate/Keen Eye, repel), its call to `0x0223C968` sent to the copy below
- `0x0223C968` (creation step: Cute Charm roll, Synchronize/nature via `0x0223C78C`), with `AllocMonZeroed` returning a placeholder, `ZeroMonData`/`SetMonData`/`Heap_Free` doing nothing, `0x0223D1BC` (add to battle) reporting success, and the two PID helpers sent to their copies
- `CreateMonWithNature` `0x02066D90` and `CreateMonWithGenderNatureLetter` `0x02066DD4`, with `CreateMon` replaced by a stand-in that records the personality value (stack argument 2)

So everything up to the personality value is the game's own instructions; only the steps after it (building the Pokemon, IVs, held item, the battle party) are skipped. Shininess uses the OT ID from the encounter parameters (`+0`), the one `SetMonData(mon, 7, params)` gives the Pokemon.

Search, as in the Gen 3 KiraPatch: attempt 0 is the game's own from `s0`. If it is shiny, or cancelled (repel, Intimidate, Keen Eye), `s0` is kept, so the hook never changes whether an encounter happens. Otherwise candidates sit at `(i * stride) mod window` past a start hashed from `s0` within the span; cancelled candidates don't count as attempts. The first shiny one is committed, else `s0`. The second Pokemon of a double battle (battler index 3) is left alone: the game makes it straight after the first, from where the first ended.

Rolls made before the entry (the step-encounter rolls in `0x0223C470`/`0x0223C584`, the roamer roll in `0x0223D0E8`) don't constrain the committed state. None of them leaves a trace in the Pokemon, and `0x0223BE70`, a forced-encounter path (likely Sweet Scent), reaches the same entry with no encounter-rate rolls at all. That is unlike the Gen 3 mass-outbreak roll, which decided the species.

Distance: Gen 4 seeds are date, hour and frame delay, so a valid-looking seed lies within a few hundred to a few thousand steps of almost any state. The commit distance (at most span + window, `0x1100000` at 1/16) therefore can't be traced to "too long after boot" the way Emerald's can. The span is still bounded.

Cost: about 4,500 instructions per dry run. At 1/16 (529 attempts) a full search is about 2.4 million instructions, tens of milliseconds on the DS, during the battle transition.

Not covered yet: the other wild entry points (`0x0223CBD4` Poke Radar and similar, `0x0223CC24` swarms/honey-type setups, `0x0223CCDC`, `0x0223CD7C`), starters, eggs, gifts, legendaries and roamers.

Harness results (`tools/check_wild_hook.py --odds 16 --count 40 --chain 400`): 933 encounters over 15 situations (grass, surfing, Old and Super Rod; Synchronize, Cute Charm, Magnet Pull, Static, Intimidate, Keen Eye, Hustle, Pressure and Vital Spirit leads; repel; egg lead; second Pokemon of a double battle; 400 back to back). All of them passed:

- every Pokemon was byte-identical to the unpatched game's from the committed state, with the same RNG state after
- the game's creation code ran exactly once per encounter
- the encounter was untouched whenever the game's own attempt was cancelled, and for the second Pokemon of a double battle
- every commit was a shiny on the modelled candidate sequence, at most `0x105148F` steps ahead

76 shinies came out of 893 searched encounters, against 55.8 ± 14.5 expected. To find out why, `tools/model_wild_search.py` models the search (grass, no lead ability) with numpy. The harness and the model agree on all 450 encounters checked one by one (half of them back to back), including which ones were shiny. The model's rate is on target: 1 in 16.1 at 1/16 (4,000 encounters), 1 in 63.8 at 1/64 (6,000), 1 in 3.99 at 1/4 (3,000). So the excess was chance across scenarios. The game's own Method J rate for the test trainer (TID 12345, SID 54321) is 1 in 8155 over 2^27 states, as expected.

Cute Charm: when it applies (2 in 3), the personality value is fixed by gender and nature (`GenPersonalityByGenderAndNature`), so for most trainers no candidate can be shiny. That is how the game behaves, and the hook doesn't change it.

melonDS, first wild-hook build (1/8): 4 shinies in about 30 encounters, 2 caught and saved, no crashes, and battles were smooth. But the game froze for 3-5 seconds before each battle. The cause: `GetMonBaseStat` (`0x02068678`) loads the species' base data from the cartridge on every call. The creation step asks it for the gender ratio once per candidate, about 1,100 file reads per encounter at 1/8. The harness serves files instantly, so it hid this.

Fix: the dry runs look base data up through a 64-entry cache in the block, which asks the game's own `GetMonBaseStat` on a miss. Base data never changes, so the cache can't go stale. The Magnet Pull/Static slot pick (`0x0223CED4` -> `0x0223CE44`) and the Cute Charm personality helper (`0x02066E74`) are copied as well, so their lookups go through the cache. File opens per encounter, in the harness: 1,113 before, now 25 (the unpatched game: 19; the difference is the cache filling). The full check gives the same results as before and passes.

melonDS, second wild-hook build (1/8, with the cache): shinies at encounters 12, 14, 15, 27 and 33 out of about 35 (4.4 expected). There was no freeze before battles any more, and battles played normally. Surfing and fishing are not yet tested on the emulator; the harness covers them.

Next for the wild hook: a PKHeX legality check of the caught shinies straight from the save (the Gen 3 headless checker needs a Gen 4 port), the emulator on surfing and fishing, then the other wild entry points.

## Legality Check (PKHeX)

`tools/pkhex_check_save.py` (port of the Gen 3 headless checker; `tools/pkhex_headless/Runner.cs`) loads a copy of a Gen 4 save with PKHeX.Core and runs its legality analysis on the party and every box, read-only. Runtime: PKHeX.Core 26.3.6.0 (the build pinned by the Gen 3 project, sha256 `71404b51...`), PowerShell 7.6 on .NET 10. Both live in the ignored `artifacts/`.

`.work/diamond_test.sav`, after the first wild-hook build: both shinies caught with the hook (Bidoof, Route 201, L2) are **legal** with no Fishy notes. PKHeX identifies them as Diamond grass encounters with a Method 1 PID/IV relation (its label for the PID-then-IVs pattern that Method J ends in). It also traces each back to a valid boot seed (date, hour, delay), at frame 565 and frame 37. That confirms that commit distances can't be told apart from ordinary play in Gen 4. The unpatched starter (Turtwig) is legal too.

melonDS, endgame Diamond save (a different trainer), 1/8 build: the user reports the shiny rate looked right while surfing and fishing. The two shinies caught are both **legal** with no notes at all:

- Pelipper L36, surfing
- Octillery L55, Super Rod

PKHeX traces them to valid boot seeds at frames 22 and 390. They are the only Pokemon in the save met on the test date. The save's other 467 Pokemon are older imports (2009-2019, mostly other trainers), some of them edited, so its non-legal entries have nothing to do with the hook. The checker now also reports met date, ball and whether the Pokemon is the save owner's, to tell new catches from old ones.

Surfing and fishing are now confirmed on the emulator as well as on the harness. Lead abilities (Keen Eye, Synchronize and the rest) are covered by the harness only so far.

## Other Wild Entry Points (rebuild)

Every wild Pokemon goes through `0x0223C968`, reached from five entries. The hook now covers all of them, each with its own small stub and one shared search:

| Entry | What | Rolls before creation | State it changes (skipped in dry runs) |
|---|---|---|---|
| `0x0223CA6C` | grass, surfing, fishing; swarms only change its table (`0x0223B9A8` etc.) | Magnet Pull/Static, slot, level, Intimidate/Keen Eye | none |
| `0x0223CC24` | Poke Radar shaking grass (called from `0x0223C31C`) | Magnet Pull/Static, slot | radar chain: `sub_0205E080`, `sub_0205E480`, `sub_0205DD40` |
| `0x0223CBD4` | Poke Radar chain encounter; with r3 != 0 (shiny patch) it calls the radar's own shiny code `0x0223C854` | none | none |
| `0x0223CCDC` | honey tree (`SetupAndStartHoneyTreeBattle`) | level 5-15, Hustle/Pressure/Vital Spirit | `ov05_021F522C` (tree used up) |
| `0x0223CD7C` | scripted wild battles (`SetupAndStartWildBattle`, `SetupAndStartFirstBattle`): legendaries, story Pokemon, the first Starly | none | none |

- Radar shiny patches (`0x0223CBD4` with r3 != 0) are left to the game: the hook hands straight over.
- A static call-graph walk over the decomp (assembly and C) finds no path to `LCRandom` from any of the skipped helpers. Positive controls, `0x0223C968` and `0x0223D1BC`, do reach it. The harness also confirms the real updates run exactly as often as in the unpatched game.
- PKHeX 26.3.6 marks every Diamond/Pearl static encounter `Shiny.Random` (no shiny locks in DP), so scripted battles may take the odds. Event-only Pokemon (Darkrai, Shaymin, Arceus) aren't reachable in Diamond.

Hook layout: each entry's stub sets up a common frame (dry-run stack arguments, s0, budget, its dry-run copy, its own tail), then branches to the shared search. Each tail pops r0-r3 plus a free pushed register (the return address), redoes the entry's two replaced instructions and jumps back. The OT ID is now recorded by a `SetMonData(mon, 7, ...)` stand-in, the exact value the game gives the Pokemon, instead of being read from one entry's arguments. Block use: about 3.8 KB of the 96 KB.

Harness (`tools/check_wild_entries.py`, with the save/party/trainer-ID/honey-species lookups stood in):

- 12 scenarios × 40 encounters at 1/16: radar new chain, continuing, breaking, Synchronize; radar chain encounter and Cute Charm; radar shiny patch; honey tree and Hustle; scripted Dialga, Azelf with Synchronize, the first Starly. All passed: byte-identical to the unpatched game from the committed state, real creation exactly once, radar/honey updates identical, shiny patches untouched (40 of 40 shiny from the game's own code).
- 8,000 scripted Starly encounters: 515 shinies, against 500 ± 43 expected. The earlier high counts (76/893 wild, 38/440 entries) were chance across small samples.
- `tools/check_wild_hook.py` (grass, surfing, fishing) still passes with the generic hook.

melonDS, endgame save, multi-entry build (1/8): a shiny Sentret came at the second Poke Radar chain encounter, with no freezes or glitches. PKHeX: **legal**, no notes. It is listed as a Diamond grass encounter (PKHeX files radar encounters under grass) and traces to a valid boot seed at frame 303. That confirms the per-entry stub, shared search and tail design on the emulator, through an entry other than `0x0223CA6C`. Honey trees and scripted battles use the same mechanism with different copied functions and are checked on the harness only; the save has no ready honey tree or uncaught legendary.

## Gift Pokemon and Starters (rebuild)

Starters and every other gift Pokemon (Eevee, fossils) come from `GiveMon` (`0x0204A048`, ARM9; only caller: script command `0x96`, `ScrCmd_GiveMon`). It calls `CreateMon(mon, species, level, 32, 0, 0, OT_ID_PLAYER_ID, 0)`: a random personality, which is `CreateBoxMon`'s first two rolls (low half first), then the IVs. `sub_0206A014` stamps the ball, met data and the player's trainer ID. Then `Party_AddMon` (`0x0206B900`) and `sub_0202C144` (Pokedex record). None of these reach `LCRandom` (call-graph walk). PKHeX lists every DP gift as `Shiny.Random`.

The hook treats `GiveMon` as a sixth entry. Its stub is patched into the ARM9 code itself: inserting the autoload block doesn't move code, so ARM9 addresses keep their ROM offsets. The dry-run copy of `GiveMon` has these stand-ins:

- `AllocMonZeroed`: returns the placeholder
- `CreateMon`: makes `CreateBoxMon`'s two personality rolls and records the result
- `sub_0206A014`: records `PlayerProfile_GetTrainerID(profile)`, the ID the game stamps
- `SetMonData`: nothing (held item)
- `Party_AddMon`: reports "not added", so the Pokedex record is skipped too
- `Heap_Free`: nothing

Harness (`check_wild_entries.py`, gift scenarios: Turtwig, Piplup, Eevee, Cranidos), 40 each at 1/16: all byte-identical to the unpatched game from the committed state. Real `CreateMon` ran once, and the Pokedex record and trainer stamp ran once. The harness stands in for the trainer stamp in both runs, because its name copy needs a real profile string. The trainer ID the hook uses is therefore proven on the emulator and in PKHeX, not on the harness. Cost: about 250,000 instructions per gift at 1/8 and 1 million at 1/2.

Starter test ROM: `.work/diamond_starter_test.nds` at 1/2, a separate name so a new game doesn't touch the endgame save.

melonDS, new game on the 1/2 starter build: shiny starters on 4-5 attempts, plus several shiny wild Pokemon. A 1-2 second freeze before the first Starly battle: that is the scripted entry's full search at 1/2 (5,678 attempts, about 26 million instructions), as predicted. The saved shiny Piplup is **legal** in PKHeX with no notes (a static gift with a Method 1 PID/IV relation), tracing to a valid boot seed at frame 138. That confirms the trainer ID the gift hook checks against.

Performance at very high odds is the open problem for 1.0: about 4,500 instructions per wild dry run, so 1/2 means seconds of search. 1/8 has been smooth.

## Eggs (map, from the pret decompilation)

Two separate mechanisms.

### Gift eggs (scripted)

- `ScrCmd_GiveEgg` (script command `0x97`) calls `ov05_SetEggStats` (`0x021ECF14`, overlay 5). That calls `CreateMon(mon, species, 1, 32, 0, 0, 0, 0)`: a random personality from the normal RNG (`CreateBoxMon`'s first two rolls, low half first), then IVs. The same shape as `GiveMon`. These are Riolu (Riley) and Happiny (the hiker); PKHeX lists both `Shiny.Random`.
- `GiveEgg` (`script_pokemon_util.c`) also goes through `ov05_SetEggStats`, but its only caller (`scrcmd_12.s`) passes species `0x1EA` = 490, the Manaphy egg from Pokemon Ranger. It has its own shiny rules, so the hook must leave species 490 alone.

### Daycare eggs

1. `ov05_021ED378(daycare, party, fieldSystem)` (from `ov05_021D8F38`, every step) counts steps. At 255 steps with two Pokemon and no egg pending, it makes a compatibility roll: `LCRandom() * 100 / 0xFFFF < compatibility`. On success it calls `ov05_021EC944(daycare)`.
2. `ov05_021EC944` makes the egg's personality from the **Mersenne Twister**, not the LCRNG:
   - no Everstone (`ov05_021EC8A8` < 0): `pid = MTRandom()`
   - Everstone: `MTRandom()` until `pid % 25` equals that parent's nature and `pid != 0`, at most 2,401 draws

   Then `Save_Daycare_SetEggPID`. Declining the egg clears it (`ov05_021ECD64`); a new one is made at a later 255-step check.
3. When the egg is collected, `ov05_Daycare_GiveEggToPlayer` (`0x021ED0CC`) calls `ov05_Daycare_CreateEgg` (`0x021ED00C`). That reads the stored PID, and if `Save_Daycare_MasudaCheck` (different languages) and it isn't shiny for the player's OT ID, it re-derives it with `PRandom(pid) = pid * 1812433253 + 1` up to 4 times until it is. Then `CreateMon` with that fixed PID; IVs and inheritance come from the LCRNG. The OT ID is the player's (`PlayerProfile_GetTrainerID`).

Mersenne Twister (`math_util.c`): `MTRandom` `0x0201BA60`, state `sMTRNG_State` at `0x021C4D4C` (624 words, right after the LCRNG state `0x021C4D48`), index `sMTRNG_Cycles` at `0x02105BA8`, XOR table `0x02105BAC`. At boot `InitializeMainRNG` seeds it with the same date/time/delay value as the LCRNG. Besides eggs, it is drawn by many overlay 5 field functions (`ov05_021DD9BC` ... `ov05_021E083C`, dozens of call sites) and by `sub_0202A92C`, `sub_02061798` and `sub_0206252C`. So its position when an egg appears varies with ordinary play, just as the LCRNG's does.

PKHeX has no PID/IV correlation for Gen 4 daycare eggs (`PIDIV: None`), so legality there rests on the PID being a real MT output processed by the game's own code. That is what the hook keeps.

### Plan

- **Gift eggs:** hook `ov05_SetEggStats` like `GiveMon`, with a dry-run copy whose `CreateMon` stand-in makes the two personality rolls and whose trainer stamp records `PlayerProfile_GetTrainerID`. Skip species 490. Overlay 5 code (resident in the field, which is when scripts run).
- **Daycare eggs:** hook `ov05_021EC944`. The dry runs advance the MT instead of the LCRNG:
  - snapshot the MT (624 words + index, about 2.5 KB) in the free block
  - for each candidate, run a copy of `ov05_021EC944` with `Save_Daycare_SetEggPID` replaced by a recorder (the Everstone loop runs as the game runs it)
  - apply the game's own Masuda step (`Save_Daycare_MasudaCheck`, `CalcShininessByOtIdAndPersonality`, `PRandom`) to the recorded PID, and check shininess against the player's trainer ID. It comes from the save through the field system that `ov05_021ED378` received (`[r4+0xC]` in `ov05_021D8F38`), or from the global `sSaveDataPtr` (`save.c`).
  - restore the snapshot, move to the next candidate
  - commit by restoring the snapshot and drawing up to the chosen candidate, then let the real `ov05_021EC944` run untouched
- **Candidate placement:** the MT can't jump ahead cheaply, so candidates are reached by drawing. Use a window at a position hashed from the current MT output (as with the LCRNG, so a failed search isn't repeated on the next egg), and spread candidates by a stride. With an Everstone, neighbouring candidates often end on the same PID. A stride well above the Everstone loop's usual length (about 25 draws) keeps attempts independent, or attempts can be counted only when the result differs from the previous one.
- **Cost:** an MT draw is about 50 instructions on average, including the occasional full twist. Fine at 1/8. The Everstone loop and the snapshot copies dominate; measure them.
- **Harness:** the MT and overlay 5 copies need the same check as the other entries: byte-identical eggs from the committed MT state, real `SetEggPID` exactly once, Masuda and Everstone cases.

### Implementation

- **Gift eggs:** entry `gift_egg` at `ov05_SetEggStats`.
  - That function pushes r0-r3 before pushing lr, so the hook goes 4 bytes in, after the second push. Entries now carry a hook offset, and overlays 5 and 6 are both supported.
  - Dry-run copy stand-ins: `CreateMon` rolls and records the personality, `sub_0208089C` (trainer stamp) records `PlayerProfile_GetTrainerID`, `GetSpeciesName` and `PlayerProfile_GetPlayerName_NewString` return the placeholder, `String_Delete` does nothing.
  - Species 490 (Manaphy) goes straight to the game's own code.
- **Daycare eggs:** entry `daycare` at `ov05_021EC944`, with its own search over the MT (`_emit_daycare_search`).
  - Inputs: the player's trainer ID via `sub_020225F8` (save) and `Save_PlayerData_GetProfile`, and the Masuda flag from the game's `Save_Daycare_MasudaCheck`.
  - Snapshot: the MT (624 words + index) is saved in the block.
  - Candidates are taken back to back: each dry run of the copied `ov05_021EC944` starts where the previous one stopped (a counting stand-in for `MTRandom` tracks the draws), so every candidate is a different personality, with or without an Everstone.
  - Each result goes through the game's own Masuda step (`PRandom`, `CalcShininessByOtIdAndPersonality`).
  - **Shiny found:** restore the snapshot and draw up to that candidate. **None:** the MT stays where the search ended. That is a later state the game reaches anyway, and the next egg never searches the same draws again (the inspection-paradox fix, without a hash).
- **Found while checking:** the Everstone passes the nature only half the time, decided by an **LCRNG** roll inside `ov05_021EC8A8`.
  - The first version made that roll in every dry run, so the search moved the LCRNG.
  - The search now saves the LCRNG, puts it back before every dry run (each candidate sees the real run's roll) and before handing over. The check confirms the LCRNG is untouched.
- **Cost:** each dry run read the parents (gender, species, held item, nature), and every read decrypts the Pokemon: about 19 million instructions per search at 1/8.
  - The parent check `ov05_021EC8A8` is now copied too. Its `GetBoxMonData` / `GetBoxMonGender` calls, and the one in `ov05_021EC944`, go through a 16-entry per-search cache that asks the game's own functions on a miss.
  - Result at 1/8: 0.48 million instructions without an Everstone, 5.5 million with one (the nature loop itself, about 25 draws per candidate).
  - At 1/2 with an Everstone it is far over budget: part of the 1.0 speed work.

Harness (`tools/check_eggs.py`; the Python MT is first checked against the game's `MTRandom` over 1,300 draws):
- gift eggs: Riolu, Happiny, and Manaphy (left alone)
- daycare: plain, Everstone, Masuda, Masuda + Everstone

Each egg must be byte-identical (gift) or store the identical personality and MT state (daycare) when the unpatched code runs from the committed state. The real creation/store must run once, the committed MT state must be reachable from the start by ordinary draws, and the LCRNG must be untouched.

Results: `check_eggs.py --odds 16 --count 40` passes (280 eggs). Gift eggs: 5 shiny of 80, Manaphy untouched. Daycare at 1/16: 0 of 80 without Masuda, which looked low. At 1/4 the same cases give 6/16 and 2/16, and a Python model of the daycare search over 3,000 back-to-back eggs, on the game-matched MT, gives 1 in 17.3 against 1 in 16: chance. Masuda cases come out higher than the chosen odds (23 of 80 at 1/16) because the game's own Masuda bonus stacks on the search. That is deliberate, so Masuda still helps. All other entry checks, the wild check and the unit tests still pass.

melonDS, endgame save, 1/8 build: parents were a Japanese Ditto holding an Everstone and a Blaziken, so both the Masuda step and the Everstone path were exercised. 4 Torchic eggs collected: **3 shiny, all 4 legal** in PKHeX with no notes. Per egg, about 49% is expected here (1/8 search plus the Masuda bonus). The save's other eggs (Dratini, Squirtle, Munchlax) are older and legal too.

## Speed (1.0 work)

Profile of a wild dry run at 1/16 (5,439 dry runs, `.work/profile_search.py`): 4,275 instructions each, **62% in `_u32_div_f`** (`0x020EBE8C`). That's `GetNatureFromPersonality` = `pid % 25`, about 25 times per dry run in the PID loop; Thumb on the ARM9 has no multiply-high, so the game uses software division. Another 15% was `LCRandom`.

Two ARM-mode stand-ins, entered from Thumb through `bx pc` veneers (`_emit_fast_math`):

- `fast_nature`: `pid % 25` as `pid - 25 * ((pid * 0x51EB851F) >> 35)` (`umull`). This is exact for every 32-bit value: with m = ceil(2^35 / 25), the error term 25m - 2^35 = 7 and 7 * 2^32 < 2^35. Used in place of `GetNatureFromPersonality` in the daycare dry run (the Everstone loop).
- `fast_create_with_nature`: `CreateMonWithNature`'s loop (two LCG steps, low half first, until `pid % 25` is the nature), leaving the RNG after the last roll and recording the personality. Used in place of the copied `CreateMonWithNature` in `0x0223C968`'s dry-run copy. About 12 instructions per loop iteration instead of about 150.

Why this is safe: the dry runs only choose which state to commit. The Pokemon is always made by the untouched game code from that state, and the harness checks it byte for byte. A wrong stand-in could only cost odds (a predicted shiny that isn't); it can't make an illegal Pokemon. All checks pass unchanged, including "every commit is shiny".

Result: 956 instructions per wild dry run (4.5x). Of that, about 145 is the real encounter's own data encryption, amortised; about 310 is the fast loop, about 105 the game's `_s32_div_f` in the slot and nature rolls, and about 100 the search's bookkeeping. Worst wild encounter at 1/16: 2.4M -> 0.51M instructions.

The real DS is slower than the earlier "2 cycles per instruction" guess. The user's 1/2 test (17-24M instructions) paused 1-2 s, so roughly 12-17M instructions per second. Estimates now: 1/8 well under 0.1 s; 1/2 about 0.3 s; 1/1 about 0.5 s on average with a long tail.

Idea for 1/1 ("shiny first"): whether a PID pair is shiny is a cheap test on two consecutive LCRNG outputs (about 6 ARM instructions per position). Scan forward from a hashed start for shiny pairs; for each, dry-run the game's code from the starting points that could lead to it (up to ~128 back: prefix rolls plus the nature loop) and commit the first verified shiny. Whether to look at all is a probability (a coin from a hash of s0), so odds become q with P = q + (1 - q) * p. Expected cost about 0.1-0.2M instructions at any odds. Open questions: slot and level distribution of the chosen shinies (gap weighting), measured on the harness against vanilla.

melonDS, endgame save, 1/2 build with the fast math: the user reports **no pause** before wild battles any more (before: 1-2 s). At 1/2 the work is about 3.9M instructions on average, at most 5.4M. Next measurement: 1/1, about 7.8M on average, with a tail (13% of encounters over 15M, 2% over 31M, worst 63M).

melonDS, endgame save, 1/1 build: **no pauses** in wild battles (the user's test). So with the fast math, 1/1 to 1/8192 is pause-free for wild Pokemon, and the "shiny first" redesign isn't needed for 1.0.

Daycare at 1/1 (harness, 12 eggs each): without an Everstone the median is 2.4M instructions (max 14M); with one, median 5.9M and max 61M. That tail is inherent. When the Everstone applies, a shiny egg also needs the matching nature, so the MT must be drawn about 25x more (about 200k draws on average at 1/1). Possible trim: an ARM-mode Mersenne Twister and nature loop for the dry runs (about 75 -> 20-25 instructions per draw).

## Pearl (EU) Rev 5

Pearl's code is Diamond's, partly at other addresses. `src/kirapatch_ds/symbol_map.py` matches each function by its bytes, ignoring only what changes when code moves: `bl`/`blx` offsets, and literal-pool words pointing into the moved file. Each match must be unique.

- Overlay 6 (wild): every hooked or copied function sits **12 bytes later** (`0x0223C854`-`0x0223D21C` checked: wild entry, radar, honey, scripted, creation step, radar shiny, slot pick, Magnet Pull/Static, add to battle).
- Overlay 5 (daycare, gift eggs, honey tree) and the ARM9 code: same addresses (38 ARM9 functions the hook and harness use, checked one by one).
- Data: most pointers in ARM9's literal pools are equal. The Mersenne Twister's index moved from `0x02105BA8` to `0x02105BB0` (its XOR table from `0x02105BAC` to `0x02105BB4`). The RNG state (`0x021C4D48`), the MT state (`0x021C4D4C`), the save pointer (`0x021C59C8`) and the RTC work (`0x021C4808`) are unchanged. Read from each game's own `LCRandom`, `MTRandom`, `sub_020225F8` and `GF_RTC_CopyDate` literals.
- Overlay sizes and load addresses are identical; ARM9 is the same size (`0x107724`).

`diamond_wild.py` now has a `Game` profile per dump (`DIAMOND_EU_REV5`, `PEARL_EU_REV5`): Diamond's addresses, plus the moved ranges and the MT index. `patch_wild` picks the profile by SHA-1. The harness has `PEARL_EU_REV5` symbols too, and every check tool takes `--game diamond|pearl`.

Pearl harness results, all passing at 1/16 with the same counts as Diamond:
- `check_wild_hook.py --game pearl`: 15 situations × 20 plus 100 back to back
- `check_wild_entries.py --game pearl`: radar, honey, scripted, gifts, 15 each
- `check_eggs.py --game pearl`: gift eggs, Manaphy, and daycare with and without Everstone and Masuda, 20 each

The results match Diamond's exactly, as expected: the same code, from the same seeds. Pearl test ROM: `.work/pearl_test.nds` (1/8).

## Platinum (EU)

Map: pret `pokeplatinum` (US decomp, C sources with readable names), sparse-cloned to the scratchpad. The EU dump has its own addresses, so everything is found in the binary itself. `tools/map_game.py platinum` derives the full profile (67 addresses) from Diamond and refuses to finish if anything is unmapped or mapped two ways:

1. **Same instructions** (`symbol_map.signature`, masking call offsets and in-RAM pointers), unique in the target: the wild entry (`TryGenerateWildMon`), radar chain (`CreateWildMon_FromRadarKeepChain`), honey (`CreateWildMon_HoneyTree`), scripted (`CreateWildMon_Scripted`), creation (`CreateWildMon`), radar shiny, the Magnet Pull/Static helpers, nature, grass slot, encounter params, `GiveMon`, the daycare egg PID and parent check, the PID helpers, `GetMonBaseStat`, shininess, `GetBoxMonData`, `PRandom`, daycare init. Plus, by their first 0x28 bytes, `Heap_Alloc`, `Heap_AllocAtEnd`, `FS_SeekFile` and `CreateBoxMon`.
2. **Calls and pointers of matched pairs**: the n-th call and n-th RAM pointer correspond. This gives `LCRNG_Next`, `MTRNG_Next`, `CreateMon`, add-to-battle, `Heap_Free`, the honey-tree helpers, the egg-PID store and more. The file functions that changed between SDK builds come through two Diamond file loaders that call all five (`0x02006670`, `0x02069558`).
3. **Anchors**, each documented in the tool:
   - `CreateWildMon_FromRadarNoChain` `0x02241F7C`: same size as Diamond's, one instruction differs (it now uses the slot's maximum level). Found as the second call of the radar grass caller.
   - `Egg_CreateEgg` `0x021E6CF0`: called between `Pokemon_Init` and `Party_AddPokemon` by both `ScrCmd_GiveEgg` and `GiveEgg`.
   - `SaveData_Ptr` `0x020245A4`: of two identical accessors, the one in `savedata.c`'s link-order range.
   - Masuda check `0x02026280`.
   - The radar chain helpers `SetRadarMon` / `RadarChain_Increment` / `RadarChain_Clear`.
   - The egg helpers: species name, `String_Free`, `TrainerInfo_*`, `UpdateMonStatusAndTrainerInfo`.
   - The Pokedex record, `SetMTRNGSeed`.
   - Data, from the game's own `LCRNG_Next` / `MTRNG_Next`. Platinum's `LCRNG_Next` loads the pointer `0x021BFB10` and keeps the state at `[ptr, #4]`, so the **RNG state is `0x021BFB14`**. I first read the pointer as the state. The harness caught it at once: the unpatched game gave a different Pokemon each run while the bench's "RNG after" never moved. MT state `0x021BFB18` (right after it, as in Diamond), MT index `0x02100834`.

Safety review of what the dry runs skip in Platinum (decomp call graph, with the `LCRNG_RandMod` macro counted as a roll): `SetRadarMon`, `RadarChain_Increment` (including `TryReplaceLowestChainRecord`), `RadarChain_Clear`, `HoneyTree_Unslather`, `HoneyTree_GetSpecies` and `UpdateMonStatusAndTrainerInfo` never reach `LCRNG_Next`, `LCRNG_RandMod` or `MTRNG_Next`. The positive controls `CreateWildMon` and `Egg_CreateEgg` do. `Egg_CreateEgg` is Diamond's `ov05_SetEggStats` call for call.

Layout:
- Overlay 5 loads at `0x021D0D80`, overlay 6 at `0x0223E140` (size `0xB800`).
- ARM9 is uncompressed (`0x1023F8` bytes) with the same two autoload blocks, so the hook's autoload block works unchanged.
- Every entry's prologue is byte-identical to Diamond's.
- Heaps: `0xD200 + 0x20E00 + 0x10 + 0x10D800` (decomp `include/constants/heap.h`), carved from the arena after the overlays (which end by `0x02270BC0`). They end by `0x023AD4D0`, so the hook block (`0x023C8000`-`0x023E0000`) is clear by about 107 KB. Diamond's margin is about 170 KB. To be confirmed on the emulator.

`diamond_wild.py` has the profile `PLATINUM_EU` (explicit address table plus overlay addresses). The harness symbols come from the same table (`ds_cpu.SYMBOLS['platinum']`), and the check tools take `--game platinum`.

Platinum harness results, all passing at 1/16:
- `check_wild_hook.py --game platinum`: 15 situations × 20 plus 100 back to back
- `check_wild_entries.py --game platinum`: radar (shiny patches untouched, 15/15), honey, scripted, starters, gifts, 15 each
- `check_eggs.py --game platinum`: gift eggs, Manaphy untouched, daycare with and without Everstone and Masuda, 20 each. Platinum's own `MTRNG_Next` matches the Python model over 1,300 draws, which confirms the MT state address.

A first run crashed inside the bench on three addresses only the tools use (`SetMTRNGSeed`, the honey species lookup, the Pokedex record). `map_game.py` now requires those too. Diamond and Pearl re-checked with the updated tools: all pass. Test ROM: `.work/platinum_test.nds` (1/8).

melonDS, new games at 1/2 (the 1/8 runs were too few resets to judge):
- **Pearl** (3 starter resets): 1 shiny Chimchar (starter), 1 shiny Starly (first battle). The user also reported freezes; measuring.
- **Platinum** (8 starter resets): 2 shiny Piplup starters; 0 shiny "first battle" Pokemon, which is correct. Platinum's first battle is the **rival trainer battle** (`Encounter_NewVsFirstBattle`: `BATTLE_TYPE_TRAINER`, `Trainer_Encounter`), not a wild Starly as in Diamond/Pearl. Trainer Pokemon get their personality from trainer data and are never shiny, in the normal game too.
- **Platinum wild** afterwards: 4 shiny of 6 encounters (3 Starly, 1 Bidoof).

**Freeze in Pearl at 1/2, explained and fixed (all games).** The scripted entry (first-battle Starly, legendaries) cost about **48.8M instructions per encounter at 1/2** (worst 64M), against about 5M for wild. 92% of each scripted dry run (12,000 instructions) was the lead Pokemon's decryption and checksum. Each dry run rebuilt the encounter parameters (`0x0223D2DC`, Platinum's `InitEncounterFieldParams`), which reads the lead's egg flag and ability through `GetMonData`, and each read decrypts the Pokemon. The honey-tree entry calls the same builder.

Fix: the builder is copied for the dry runs (`encounter_params`), with `GetMonData` sent through the same per-search read cache as the daycare parents (`stub_mon_data`; the cache is now cleared at the start of every search, not only daycare ones). The lead can't change during one search. Result at 1/2: scripted median 2.2M (max 3.8M), honey median 3.5M (max 4.4M).

While extending Pearl's moved range to cover the builder, its end bound (`0x0223D354`) was first left exclusive, so Pearl's copy of the builder came out 12 bytes short. The harness crashed on it at once. `tests/test_game_profiles.py` now checks that every copied function keeps its size in every game.

melonDS, 1/2 builds with the cached lead data: **Pearl**, several starter resets with no freeze before the first battle any more. **Platinum**, 7 shiny of 10 wild encounters. Pearl and Platinum are confirmed on the emulator: starters, Pearl's first-battle Starly, and Platinum's wild Pokemon. No PKHeX check on Pearl/Platinum Pokemon yet (none caught; the user will edit saves for later tests).
