"""The game's own 32x32 icon, read from a DS ROM's banner (what the DS menu shows).

Read at runtime from the user's own dump, so no game art ships with KiraPatch DS.
"""
from __future__ import annotations

import struct
import zlib

ICON_SIZE = 32


def icon_pixels(rom: bytes) -> list[tuple[int, int, int, int]] | None:
    """32x32 RGBA pixels, row by row, or None if the ROM has no readable banner."""
    if len(rom) < 0x6C:
        return None
    banner = struct.unpack_from("<I", rom, 0x68)[0]
    if banner == 0 or banner + 0x240 > len(rom):
        return None
    bitmap = rom[banner + 0x20:banner + 0x220]          # 4x4 tiles of 8x8, 4 bits a pixel
    palette = []
    for i in range(16):
        bgr = struct.unpack_from("<H", rom, banner + 0x220 + i * 2)[0]
        r, g, b = bgr & 31, (bgr >> 5) & 31, (bgr >> 10) & 31
        palette.append(((r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2), 0 if i == 0 else 255))
    pixels: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)] * (ICON_SIZE * ICON_SIZE)
    for tile in range(16):
        tx, ty = tile % 4 * 8, tile // 4 * 8
        for k in range(32):
            byte = bitmap[tile * 32 + k]
            y, x = ty + k // 4, tx + k % 4 * 2
            pixels[y * ICON_SIZE + x] = palette[byte & 15]
            pixels[y * ICON_SIZE + x + 1] = palette[byte >> 4]
    if all(p[3] == 0 for p in pixels):
        return None
    return pixels


def icon_png(rom: bytes) -> bytes | None:
    """The icon as a small RGBA PNG, or None."""
    pixels = icon_pixels(rom)
    if pixels is None:
        return None
    raw = b"".join(
        b"\x00" + bytes(c for p in pixels[y * ICON_SIZE:(y + 1) * ICON_SIZE] for c in p) for y in range(ICON_SIZE))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", ICON_SIZE, ICON_SIZE, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
