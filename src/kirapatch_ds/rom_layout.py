"""Reshape a DS ROM image: add an ARM9 autoload block and move files out of its way.

New code for the patch lives in main RAM that the game never uses (see
notes/diamond_eu_rev5.md). It gets there through the Nitro SDK's own boot
mechanism: the ARM9 binary carries a list of "autoload" blocks, and the boot
code copies each one to its destination before the game starts. Adding one
block to that list puts the hook code in place on every boot, with no loader
code of our own.

Adding the block makes the ARM9 binary longer. Whatever sits right after it
in the ROM (normally the overlay table and the first overlay files) is moved
to free space at the end of the ROM, and the header and file table are
updated to match. Only the header, the file table and the moved bytes change.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .patcher import crc16_nintendo

MAIN_RAM = 0x02000000
NITROCODE = struct.pack("<II", 0xDEC00621, 0x2106C0DE)
ROM_ALIGN = 0x200
HEADER_CRC_SPAN = 0x15E

# Header fields (offset, size) that each describe one region of the ROM.
_ARM9_OFFSET, _ARM9_SIZE = 0x20, 0x2C
_ARM7_OFFSET, _ARM7_SIZE = 0x30, 0x3C
_FNT_OFFSET, _FNT_SIZE = 0x40, 0x44
_FAT_OFFSET, _FAT_SIZE = 0x48, 0x4C
_OVT9_OFFSET, _OVT9_SIZE = 0x50, 0x54
_OVT7_OFFSET, _OVT7_SIZE = 0x58, 0x5C
_BANNER_OFFSET = 0x68
_USED_SIZE = 0x80


class RomLayoutError(ValueError):
    pass


@dataclass(frozen=True)
class ModuleParams:
    """The ARM9 module parameters the boot code reads (offset is within arm9.bin)."""
    offset: int
    autoload_list_start: int
    autoload_list_end: int
    autoload_start: int
    static_bss_start: int
    static_bss_end: int
    compressed_static_end: int


def _u32(data: bytes | bytearray, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def read_module_params(arm9: bytes) -> ModuleParams:
    marker = arm9.find(NITROCODE)
    if marker < 0x1C:
        raise RomLayoutError("ARM9 module parameters not found.")
    offset = marker - 0x1C
    return ModuleParams(offset, *struct.unpack_from("<6I", arm9, offset))


def blz_decompress(data: bytes) -> bytes:
    """Undo Nintendo's backward LZ ("BLZ"), used for compressed ARM9 and overlays.

    The last 8 bytes say how long the compressed part is (low 24 bits), how long
    this footer is (top byte), and how much longer the result is. Decoding runs
    from the end towards the start; anything before the compressed part is kept.
    """
    size = len(data)
    if size < 8:
        raise RomLayoutError("BLZ data too short")
    top_bottom, extra = struct.unpack_from("<II", data, size - 8)
    footer, packed = top_bottom >> 24, top_bottom & 0xFFFFFF
    if footer < 8 or packed > size or footer > packed:
        raise RomLayoutError("not BLZ compressed")
    out = bytearray(data) + bytearray(extra)
    src, dst, stop = size - footer, size + extra, size - packed
    while src > stop:
        src -= 1
        flags = out[src]
        for _ in range(8):
            if src <= stop:
                break
            if flags & 0x80:
                src -= 2
                pair = out[src] | out[src + 1] << 8
                distance, length = (pair & 0x0FFF) + 3, (pair >> 12) + 3
                for _ in range(length):
                    dst -= 1
                    out[dst] = out[dst + distance]
            else:
                src -= 1
                dst -= 1
                out[dst] = out[src]
            flags = flags << 1 & 0xFF
    if dst != stop:
        raise RomLayoutError("BLZ data did not decode to its stated size")
    return bytes(out)


@dataclass(frozen=True)
class AutoloadBlock:
    destination: int
    size: int
    bss_size: int


def read_autoload_blocks(arm9: bytes) -> list[AutoloadBlock]:
    params = read_module_params(arm9)
    blocks = []
    for address in range(params.autoload_list_start, params.autoload_list_end, 12):
        blocks.append(AutoloadBlock(*struct.unpack_from("<III", arm9, address - MAIN_RAM)))
    return blocks


class RomImage:
    """A mutable DS ROM image with just enough structure to move things safely."""

    def __init__(self, data: bytes | bytearray):
        self.data = bytearray(data)

    def u32(self, offset: int) -> int:
        return _u32(self.data, offset)

    def set_u32(self, offset: int, value: int) -> None:
        struct.pack_into("<I", self.data, offset, value & 0xFFFFFFFF)

    @property
    def arm9(self) -> bytes:
        start = self.u32(_ARM9_OFFSET)
        return bytes(self.data[start:start + self.u32(_ARM9_SIZE)])

    @property
    def arm9_code(self) -> bytes:
        """ARM9 as it sits in RAM after boot: decompressed if the game compresses it (HeartGold, SoulSilver)."""
        arm9 = self.arm9
        params = read_module_params(arm9)
        if not params.compressed_static_end:
            return arm9
        end = params.compressed_static_end - MAIN_RAM
        code = bytearray(blz_decompress(arm9[:end]) + arm9[end:])
        struct.pack_into("<I", code, params.offset + 0x14, 0)        # now uncompressed
        return bytes(code)

    def overlay_code(self, overlay: int) -> tuple[int, bytes]:
        """(RAM address, code) of an ARM9 overlay, decompressed if needed."""
        table = self.u32(_OVT9_OFFSET) + overlay * 32
        ram, flags = self.u32(table + 4), self.u32(table + 0x1C)
        data = self.file_data(self.u32(table + 0x18))
        if flags >> 24 & 1:
            data = blz_decompress(data[:flags & 0xFFFFFF] if flags & 0xFFFFFF else data)
        return ram, data

    def write_overlay(self, overlay: int, code: bytes) -> None:
        """Store an ARM9 overlay uncompressed. Same size: in place; otherwise at the end of the ROM."""
        table = self.u32(_OVT9_OFFSET) + overlay * 32
        file_id = self.u32(table + 0x18)
        start, end = self.file_range(file_id)
        if len(code) == end - start:
            self.data[start:end] = code
        else:
            new_start = self._append(bytes(code))
            fat = self.u32(_FAT_OFFSET) + 8 * file_id
            self.set_u32(fat, new_start)
            self.set_u32(fat + 4, new_start + len(code))
            self.data[start:end] = b"\xFF" * (end - start)
        self.set_u32(table + 0x1C, self.u32(table + 0x1C) & ~0x01FFFFFF)   # not compressed

    def file_count(self) -> int:
        return self.u32(_FAT_SIZE) // 8

    def file_range(self, file_id: int) -> tuple[int, int]:
        entry = self.u32(_FAT_OFFSET) + 8 * file_id
        return self.u32(entry), self.u32(entry + 4)

    def file_data(self, file_id: int) -> bytes:
        start, end = self.file_range(file_id)
        return bytes(self.data[start:end])

    def write_file(self, file_id: int, data: bytes) -> None:
        """Replace a file's bytes in place (same length)."""
        start, end = self.file_range(file_id)
        if len(data) != end - start:
            raise RomLayoutError(f"file {file_id}: size change not supported in place")
        self.data[start:end] = data

    def overlay_file_id(self, overlay: int) -> int:
        table, size = self.u32(_OVT9_OFFSET), self.u32(_OVT9_SIZE)
        if overlay * 32 >= size:
            raise RomLayoutError(f"overlay {overlay} not in the overlay table")
        return self.u32(table + overlay * 32 + 0x18)

    def _used_end(self) -> int:
        return self.u32(_USED_SIZE)

    def _append(self, payload: bytes) -> int:
        start = (self._used_end() + ROM_ALIGN - 1) & ~(ROM_ALIGN - 1)
        end = start + len(payload)
        if end > len(self.data):
            raise RomLayoutError("no free space left at the end of the ROM")
        if any(byte != 0xFF for byte in self.data[start:end]) and any(self.data[start:end]):
            raise RomLayoutError("the space after the ROM's used size is not empty")
        self.data[start:end] = payload
        self.set_u32(_USED_SIZE, end)
        return start

    def _regions(self) -> list[tuple[int, int, str, int]]:
        """Every region the header or file table points at: (start, end, kind, id)."""
        regions = [
            (self.u32(_ARM7_OFFSET), self.u32(_ARM7_OFFSET) + self.u32(_ARM7_SIZE), "arm7", 0),
            (self.u32(_FNT_OFFSET), self.u32(_FNT_OFFSET) + self.u32(_FNT_SIZE), "fnt", 0),
            (self.u32(_FAT_OFFSET), self.u32(_FAT_OFFSET) + self.u32(_FAT_SIZE), "fat", 0),
            (self.u32(_OVT9_OFFSET), self.u32(_OVT9_OFFSET) + self.u32(_OVT9_SIZE), "ovt9", 0),
            (self.u32(_OVT7_OFFSET), self.u32(_OVT7_OFFSET) + self.u32(_OVT7_SIZE), "ovt7", 0),
        ]
        if self.u32(_BANNER_OFFSET):
            regions.append((self.u32(_BANNER_OFFSET), self.u32(_BANNER_OFFSET) + 0x840, "banner", 0))
        for file_id in range(self.file_count()):
            start, end = self.file_range(file_id)
            regions.append((start, end, "file", file_id))
        return [region for region in regions if region[1] > region[0]]

    def _move(self, kind: str, ident: int, start: int, end: int) -> None:
        new_start = self._append(bytes(self.data[start:end]))
        if kind == "file":
            self.set_u32(self.u32(_FAT_OFFSET) + 8 * ident, new_start)
            self.set_u32(self.u32(_FAT_OFFSET) + 8 * ident + 4, new_start + (end - start))
        elif kind == "ovt9":
            self.set_u32(_OVT9_OFFSET, new_start)
        elif kind == "ovt7":
            self.set_u32(_OVT7_OFFSET, new_start)
        else:
            raise RomLayoutError(f"moving the {kind} region is not supported")
        self.data[start:end] = b"\xFF" * (end - start)

    def clear_space_after_arm9(self, needed_end: int) -> list[str]:
        """Move whatever starts before `needed_end` (after ARM9) to the end of the ROM."""
        arm9_start = self.u32(_ARM9_OFFSET)
        moved = []
        for start, end, kind, ident in sorted(self._regions()):
            if start < arm9_start or start >= needed_end:
                continue
            self._move(kind, ident, start, end)
            moved.append(f"{kind} {ident}" if kind == "file" else kind)
        return moved

    def add_arm9_autoload(self, destination: int, payload: bytes) -> list[str]:
        """Append an autoload block that the boot code copies to `destination`."""
        if destination % 4 or len(payload) % 4:
            raise RomLayoutError("autoload blocks must be word aligned")
        arm9_start, arm9_size = self.u32(_ARM9_OFFSET), self.u32(_ARM9_SIZE)
        footer = bytes(self.data[arm9_start + arm9_size:arm9_start + arm9_size + 12])
        if footer[:4] != NITROCODE[:4]:
            raise RomLayoutError("ARM9 footer not found after the ARM9 binary")
        # A compressed ARM9 (HeartGold, SoulSilver) is written back decompressed, with its
        # compressed flag cleared: the boot code then skips decompression and runs it as is.
        arm9 = self.arm9_code
        params = read_module_params(arm9)
        if params.autoload_list_end != MAIN_RAM + len(arm9):
            raise RomLayoutError("the autoload list is not at the end of ARM9")
        for block in read_autoload_blocks(arm9):
            if block.destination < destination + len(payload) and destination < block.destination + block.size + block.bss_size:
                raise RomLayoutError("the new autoload block overlaps an existing one")

        list_offset = params.autoload_list_start - MAIN_RAM
        old_list = arm9[list_offset:]
        new_list = old_list + struct.pack("<III", destination, len(payload), 0)
        new_arm9 = bytearray(arm9[:list_offset] + payload + new_list)
        new_list_start = params.autoload_list_start + len(payload)
        struct.pack_into("<II", new_arm9, params.offset, new_list_start, new_list_start + len(new_list))

        needed_end = arm9_start + len(new_arm9) + len(footer)
        moved = self.clear_space_after_arm9(needed_end)
        self.data[arm9_start:arm9_start + len(new_arm9)] = new_arm9
        self.data[arm9_start + len(new_arm9):needed_end] = footer
        self.set_u32(_ARM9_SIZE, len(new_arm9))
        return moved

    def finalize(self) -> bytes:
        struct.pack_into("<H", self.data, HEADER_CRC_SPAN, crc16_nintendo(bytes(self.data[:HEADER_CRC_SPAN])))
        return bytes(self.data)
