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

from kirapatch_ds.catalog import build_catalog_entries, iter_rom_paths, write_catalog

from tests.test_nds import build_test_rom


class CatalogTests(unittest.TestCase):
    def test_iter_rom_paths_filters_supported_suffixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a.nds").write_bytes(build_test_rom())
            (folder / "b.srl").write_bytes(build_test_rom(title=b"ROM B"))
            (folder / "note.txt").write_text("ignore me", encoding="utf-8")
            roms = iter_rom_paths(folder, recursive=False)
            self.assertEqual([path.name for path in roms], ["a.nds", "b.srl"])

    def test_build_catalog_entries_returns_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a.nds").write_bytes(build_test_rom())
            entries = build_catalog_entries(folder, recursive=False)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["header"]["game_code"], "TEST")
            self.assertIsNone(entries[0]["patch_profile"])

    def test_write_catalog_writes_json_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "roms"
            output = Path(tmp) / "manifest" / "catalog.json"
            folder.mkdir()
            (folder / "a.nds").write_bytes(build_test_rom())
            written = write_catalog(folder, output, recursive=False)
            self.assertEqual(written, output)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(payload), 1)
            self.assertEqual(payload[0]["header"]["game_title"], "POKEMON TEST")


if __name__ == "__main__":
    unittest.main()
