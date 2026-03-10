from __future__ import annotations

import json
from pathlib import Path

from .nds import NdsRom, load_nds_rom
from .profiles import PatchProfile, match_patch_profile

ROM_SUFFIXES = {".nds", ".srl"}


def iter_rom_paths(folder: Path, recursive: bool = True) -> list[Path]:
    if not folder.exists():
        raise FileNotFoundError(f"Folder does not exist: {folder}")
    if not folder.is_dir():
        raise NotADirectoryError(f"Path is not a folder: {folder}")

    iterator = folder.rglob("*") if recursive else folder.glob("*")
    roms = [path for path in iterator if path.is_file() and path.suffix.lower() in ROM_SUFFIXES]
    roms.sort(key=lambda item: str(item).lower())
    return roms


def scan_folder(folder: Path, recursive: bool = True) -> list[tuple[NdsRom, PatchProfile | None]]:
    results: list[tuple[NdsRom, PatchProfile | None]] = []
    for path in iter_rom_paths(folder, recursive=recursive):
        rom = load_nds_rom(path)
        profile = match_patch_profile(rom.fingerprint, rom.header)
        results.append((rom, profile))
    return results


def build_catalog_entries(folder: Path, recursive: bool = True) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for rom, profile in scan_folder(folder, recursive=recursive):
        entry = rom.to_dict()
        entry["patch_profile"] = profile.slug if profile is not None else None
        entries.append(entry)
    return entries


def write_catalog(folder: Path, output_path: Path, recursive: bool = True) -> Path:
    entries = build_catalog_entries(folder, recursive=recursive)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    return output_path
