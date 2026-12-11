"""Reading the game's own icon from a DS ROM banner."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kirapatch_ds.banner import icon_pixels, icon_png, read_icon  # noqa: E402


def rom_with_banner() -> bytes:
    rom = bytearray(0x2000)
    banner = 0x1000
    struct.pack_into("<I", rom, 0x68, banner)
    bitmap = bytearray(512)
    bitmap[0] = 0x21                              # tile 0, row 0: pixel 0 = colour 1, pixel 1 = colour 2
    bitmap[32 + 0] = 0x03                         # tile 1 (x 8..15), row 0: pixel 8 = colour 3
    rom[banner + 0x20:banner + 0x220] = bitmap
    for i, bgr in enumerate([0x0000, 0x001F, 0x03E0, 0x7C00]):   # transparent, red, green, blue
        struct.pack_into("<H", rom, banner + 0x220 + i * 2, bgr)
    return bytes(rom)


def test_icon_tiles_and_palette() -> None:
    pixels = icon_pixels(rom_with_banner())
    assert pixels is not None
    assert pixels[0] == (255, 0, 0, 255)
    assert pixels[1] == (0, 255, 0, 255)
    assert pixels[8] == (0, 0, 255, 255)
    assert pixels[2] == (0, 0, 0, 0)              # colour 0 is see-through


def test_png_and_missing_banner() -> None:
    assert icon_png(rom_with_banner()).startswith(b"\x89PNG\r\n\x1a\n")
    assert icon_png(bytes(0x2000)) is None        # no banner offset
    assert icon_png(b"tiny") is None


def test_read_icon_from_file(tmp_path: Path) -> None:
    rom = bytearray(rom_with_banner())
    rom[0x0C:0x10] = b"ADAE"
    path = tmp_path / "game.nds"
    path.write_bytes(bytes(rom))
    code, png = read_icon(path)
    assert code == "ADAE" and png == icon_png(bytes(rom))
    (tmp_path / "empty.nds").write_bytes(bytes(0x200))
    assert read_icon(tmp_path / "empty.nds") is None
    assert read_icon(tmp_path / "missing.nds") is None
