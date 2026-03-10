from __future__ import annotations

import binascii
import hashlib
from dataclasses import dataclass
from pathlib import Path

NDS_HEADER_SIZE = 0x200
FAT_ENTRY_SIZE = 0x08
OVERLAY_ENTRY_SIZE = 0x20


@dataclass(frozen=True)
class RomFingerprint:
    file_size: int
    crc32: int
    sha1: str

    def to_dict(self) -> dict[str, int | str]:
        return {
            "file_size": self.file_size,
            "crc32": f"0x{self.crc32:08X}",
            "sha1": self.sha1,
        }


@dataclass(frozen=True)
class NdsHeader:
    game_title: str
    game_code: str
    maker_code: str
    unit_code: int
    device_type: int
    device_capacity_code: int
    rom_version: int
    autostart_flags: int
    arm9_rom_offset: int
    arm9_entry_address: int
    arm9_ram_address: int
    arm9_size: int
    arm7_rom_offset: int
    arm7_entry_address: int
    arm7_ram_address: int
    arm7_size: int
    fnt_offset: int
    fnt_size: int
    fat_offset: int
    fat_size: int
    arm9_overlay_offset: int
    arm9_overlay_size: int
    arm7_overlay_offset: int
    arm7_overlay_size: int
    icon_banner_offset: int
    rom_size_field: int
    header_size: int
    logo_crc: int
    header_crc: int

    @property
    def normalized_title(self) -> str:
        return " ".join(self.game_title.split())

    @property
    def declared_capacity_bytes(self) -> int | None:
        if self.device_capacity_code > 31:
            return None
        return (128 * 1024) << self.device_capacity_code

    @property
    def franchise_hint(self) -> str | None:
        title = self.normalized_title.upper()
        if "POKEMON" in title:
            return "Pokemon"
        return None

    def sections(self) -> tuple[tuple[str, int, int], ...]:
        return (
            ("arm9", self.arm9_rom_offset, self.arm9_size),
            ("arm7", self.arm7_rom_offset, self.arm7_size),
            ("fnt", self.fnt_offset, self.fnt_size),
            ("fat", self.fat_offset, self.fat_size),
            ("arm9_overlay", self.arm9_overlay_offset, self.arm9_overlay_size),
            ("arm7_overlay", self.arm7_overlay_offset, self.arm7_overlay_size),
        )

    def to_dict(self) -> dict[str, int | str | None]:
        return {
            "game_title": self.game_title,
            "game_code": self.game_code,
            "maker_code": self.maker_code,
            "unit_code": self.unit_code,
            "device_type": self.device_type,
            "device_capacity_code": self.device_capacity_code,
            "declared_capacity_bytes": self.declared_capacity_bytes,
            "rom_version": self.rom_version,
            "autostart_flags": self.autostart_flags,
            "arm9_rom_offset": self.arm9_rom_offset,
            "arm9_entry_address": self.arm9_entry_address,
            "arm9_ram_address": self.arm9_ram_address,
            "arm9_size": self.arm9_size,
            "arm7_rom_offset": self.arm7_rom_offset,
            "arm7_entry_address": self.arm7_entry_address,
            "arm7_ram_address": self.arm7_ram_address,
            "arm7_size": self.arm7_size,
            "fnt_offset": self.fnt_offset,
            "fnt_size": self.fnt_size,
            "fat_offset": self.fat_offset,
            "fat_size": self.fat_size,
            "arm9_overlay_offset": self.arm9_overlay_offset,
            "arm9_overlay_size": self.arm9_overlay_size,
            "arm7_overlay_offset": self.arm7_overlay_offset,
            "arm7_overlay_size": self.arm7_overlay_size,
            "icon_banner_offset": self.icon_banner_offset,
            "rom_size_field": self.rom_size_field,
            "header_size": self.header_size,
            "logo_crc": f"0x{self.logo_crc:04X}",
            "header_crc": f"0x{self.header_crc:04X}",
            "franchise_hint": self.franchise_hint,
        }


@dataclass(frozen=True)
class FatEntry:
    file_id: int
    start_offset: int
    end_offset: int

    @property
    def size(self) -> int:
        return self.end_offset - self.start_offset

    def to_dict(self) -> dict[str, int]:
        return {
            "file_id": self.file_id,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "size": self.size,
        }


@dataclass(frozen=True)
class OverlayEntry:
    kind: str
    overlay_id: int
    ram_address: int
    ram_size: int
    bss_size: int
    static_init_start: int
    static_init_end: int
    file_id: int
    reserved: int
    file_start: int | None
    file_end: int | None

    @property
    def file_size(self) -> int | None:
        if self.file_start is None or self.file_end is None:
            return None
        return self.file_end - self.file_start

    def to_dict(self) -> dict[str, int | str | None]:
        return {
            "kind": self.kind,
            "overlay_id": self.overlay_id,
            "ram_address": self.ram_address,
            "ram_size": self.ram_size,
            "bss_size": self.bss_size,
            "static_init_start": self.static_init_start,
            "static_init_end": self.static_init_end,
            "file_id": self.file_id,
            "reserved": self.reserved,
            "file_start": self.file_start,
            "file_end": self.file_end,
            "file_size": self.file_size,
        }


@dataclass(frozen=True)
class NdsRom:
    path: Path
    fingerprint: RomFingerprint
    header: NdsHeader
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "fingerprint": self.fingerprint.to_dict(),
            "header": self.header.to_dict(),
            "warnings": list(self.warnings),
        }


def _read_ascii(raw: bytes) -> str:
    return raw.decode("ascii", errors="replace").rstrip("\x00 ").strip()


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")


def _u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "little")


def _validate_range(file_size: int, offset: int, size: int, label: str) -> None:
    if offset < 0 or size < 0:
        raise ValueError(f"{label} cannot use negative offsets or sizes.")
    if offset + size > file_size:
        raise ValueError(
            f"{label} extends past EOF: 0x{offset:X} + 0x{size:X} > 0x{file_size:X}."
        )


def fingerprint_file(path: Path) -> RomFingerprint:
    crc = 0
    sha1 = hashlib.sha1()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            crc = binascii.crc32(chunk, crc)
            sha1.update(chunk)
    return RomFingerprint(file_size=size, crc32=crc & 0xFFFFFFFF, sha1=sha1.hexdigest())


def parse_nds_header(header_data: bytes) -> NdsHeader:
    if len(header_data) < NDS_HEADER_SIZE:
        raise ValueError("File is too small to contain a full Nintendo DS header.")

    return NdsHeader(
        game_title=_read_ascii(header_data[0x000:0x00C]),
        game_code=_read_ascii(header_data[0x00C:0x010]),
        maker_code=_read_ascii(header_data[0x010:0x012]),
        unit_code=header_data[0x012],
        device_type=header_data[0x013],
        device_capacity_code=header_data[0x014],
        rom_version=header_data[0x01E],
        autostart_flags=header_data[0x01F],
        arm9_rom_offset=_u32(header_data, 0x020),
        arm9_entry_address=_u32(header_data, 0x024),
        arm9_ram_address=_u32(header_data, 0x028),
        arm9_size=_u32(header_data, 0x02C),
        arm7_rom_offset=_u32(header_data, 0x030),
        arm7_entry_address=_u32(header_data, 0x034),
        arm7_ram_address=_u32(header_data, 0x038),
        arm7_size=_u32(header_data, 0x03C),
        fnt_offset=_u32(header_data, 0x040),
        fnt_size=_u32(header_data, 0x044),
        fat_offset=_u32(header_data, 0x048),
        fat_size=_u32(header_data, 0x04C),
        arm9_overlay_offset=_u32(header_data, 0x050),
        arm9_overlay_size=_u32(header_data, 0x054),
        arm7_overlay_offset=_u32(header_data, 0x058),
        arm7_overlay_size=_u32(header_data, 0x05C),
        icon_banner_offset=_u32(header_data, 0x068),
        rom_size_field=_u32(header_data, 0x080),
        header_size=_u32(header_data, 0x084),
        logo_crc=_u16(header_data, 0x15C),
        header_crc=_u16(header_data, 0x15E),
    )


def _collect_warnings(header: NdsHeader, file_size: int) -> tuple[str, ...]:
    warnings: list[str] = []
    if file_size < NDS_HEADER_SIZE:
        warnings.append("File is smaller than the standard 0x200-byte DS header.")
        return tuple(warnings)

    if header.arm9_size == 0:
        warnings.append("ARM9 size is zero.")
    if header.arm7_size == 0:
        warnings.append("ARM7 size is zero.")
    if header.header_size and header.header_size < NDS_HEADER_SIZE:
        warnings.append(f"Header size field is unusually small: 0x{header.header_size:X}.")
    if header.fat_size and header.fat_size % FAT_ENTRY_SIZE != 0:
        warnings.append(f"FAT size is not aligned to 0x{FAT_ENTRY_SIZE:X} bytes.")
    if header.arm9_overlay_size and header.arm9_overlay_size % OVERLAY_ENTRY_SIZE != 0:
        warnings.append(f"ARM9 overlay table size is not aligned to 0x{OVERLAY_ENTRY_SIZE:X} bytes.")
    if header.arm7_overlay_size and header.arm7_overlay_size % OVERLAY_ENTRY_SIZE != 0:
        warnings.append(f"ARM7 overlay table size is not aligned to 0x{OVERLAY_ENTRY_SIZE:X} bytes.")

    for name, offset, size in header.sections():
        if size == 0:
            continue
        if offset == 0:
            warnings.append(f"{name} has a non-zero size but a zero offset.")
            continue
        if offset + size > file_size:
            warnings.append(
                f"{name} extends past EOF: 0x{offset:X} + 0x{size:X} > 0x{file_size:X}."
            )

    if header.icon_banner_offset and header.icon_banner_offset >= file_size:
        warnings.append("Icon/banner offset points past EOF.")

    return tuple(warnings)


def read_range(path: Path, offset: int, size: int, *, file_size: int | None = None, label: str = "range") -> bytes:
    actual_size = file_size if file_size is not None else path.stat().st_size
    _validate_range(actual_size, offset, size, label)
    with path.open("rb") as handle:
        handle.seek(offset)
        return handle.read(size)


def read_fat_entries(path: Path, header: NdsHeader, file_size: int | None = None) -> tuple[FatEntry, ...]:
    actual_size = file_size if file_size is not None else path.stat().st_size
    if header.fat_size == 0:
        return ()
    if header.fat_size % FAT_ENTRY_SIZE != 0:
        raise ValueError(f"FAT size must be a multiple of 0x{FAT_ENTRY_SIZE:X} bytes.")

    data = read_range(path, header.fat_offset, header.fat_size, file_size=actual_size, label="FAT")
    entries: list[FatEntry] = []
    for index in range(0, len(data), FAT_ENTRY_SIZE):
        start_offset = _u32(data, index)
        end_offset = _u32(data, index + 4)
        file_id = index // FAT_ENTRY_SIZE
        if end_offset < start_offset:
            raise ValueError(f"FAT entry {file_id} ends before it starts.")
        entries.append(FatEntry(file_id=file_id, start_offset=start_offset, end_offset=end_offset))
    return tuple(entries)


def read_overlay_entries(
    path: Path,
    header: NdsHeader,
    kind: str,
    fat_entries: tuple[FatEntry, ...] | None = None,
    file_size: int | None = None,
) -> tuple[OverlayEntry, ...]:
    if kind == "arm9":
        offset = header.arm9_overlay_offset
        size = header.arm9_overlay_size
    elif kind == "arm7":
        offset = header.arm7_overlay_offset
        size = header.arm7_overlay_size
    else:
        raise ValueError(f"Unknown overlay kind: {kind}")

    if size == 0:
        return ()
    if size % OVERLAY_ENTRY_SIZE != 0:
        raise ValueError(f"{kind} overlay table size must be a multiple of 0x{OVERLAY_ENTRY_SIZE:X} bytes.")

    actual_size = file_size if file_size is not None else path.stat().st_size
    data = read_range(path, offset, size, file_size=actual_size, label=f"{kind} overlay table")
    fat_by_id = {entry.file_id: entry for entry in (fat_entries or ())}
    overlays: list[OverlayEntry] = []
    for index in range(0, len(data), OVERLAY_ENTRY_SIZE):
        overlay_id = _u32(data, index)
        ram_address = _u32(data, index + 4)
        ram_size = _u32(data, index + 8)
        bss_size = _u32(data, index + 12)
        static_init_start = _u32(data, index + 16)
        static_init_end = _u32(data, index + 20)
        file_id = _u32(data, index + 24)
        reserved = _u32(data, index + 28)
        fat_entry = fat_by_id.get(file_id)
        overlays.append(
            OverlayEntry(
                kind=kind,
                overlay_id=overlay_id,
                ram_address=ram_address,
                ram_size=ram_size,
                bss_size=bss_size,
                static_init_start=static_init_start,
                static_init_end=static_init_end,
                file_id=file_id,
                reserved=reserved,
                file_start=None if fat_entry is None else fat_entry.start_offset,
                file_end=None if fat_entry is None else fat_entry.end_offset,
            )
        )
    return tuple(overlays)


def load_nds_rom(path: Path) -> NdsRom:
    with path.open("rb") as handle:
        header_bytes = handle.read(NDS_HEADER_SIZE)
    header = parse_nds_header(header_bytes)
    fingerprint = fingerprint_file(path)
    warnings = _collect_warnings(header, fingerprint.file_size)
    return NdsRom(path=path, fingerprint=fingerprint, header=header, warnings=warnings)
