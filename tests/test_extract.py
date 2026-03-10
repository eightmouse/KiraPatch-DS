from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kirapatch_ds.extract import default_extract_dir, extract_rom

from tests.test_nds import build_test_rom


class ExtractTests(unittest.TestCase):
    def test_default_extract_dir_normalizes_name(self) -> None:
        path = Path("Pokemon - Diamond Version (Europe) (Rev 5).nds")
        self.assertEqual(
            default_extract_dir(path),
            Path(".work") / "pokemon_diamond_version_europe_rev_5",
        )

    def test_extract_rom_writes_binaries_and_metadata(self) -> None:
        overlay = (7, 0x02100000, 0x120, 0x20, 0x02100100, 0x02100120, 1, 0)
        rom_bytes = build_test_rom(
            fat_entries=[(0x7600, 0x7640), (0x7640, 0x7680)],
            arm9_overlays=[overlay],
        )
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = Path(tmp) / "diamond.nds"
            output_dir = Path(tmp) / "extract"
            rom_path.write_bytes(rom_bytes)
            report = extract_rom(rom_path, output_dir)

            self.assertEqual(report.arm9_overlay_count, 1)
            self.assertEqual(report.fat_entry_count, 2)
            self.assertTrue((output_dir / "arm9.bin").exists())
            self.assertTrue((output_dir / "arm7.bin").exists())
            self.assertTrue((output_dir / "rom.json").exists())
            self.assertTrue((output_dir / "fat.json").exists())
            self.assertTrue((output_dir / "arm9_overlays.json").exists())
            self.assertTrue((output_dir / "arm9_overlays" / "overlay_0007_file_0001.bin").exists())

            metadata = json.loads((output_dir / "arm9_overlays.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata[0]["overlay_id"], 7)
            self.assertEqual(metadata[0]["file_id"], 1)


if __name__ == "__main__":
    unittest.main()
