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

## ROM Layout Note

For this exact ROM, ARM9 ends at `0x107724` and the next ROM section starts at `0x10B800`.

That leaves a post-ARM9 ROM gap of `0xDC` bytes before the overlay table, which is enough for a compact Thumb hook payload if I keep the injected logic small.

## Experimental Patch Status

I now have a Python patch path that can:

- validate the exact Diamond EU Rev 5 fingerprint
- redirect the `0x66AF4` callsite into a compact ARM9 hook
- write the hook into the post-ARM9 gap
- grow the ARM9 size field in the DS header
- recompute and write the DS header CRC16

This is currently experimental and only intended for active testing.

## Development Test Odds

For active hook development, I am treating these as practical manual test rates:

- `1/16`
- `1/64`

I am not treating `1/4096` as a reasonable manual validation target while the hook is still being stabilized.

## Current Runtime Status

What is confirmed:

- analysis and profile detection are working
- the exact helper addresses above are stable for this ROM revision
- the patch pipeline produces internally consistent ROM bytes
- the patched ROM header CRC and ARM9 size update correctly

What is not confirmed yet:

- clean starter generation on the latest experimental build in MelonDS
- broader encounter-path coverage beyond the currently hooked create-mon entry point
- whether this exact hook path covers every shiny-relevant generation context I will eventually care about

## Test Notes So Far

Observed during emulator testing:

- the first experimental starter hook froze after starter selection in MelonDS
- the first cause was a hook-local stack frame colliding with the original create-mon stack usage
- I replaced that with a smaller hook that reuses the wrapper's existing stack slots and branches back to the fixed resume address
- the latest rewritten hook still needs emulator retesting
