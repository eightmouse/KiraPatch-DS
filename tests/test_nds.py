from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kirapatch_ds.nds import (
    NDS_HEADER_SIZE,
    load_nds_rom,
    parse_nds_header,
    read_fat_entries,
    read_overlay_entries,
)
from kirapatch_ds.patcher import PatchNotSupportedError, PatchRequest, prepare_patch_context


def build_test_rom(
    title: bytes = b"POKEMON TEST",
    *,
    fat_entries: list[tuple[int, int]] | None = None,
    arm9_overlays: list[tuple[int, int, int, int, int, int, int, int]] | None = None,
    file_size: int = 0x9000,
) -> bytes:
    fat_entries = [(0x7600, 0x7640)] if fat_entries is None else fat_entries
    arm9_overlays = [] if arm9_overlays is None else arm9_overlays

    header = bytearray(NDS_HEADER_SIZE)
    header[0x000:0x00C] = title.ljust(12, b"\x00")
    header[0x00C:0x010] = b"TEST"
    header[0x010:0x012] = b"01"
    header[0x012] = 0
    header[0x013] = 0
    header[0x014] = 7
    header[0x01E] = 0
    header[0x01F] = 0
    header[0x020:0x024] = (0x4000).to_bytes(4, "little")
    header[0x024:0x028] = (0x02000000).to_bytes(4, "little")
    header[0x028:0x02C] = (0x02000000).to_bytes(4, "little")
    header[0x02C:0x030] = (0x1200).to_bytes(4, "little")
    header[0x030:0x034] = (0x6000).to_bytes(4, "little")
    header[0x034:0x038] = (0x02380000).to_bytes(4, "little")
    header[0x038:0x03C] = (0x02380000).to_bytes(4, "little")
    header[0x03C:0x040] = (0x800).to_bytes(4, "little")
    header[0x040:0x044] = (0x200).to_bytes(4, "little")
    header[0x044:0x048] = (0x100).to_bytes(4, "little")
    header[0x048:0x04C] = (0x400).to_bytes(4, "little")
    header[0x04C:0x050] = (len(fat_entries) * 8).to_bytes(4, "little")
    header[0x050:0x054] = (0x7000).to_bytes(4, "little")
    header[0x054:0x058] = (len(arm9_overlays) * 0x20).to_bytes(4, "little")
    header[0x058:0x05C] = (0).to_bytes(4, "little")
    header[0x05C:0x060] = (0).to_bytes(4, "little")
    header[0x068:0x06C] = (0x7400).to_bytes(4, "little")
    header[0x080:0x084] = file_size.to_bytes(4, "little")
    header[0x084:0x088] = (NDS_HEADER_SIZE).to_bytes(4, "little")

    payload = bytearray(file_size)
    payload[:NDS_HEADER_SIZE] = header
    payload[0x4000 : 0x4000 + 0x1200] = bytes([0xA9]) * 0x1200
    payload[0x6000 : 0x6000 + 0x800] = bytes([0xA7]) * 0x800

    fat_offset = 0x400
    for file_id, (start, end) in enumerate(fat_entries):
        payload[fat_offset + file_id * 8 : fat_offset + file_id * 8 + 4] = start.to_bytes(4, "little")
        payload[fat_offset + file_id * 8 + 4 : fat_offset + file_id * 8 + 8] = end.to_bytes(4, "little")
        if end > start:
            payload[start:end] = bytes([file_id & 0xFF]) * (end - start)

    overlay_offset = 0x7000
    for index, entry in enumerate(arm9_overlays):
        base = overlay_offset + index * 0x20
        for word_index, value in enumerate(entry):
            start = base + word_index * 4
            payload[start : start + 4] = value.to_bytes(4, "little")

    return bytes(payload)


class NdsParsingTests(unittest.TestCase):
    def test_parse_header_extracts_expected_fields(self) -> None:
        rom_bytes = build_test_rom()
        header = parse_nds_header(rom_bytes[:NDS_HEADER_SIZE])
        self.assertEqual(header.game_title, "POKEMON TEST")
        self.assertEqual(header.game_code, "TEST")
        self.assertEqual(header.arm9_rom_offset, 0x4000)
        self.assertEqual(header.arm9_size, 0x1200)
        self.assertEqual(header.arm7_rom_offset, 0x6000)
        self.assertEqual(header.fat_offset, 0x400)
        self.assertEqual(header.franchise_hint, "Pokemon")

    def test_load_nds_rom_computes_crc_and_sha(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = Path(tmp) / "sample.nds"
            rom_path.write_bytes(build_test_rom())
            rom = load_nds_rom(rom_path)
            self.assertEqual(rom.path, rom_path)
            self.assertEqual(rom.header.game_code, "TEST")
            self.assertEqual(rom.fingerprint.file_size, 0x9000)
            self.assertRegex(rom.fingerprint.sha1, r"^[0-9a-f]{40}$")
            self.assertFalse(rom.warnings)

    def test_fat_and_overlay_parsing_link_file_ranges(self) -> None:
        overlay = (7, 0x02100000, 0x120, 0x20, 0x02100100, 0x02100120, 1, 0)
        rom_bytes = build_test_rom(
            fat_entries=[(0x7600, 0x7640), (0x7640, 0x7680)],
            arm9_overlays=[overlay],
        )
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = Path(tmp) / "overlay.nds"
            rom_path.write_bytes(rom_bytes)
            rom = load_nds_rom(rom_path)
            fat_entries = read_fat_entries(rom_path, rom.header, file_size=rom.fingerprint.file_size)
            overlays = read_overlay_entries(
                rom_path,
                rom.header,
                "arm9",
                fat_entries,
                file_size=rom.fingerprint.file_size,
            )
            self.assertEqual(len(fat_entries), 2)
            self.assertEqual(len(overlays), 1)
            self.assertEqual(overlays[0].overlay_id, 7)
            self.assertEqual(overlays[0].file_id, 1)
            self.assertEqual(overlays[0].file_start, 0x7640)
            self.assertEqual(overlays[0].file_end, 0x7680)
            self.assertEqual(overlays[0].file_size, 0x40)

    def test_prepare_patch_context_refuses_unknown_rom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = Path(tmp) / "sample.nds"
            out_path = Path(tmp) / "patched.nds"
            rom_path.write_bytes(build_test_rom())
            request = PatchRequest(input_rom=rom_path, output_rom=out_path, odds=256)
            with self.assertRaises(PatchNotSupportedError):
                prepare_patch_context(request)


if __name__ == "__main__":
    unittest.main()
