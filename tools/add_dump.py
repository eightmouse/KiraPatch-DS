#!/usr/bin/env python3
"""Can KiraPatch DS support this dump, and what does it take? For contributors.

    python tools/add_dump.py "<rom.nds>"

It reads the dump and answers with one of these, most to least ready:

1. **Supported:** its checksum is one KiraPatch DS knows.
2. **Same program:** its program (the ARM9 binary and every overlay) is byte for byte a checked
   dump's. The app and the patcher already accept it, under its own checksum. To list it by name,
   add the `twin(...)` line it prints to `src/kirapatch_ds/diamond_wild.py` (and to GAMES), then run
   the checks it prints.
3. **Same patch code:** the ARM9 and the overlays the patch and the checks use are a checked dump's,
   but other code differs (Platinum's US and European dumps differ in overlay 94, the intro). Add the
   printed `twin(...)` line, run the checks, and boot a patched copy in an emulator before sending it.
4. **Different code:** a new profile is needed. For Diamond, Pearl and Platinum, the address mapping
   from Diamond is tried and its gaps are listed (tools/map_game.py explains anchors); HeartGold and
   SoulSilver profiles are written by hand (notes/heartgold_soulsilver.md).

Nothing is written; the dump is only read.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from kirapatch_ds import diamond_wild as dw  # noqa: E402
from kirapatch_ds.rom_layout import RomImage  # noqa: E402

SERIES = {"ADA": "diamond", "APA": "pearl", "CPU": "platinum", "IPK": "heartgold", "IPG": "soulsilver"}
# The overlays the patch and the checks use, per base profile (the hook's, and the bench's: overlay 24
# is the Bug-Catching Contest's).
PATCH_OVERLAYS = {"diamond": (5, 6), "pearl": (5, 6), "platinum": (5, 6), "heartgold": (2, 24), "soulsilver": (2, 24)}
# sha1 of the ARM9 binary and those overlays, decompressed, for every checked dump.
PATCH_CODE = {
    "164e712671b5ec92da2491a9a23f461a13cd86ef": "diamond",
    "e88d4e38cad6bce6e7e833551fd10f41b6badfc8": "pearl",
    "e1a43ddd44079179c9d7dff5df4fbd0757d2f243": "platinum",
    "6afa1e8aa4085d1600d317f6ceebe707c68b098b": "heartgold",
    "addd1bc93a521f02430c10e7192e25bc40bdc806": "soulsilver",
}
CHECKS = {"diamond": ("check_wild_hook", "check_wild_entries", "check_eggs"),
          "heartgold": ("check_hgss", "check_eggs")}


def patch_code_fingerprint(image: RomImage, base: str) -> str:
    digest = hashlib.sha1(image.arm9_code)
    for overlay in PATCH_OVERLAYS[base]:
        digest.update(image.overlay_code(overlay)[1])
    return digest.hexdigest()


def suggest(base: str, data: bytes, sha1: str) -> None:
    code, version = data[0x0C:0x10].decode("ascii", "replace"), data[0x1E]
    game = dw.GAMES_BY_KEY[base]
    series = game.name.split(" (")[0]
    language = dw.LANGUAGES.get(code[3:], f"code {code}")
    key = f"{base}-{code.lower()}-v{version}"
    var = key.upper().replace("-", "_")
    const = next(name for name, value in vars(dw).items() if value is game and name.isupper())
    print("\nAdd to src/kirapatch_ds/diamond_wild.py, next to the US twins (and to GAMES):\n")
    print(f'{var} = twin({const}, "{key}", "{series} ({language}, version {version})",\n'
          f'{" " * (len(var) + 8)}"{sha1}")')
    family = "heartgold" if game.entries is not None else "diamond"
    print("\nThen check it on the bench (each must end with PASS), at 1 in 16 and 1 in 2:\n")
    for odds in (16, 2):
        for tool in CHECKS[family]:
            print(f"python tools/{tool}.py --game {key} --odds {odds}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("rom", type=Path)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    sha1 = hashlib.sha1(data).hexdigest()
    code, version = data[0x0C:0x10].decode("ascii", "replace"), data[0x1E]
    print(f"{args.rom.name}\n  game code {code}, version {version}\n  SHA-1 {sha1}")

    if sha1 in dw.GAMES:
        print(f"\n1. Supported: {dw.GAMES[sha1].name}. Nothing to do.")
        return 0
    base = SERIES.get(code[:3])
    if base is None:
        print("\nNot one of the five games KiraPatch DS covers (Diamond, Pearl, Platinum, HeartGold, SoulSilver).")
        return 1
    image = RomImage(data)
    program = dw.PROGRAMS.get(dw.program_fingerprint(data))
    if program is not None:
        print(f"\n2. Same program as {dw.GAMES_BY_KEY[program].name}, byte for byte.\n"
              "   The app and the patcher already accept this dump. To list it by name:")
        suggest(program, data, sha1)
        return 0
    twin_of = PATCH_CODE.get(patch_code_fingerprint(image, base))
    if twin_of is not None:
        print(f"\n3. Same patch code as {dw.GAMES_BY_KEY[twin_of].name}: the ARM9 binary and overlays "
              f"{', '.join(map(str, PATCH_OVERLAYS[base]))} are identical; other overlays differ.\n"
              "   Add it, check it, and boot a patched copy in an emulator before sending it:")
        suggest(twin_of, data, sha1)
        return 0

    print(f"\n4. Different code from every checked {dw.GAMES_BY_KEY[base].name.split(' (')[0]} dump: "
          "a new profile is needed.")
    if base in ("heartgold", "soulsilver"):
        print("   HeartGold and SoulSilver profiles are written by hand: see notes/heartgold_soulsilver.md and\n"
              "   the HGSS_* addresses in diamond_wild.py; pret's pokeheartgold decompilation names them.")
        return 2
    import map_game
    found = map_game.build(base, strict=False, rom=args.rom)
    needed = map_game.needed()
    missing = {name: address for name, address in needed.items() if address not in found}
    print(f"   Mapped from Diamond by matching instructions: {len(needed) - len(missing)} of {len(needed)} addresses.")
    if missing:
        print("   Not mapped (give each an anchor in tools/map_game.py, with how it was found):")
        for name, address in sorted(missing.items(), key=lambda kv: kv[1]):
            print(f"     {address:#010x}  {name}")
    print("   Then: a Game profile with these addresses (see PLATINUM_EU), SYMBOLS in tools/ds_cpu.py for the\n"
          "   bench, every check passing at 1 in 16 and 1 in 2, and a patched copy booted in an emulator.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
