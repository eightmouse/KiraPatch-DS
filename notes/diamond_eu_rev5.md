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

## Current Runtime Status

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
