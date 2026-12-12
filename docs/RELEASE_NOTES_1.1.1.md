# KiraPatch DS 1.1.1

**Small fixes and a second emulator.**

## What's new

- **Already-patched ROMs are recognised.** Load a ROM KiraPatch DS made and the app says so, with its odds and switches ("Already patched by KiraPatch DS 1.1.1: 1 in 64, for wild Pokemon, eggs"), and won't patch it twice. To change the odds, load your original dump. Patches from earlier versions are recognised too, just without the details. The command line refuses them the same way.
- **How to add it.** Dumps are added by whoever has them, in a fork or a pull request, so the "Ask for support" button is now a **How to add it** link to [CONTRIBUTING.md](../CONTRIBUTING.md). The app still shows the dump's language, version and game code.
- **The README's GIF no longer flickers.** The recording was replaying the page's own animations from slightly wrong starting points (a button flashed pale as the cursor reached it, and cards blinked as it passed), and the colour mapping was a shade off. Both are fixed.
- **Ko-fi link** in the README, and notes on running the app on Linux and macOS (from source; only Windows is tested).
- **Bug reports** name the system they come from, not always Windows.

## How it was checked

- **DeSmuME:** patched Platinum and HeartGold boot and run in DeSmuME 0.9.13, a second emulator independent of melonDS.
- **Test bench:** unchanged patch code; the only addition is a 32-byte signature at the end of the hook's block, which is copied to memory but never run. Spot-checked on the bench for both game families.
- **Tests:** the signature records the odds, switches and game, and other ROMs are never mistaken for patched ones.
