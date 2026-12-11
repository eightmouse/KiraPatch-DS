"""Writes build/version_info.txt for PyInstaller from kirapatch_ds.__version__.

The standalone exe then shows its version, name and description in Windows (Properties > Details),
and the build script never needs editing for a new release.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kirapatch_ds import __version__  # noqa: E402

TEMPLATE = """\
VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('ProductName', 'KiraPatch DS'),
      StringStruct('FileDescription', 'KiraPatch DS'),
      StringStruct('ProductVersion', '{version}'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('OriginalFilename', 'KiraPatch DS.exe'),
      StringStruct('InternalName', 'KiraPatch DS'),
      StringStruct('LegalCopyright', 'eightmouse'),
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])]),
  ],
)
"""


def main() -> None:
    parts = [int(p) for p in __version__.split(".")[:3]]
    numbers = tuple(parts + [0] * (4 - len(parts)))
    out = ROOT / "build" / "version_info.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(TEMPLATE.format(numbers=numbers, version=__version__), encoding="utf-8")
    print(f"KiraPatch DS {__version__}")


if __name__ == "__main__":
    main()
