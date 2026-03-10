from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .nds import NdsRom, load_nds_rom, read_fat_entries, read_overlay_entries, read_range


@dataclass(frozen=True)
class ExtractReport:
    rom: NdsRom
    output_dir: Path
    arm9_path: Path | None
    arm7_path: Path | None
    arm9_overlay_count: int
    arm7_overlay_count: int
    fat_entry_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "rom": self.rom.to_dict(),
            "output_dir": str(self.output_dir),
            "arm9_path": None if self.arm9_path is None else str(self.arm9_path),
            "arm7_path": None if self.arm7_path is None else str(self.arm7_path),
            "arm9_overlay_count": self.arm9_overlay_count,
            "arm7_overlay_count": self.arm7_overlay_count,
            "fat_entry_count": self.fat_entry_count,
        }


def default_extract_dir(rom_path: Path) -> Path:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", rom_path.stem).strip("_").lower()
    return Path(".work") / slug


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _extract_overlay_files(rom_path: Path, output_dir: Path, overlays: tuple, file_size: int) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for overlay in overlays:
        if overlay.file_start is None or overlay.file_size is None:
            continue
        filename = f"overlay_{overlay.overlay_id:04d}_file_{overlay.file_id:04d}.bin"
        payload = read_range(
            rom_path,
            overlay.file_start,
            overlay.file_size,
            file_size=file_size,
            label=f"overlay {overlay.overlay_id}",
        )
        (output_dir / filename).write_bytes(payload)


def extract_rom(rom_path: Path, output_dir: Path, *, include_overlay_files: bool = True) -> ExtractReport:
    rom = load_nds_rom(rom_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    file_size = rom.fingerprint.file_size
    fat_entries = read_fat_entries(rom.path, rom.header, file_size=file_size)
    arm9_overlays = read_overlay_entries(rom.path, rom.header, "arm9", fat_entries, file_size=file_size)
    arm7_overlays = read_overlay_entries(rom.path, rom.header, "arm7", fat_entries, file_size=file_size)

    arm9_path: Path | None = None
    if rom.header.arm9_size:
        arm9_path = output_dir / "arm9.bin"
        arm9_payload = read_range(rom.path, rom.header.arm9_rom_offset, rom.header.arm9_size, file_size=file_size, label="ARM9")
        arm9_path.write_bytes(arm9_payload)

    arm7_path: Path | None = None
    if rom.header.arm7_size:
        arm7_path = output_dir / "arm7.bin"
        arm7_payload = read_range(rom.path, rom.header.arm7_rom_offset, rom.header.arm7_size, file_size=file_size, label="ARM7")
        arm7_path.write_bytes(arm7_payload)

    _write_json(output_dir / "rom.json", rom.to_dict())
    _write_json(output_dir / "fat.json", [entry.to_dict() for entry in fat_entries])
    _write_json(output_dir / "arm9_overlays.json", [entry.to_dict() for entry in arm9_overlays])
    _write_json(output_dir / "arm7_overlays.json", [entry.to_dict() for entry in arm7_overlays])

    if include_overlay_files:
        _extract_overlay_files(rom.path, output_dir / "arm9_overlays", arm9_overlays, file_size)
        _extract_overlay_files(rom.path, output_dir / "arm7_overlays", arm7_overlays, file_size)

    return ExtractReport(
        rom=rom,
        output_dir=output_dir,
        arm9_path=arm9_path,
        arm7_path=arm7_path,
        arm9_overlay_count=len(arm9_overlays),
        arm7_overlay_count=len(arm7_overlays),
        fat_entry_count=len(fat_entries),
    )
