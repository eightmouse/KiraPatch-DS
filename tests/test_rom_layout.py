from __future__ import annotations

import struct
import unittest

from kirapatch_ds.patcher import crc16_nintendo
from kirapatch_ds.rom_layout import (
    MAIN_RAM,
    NITROCODE,
    RomImage,
    RomLayoutError,
    read_autoload_blocks,
    read_module_params,
)

ARM9_OFFSET = 0x4000
CODE_SIZE = 0x100
AUTOLOAD_DATA = b"ITCM" * 4  # one 16-byte block for ITCM


def build_arm9() -> bytes:
    """Code with module params, then autoload data, then the autoload list (like the SDK)."""
    params_offset = 0x40
    autoload_start = MAIN_RAM + CODE_SIZE
    list_start = autoload_start + len(AUTOLOAD_DATA)
    autoload_list = struct.pack("<III", 0x01FF8000, len(AUTOLOAD_DATA), 0x20)
    arm9 = bytearray(b"\xAA" * CODE_SIZE)
    struct.pack_into("<6I", arm9, params_offset, list_start, list_start + len(autoload_list), autoload_start,
                     autoload_start, autoload_start + 0x1000, 0)
    arm9[params_offset + 0x1C:params_offset + 0x24] = NITROCODE
    return bytes(arm9 + AUTOLOAD_DATA + autoload_list)


def build_rom() -> bytes:
    rom = bytearray(b"\xFF" * 0x20000)
    rom[:0x4000] = bytes(0x4000)
    arm9 = build_arm9()
    rom[ARM9_OFFSET:ARM9_OFFSET + len(arm9)] = arm9
    rom[ARM9_OFFSET + len(arm9):ARM9_OFFSET + len(arm9) + 12] = NITROCODE + struct.pack("<I", 0x40)
    ovt, fat = 0x4200, 0x8000
    files = [(0x4400, b"overlay0" * 4), (0x4600, b"overlay1" * 8), (0x9000, b"far file")]
    struct.pack_into("<IIII", rom, 0x20, ARM9_OFFSET, MAIN_RAM + 0x800, MAIN_RAM, len(arm9))
    struct.pack_into("<IIII", rom, 0x40, 0x7000, 0x10, fat, 8 * len(files))
    struct.pack_into("<II", rom, 0x50, ovt, 64)
    struct.pack_into("<I", rom, 0x80, 0xA000)
    for overlay in range(2):
        struct.pack_into("<8I", rom, ovt + 32 * overlay, overlay, 0x02200000, 0x40, 0, 0, 0, overlay, 0)
    for file_id, (start, data) in enumerate(files):
        rom[start:start + len(data)] = data
        struct.pack_into("<II", rom, fat + 8 * file_id, start, start + len(data))
    rom[0x7000:0x7010] = bytes(0x10)
    return bytes(rom)


class RomLayoutTests(unittest.TestCase):
    def test_autoload_block_is_appended_and_listed(self) -> None:
        rom = RomImage(build_rom())
        payload = bytes(range(256)) * 16  # 4 KiB: needs the overlay table and files moved
        moved = rom.add_arm9_autoload(0x023C8000, payload)
        arm9 = rom.arm9
        blocks = read_autoload_blocks(arm9)
        self.assertEqual([b.destination for b in blocks], [0x01FF8000, 0x023C8000])
        params = read_module_params(arm9)
        self.assertEqual(params.autoload_list_end, MAIN_RAM + len(arm9))
        # The boot code copies blocks in list order from autoload_start onwards.
        source = params.autoload_start - MAIN_RAM
        self.assertEqual(arm9[source:source + len(AUTOLOAD_DATA)], AUTOLOAD_DATA)
        self.assertEqual(arm9[source + len(AUTOLOAD_DATA):source + len(AUTOLOAD_DATA) + len(payload)], payload)
        self.assertEqual(moved, ["ovt9", "file 0", "file 1"])

    def test_moved_files_and_tables_keep_their_contents(self) -> None:
        original = RomImage(build_rom())
        files = [original.file_data(i) for i in range(original.file_count())]
        overlay_ids = [original.overlay_file_id(i) for i in range(2)]
        rom = RomImage(build_rom())
        rom.add_arm9_autoload(0x023C8000, bytes(0x1000))
        self.assertEqual([rom.file_data(i) for i in range(rom.file_count())], files)
        self.assertEqual([rom.overlay_file_id(i) for i in range(2)], overlay_ids)
        self.assertEqual(rom.file_range(2), original.file_range(2))  # files past the new ARM9 stay put
        arm9_end = rom.u32(0x20) + rom.u32(0x2C)
        self.assertEqual(bytes(rom.data[arm9_end:arm9_end + 4]), NITROCODE[:4])

    def test_header_crc_is_updated(self) -> None:
        rom = RomImage(build_rom())
        rom.add_arm9_autoload(0x023C8000, bytes(0x40))
        data = rom.finalize()
        self.assertEqual(struct.unpack_from("<H", data, 0x15E)[0], crc16_nintendo(data[:0x15E]))

    def test_rejects_overlapping_or_unaligned_blocks(self) -> None:
        rom = RomImage(build_rom())
        with self.assertRaises(RomLayoutError):
            rom.add_arm9_autoload(0x01FF8000, bytes(0x40))
        with self.assertRaises(RomLayoutError):
            rom.add_arm9_autoload(0x023C8000, bytes(3))


if __name__ == "__main__":
    unittest.main()


def test_blz_decompress_hand_built() -> None:
    from kirapatch_ds.rom_layout import blz_decompress
    # Read backwards: flags 0x18 = literal z, y, x, then two copies of distance 3 (lengths 18 and 15).
    packed = bytes([0x00, 0xC0, 0x00, 0xF0]) + b"xyz" + bytes([0x18])
    footer = struct.pack("<II", 8 << 24 | (len(packed) + 8), 36 - (len(packed) + 8))
    assert blz_decompress(packed + footer) == b"xyz" * 12


def test_blz_keeps_an_uncompressed_prefix() -> None:
    from kirapatch_ds.rom_layout import blz_decompress
    packed = bytes([0x00, 0xC0, 0x00, 0xF0]) + b"xyz" + bytes([0x18])
    footer = struct.pack("<II", 8 << 24 | (len(packed) + 8), 36 - (len(packed) + 8))
    assert blz_decompress(b"HEAD" + packed + footer) == b"HEAD" + b"xyz" * 12
