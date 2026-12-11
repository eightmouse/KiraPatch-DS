#!/usr/bin/env python3
"""Run retail Gen 4 Pokemon generation code directly on a CPU emulator.

The Gen 4 counterpart of KiraPatch's `gen3_cpu.py`. It loads the ARM9
binary, its autoload sections and the field overlays of a clean ROM into
Unicorn, sets the RNG state, calls the game's own functions at their real
addresses, and decodes the Pokemon they write.

A DS game reads its data (base stats, EXP tables, names) from files on the
cartridge and takes memory from a heap. Both are served here at the lowest
level that keeps the game's own code in charge:

- the five Nitro SDK file calls (init, open, seek, read, close) read from the
  ROM's own file table, so the game's NARC and message code runs unchanged;
- the three heap calls (alloc, alloc-at-end, free) use a simple bump
  allocator.

This is a CPU, not a DS: no interrupts, no ARM7, no timing. It is for
checking what the generation code does for a given RNG state, quickly and
deterministically.

Requires the pinned `unicorn` package (see requirements-tooling.txt).
"""
from __future__ import annotations

import dataclasses
import hashlib
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc, UcError
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
DUMPS = ROOT / '.nds'

MASK32 = 0xFFFFFFFF
LCG_MUL = 0x41C64E6D
LCG_ADD = 0x6073

MAIN_RAM = 0x02000000
MAIN_RAM_SIZE = 0x400000
ITCM = 0x01FF8000
ITCM_SIZE = 0x8000
DTCM = 0x027E0000
DTCM_SIZE = 0x4000
IO = 0x04000000
IO_SIZE = 0x10000

# Harness heap and stack sit in the game's own heap range, below 0x023C8000:
# the space above it is where the patch's code lives.
HEAP_START = 0x02280000
HEAP_END = 0x023A0000
STACK_TOP = 0x023C0000
RETURN_SENTINEL = 0x023FFF00  # never executed: emulation stops when PC reaches it

T_BIT = 0x20
POKEMON_SIZE = 0xEC
BOX_SIZE = 0x88


def lcg_next(state: int) -> int:
    return (state * LCG_MUL + LCG_ADD) & MASK32


def lcg_rand(state: int) -> tuple[int, int]:
    """Advance once; return (new state, the 16-bit value LCRandom gives)."""
    state = lcg_next(state)
    return state, state >> 16


@dataclass(frozen=True)
class GameSymbols:
    """Addresses in one exact ROM revision. Verified against its bytes."""
    name: str
    sha1: str
    overlays: tuple[int, ...]
    rng_state: int
    lc_random: int
    fs_init_file: int
    fs_open_file: int
    fs_seek_file: int
    fs_read_file: int
    fs_close_file: int
    heap_alloc: int
    heap_alloc_at_end: int
    heap_free: int
    assert_fail: int
    create_mon: int
    create_box_mon: int
    create_mon_with_nature: int
    wild_create_mon: int  # overlay 6: nature (Synchronize, Cute Charm), PID loop, IVs
    wild_encounter: int   # overlay 6: slot, level, repel check, then wild_create_mon
    add_wild_to_battle: int  # overlay 6: held item, Unown/Burmy form, then into the battle party


DIAMOND_EU_REV5 = GameSymbols(
    name='Pokemon - Diamond Version (Europe) (Rev 5)',
    sha1='66d2fbfb0dbc1f86a3d726971196989b950092bc',
    overlays=(5, 6),
    rng_state=0x021C4D48,
    lc_random=0x0201B9EC,
    fs_init_file=0x020D1C94,
    fs_open_file=0x020D1944,
    fs_seek_file=0x020D17A0,
    fs_read_file=0x020D180C,
    fs_close_file=0x020D18FC,
    heap_alloc=0x02016998,
    heap_alloc_at_end=0x020169D8,
    heap_free=0x02016A18,
    assert_fail=0x02020C2C,
    create_mon=0x02066ACC,
    create_box_mon=0x02066B64,
    create_mon_with_nature=0x02066D90,
    wild_create_mon=0x0223C968,
    wild_encounter=0x0223CA6C,
    add_wild_to_battle=0x0223D1BC,
)

KNOWN_SYMBOLS = (DIAMOND_EU_REV5,)


@lru_cache(maxsize=None)
def _dumps_by_sha1() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for path in sorted(DUMPS.glob('*')):
        if path.is_file() and path.suffix.lower() in ('.nds', '.srl'):
            found.setdefault(hashlib.sha1(path.read_bytes()).hexdigest(), path)
    return found


# Pearl: the same code, except overlay 6's wild functions sit 12 bytes later
# (matched function by function, src/kirapatch_ds/symbol_map.py).
PEARL_EU_REV5 = dataclasses.replace(
    DIAMOND_EU_REV5,
    name='Pokemon - Pearl Version (Europe) (Rev 5)',
    sha1='b5652db288c75417de159d93d297689c885dbbd1',
    wild_create_mon=DIAMOND_EU_REV5.wild_create_mon + 0xC,
    wild_encounter=DIAMOND_EU_REV5.wild_encounter + 0xC,
    add_wild_to_battle=DIAMOND_EU_REV5.add_wild_to_battle + 0xC,
)


def _platinum() -> GameSymbols:
    """Platinum: every address from the hook's table (tools/map_game.py)."""
    import sys as _sys
    _sys.path.insert(0, str(ROOT / 'src'))
    from kirapatch_ds.diamond_wild import PLATINUM_EU
    fields = {k: PLATINUM_EU.at(v) for k, v in vars(DIAMOND_EU_REV5).items()
              if isinstance(v, int) and 0x02000000 <= v < 0x02400000}
    return dataclasses.replace(DIAMOND_EU_REV5, name=PLATINUM_EU.name, sha1=PLATINUM_EU.sha1, **fields)


# HeartGold / SoulSilver: ARM9 from tools/map_game.py (FS functions through the file loaders'
# calls), overlay 2 from pret's pokeheartgold (src/field/encounter_check.c). The three wild_*
# fields name HG/SS's own functions (Diamond's generate_wild() doesn't apply to them).
HEARTGOLD_EU = GameSymbols(
    name='Pokemon - HeartGold Version (Europe)',
    sha1='eb47ab4ba0326ae842135f62c7ec68cf85c9785f',
    overlays=(2, 24),               # field encounters; the Bug-Catching Contest
    rng_state=0x021D15A8,
    lc_random=0x0201FD44,
    fs_init_file=0x020D7F98,
    fs_open_file=0x020D8278,
    fs_seek_file=0x020D83DC,
    fs_read_file=0x020D83CC,
    fs_close_file=0x020D82C0,
    heap_alloc=0x0201AA8C,
    heap_alloc_at_end=0x0201AACC,
    heap_free=0x0201AB0C,
    assert_fail=0x0202551C,
    create_mon=0x0206DE38,
    create_box_mon=0x0206DED0,
    create_mon_with_nature=0x0206E108,
    wild_create_mon=0x02247A18,     # generateWildNonShinyAndAddToParty
    wild_encounter=0x02247B64,      # FieldSystem_GenerateRegularEncounter
    add_wild_to_battle=0x0224855C,  # addGeneratedMonToBattleSetupParty
)
SOULSILVER_EU = dataclasses.replace(HEARTGOLD_EU, name='Pokemon - SoulSilver Version (Europe)',
                                    sha1='27a25c23aa1c0ecabe48a30a004b96c9dbc97730')

SYMBOLS = {'diamond': DIAMOND_EU_REV5, 'pearl': PEARL_EU_REV5, 'platinum': _platinum(),
           'heartgold': HEARTGOLD_EU, 'soulsilver': SOULSILVER_EU}


def _us_releases() -> dict[str, GameSymbols]:
    """The US dumps: the EU symbols under their own checksums (their code is byte for byte the EU code)."""
    import sys as _sys
    _sys.path.insert(0, str(ROOT / 'src'))
    from kirapatch_ds import diamond_wild as dw
    return {g.key: dataclasses.replace(SYMBOLS[g.key.removesuffix('-us')], name=g.name, sha1=g.sha1)
            for g in dw.GAMES.values() if g.key.endswith('-us')}


SYMBOLS.update(_us_releases())


def find_rom(symbols: GameSymbols = DIAMOND_EU_REV5) -> Path:
    """A clean dump in .nds/ with this revision's SHA-1; file names don't matter."""
    try:
        return _dumps_by_sha1()[symbols.sha1]
    except KeyError:
        raise SystemExit(f'no dump with SHA-1 {symbols.sha1} in {DUMPS}') from None


class NitroFiles:
    """The ROM's file name table and file allocation table, by path."""

    def __init__(self, rom: bytes):
        self.rom = rom
        fnt_off, _fnt_size, fat_off, _fat_size = struct.unpack_from('<IIII', rom, 0x40)
        self.fat_off = fat_off
        self.paths: dict[str, int] = {}
        self._walk(fnt_off, 0xF000, '')

    def _walk(self, fnt: int, dir_id: int, prefix: str) -> None:
        sub_off, first_id, _ = struct.unpack_from('<IHH', self.rom, fnt + (dir_id & 0xFFF) * 8)
        pos, file_id = fnt + sub_off, first_id
        while True:
            length = self.rom[pos]
            pos += 1
            if length == 0:
                return
            name = self.rom[pos:pos + (length & 0x7F)].decode('ascii')
            pos += length & 0x7F
            if length & 0x80:
                child = struct.unpack_from('<H', self.rom, pos)[0]
                pos += 2
                self._walk(fnt, child, f'{prefix}{name}/')
            else:
                self.paths[f'{prefix}{name}'] = file_id
                file_id += 1

    def data(self, path: str) -> bytes:
        file_id = self.paths[path.lstrip('/')]
        start, end = struct.unpack_from('<II', self.rom, self.fat_off + 8 * file_id)
        return self.rom[start:end]


@dataclass(frozen=True)
class GeneratedMon:
    pid: int
    species: int
    ot_id: int
    ivs: tuple[int, int, int, int, int, int]  # HP, Atk, Def, Spe, SpA, SpD
    ability: int
    level: int
    raw: bytes

    @property
    def nature(self) -> int:
        return self.pid % 25

    @property
    def tid(self) -> int:
        return self.ot_id & 0xFFFF

    @property
    def sid(self) -> int:
        return self.ot_id >> 16

    @property
    def shiny_value(self) -> int:
        return (self.tid ^ self.sid ^ (self.pid & 0xFFFF) ^ (self.pid >> 16)) & 0xFFFF

    @property
    def is_shiny(self) -> bool:
        return self.shiny_value < 8


# Gen 4 block order: position i holds block ORDER[s][i], s = ((pid >> 13) & 31) % 24.
_ORDERS = ('ABCD', 'ABDC', 'ACBD', 'ACDB', 'ADBC', 'ADCB', 'BACD', 'BADC', 'BCAD', 'BCDA', 'BDAC',
           'BDCA', 'CABD', 'CADB', 'CBAD', 'CBDA', 'CDAB', 'CDBA', 'DABC', 'DACB', 'DBAC', 'DBCA',
           'DCAB', 'DCBA')


def _crypt(data: bytes, seed: int) -> bytes:
    out = bytearray(data)
    for i in range(0, len(out), 2):
        seed = lcg_next(seed)
        struct.pack_into('<H', out, i, struct.unpack_from('<H', out, i)[0] ^ (seed >> 16))
    return bytes(out)


def decode_pokemon(raw: bytes) -> GeneratedMon:
    """Decrypt and unshuffle a 236-byte party Pokemon (PKHeX's .pk4 layout plus party data)."""
    pid, _flags, checksum = struct.unpack_from('<IHH', raw, 0)
    blocks = _crypt(raw[8:BOX_SIZE], checksum)
    shuffled = _ORDERS[((pid >> 13) & 31) % 24]
    block = {name: blocks[32 * i:32 * i + 32] for i, name in enumerate(shuffled)}
    if sum(struct.unpack('<64H', blocks)) & 0xFFFF != checksum:
        raise ValueError('bad Pokemon checksum')
    a, b = block['A'], block['B']
    species, _item, ot_id = struct.unpack_from('<HHI', a, 0)
    ability = a[0x0D]
    iv_word = struct.unpack_from('<I', b, 0x10)[0]
    ivs = tuple((iv_word >> (5 * i)) & 31 for i in range(6))
    party = _crypt(raw[BOX_SIZE:POKEMON_SIZE], pid)
    level = party[4]
    return GeneratedMon(pid, species, ot_id, ivs, ability, level, bytes(raw))  # type: ignore[arg-type]


class DsCpuError(RuntimeError):
    pass


class DsCpu:
    """ARM9 + field overlays of one clean ROM, on Unicorn."""

    def __init__(self, rom: Path | str | bytes | None = None, symbols: GameSymbols = DIAMOND_EU_REV5,
                 *, patched: bool = False):
        """`patched=True` accepts a ROM built from this revision (no checksum check)."""
        if rom is None:
            rom = find_rom(symbols)
        self.rom = rom if isinstance(rom, bytes) else Path(rom).read_bytes()
        if not patched and hashlib.sha1(self.rom).hexdigest() != symbols.sha1:
            raise DsCpuError(f'ROM is not {symbols.name}')
        self.sym = symbols
        self.files = NitroFiles(self.rom)
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        for base, size in ((ITCM, ITCM_SIZE), (MAIN_RAM, MAIN_RAM_SIZE), (DTCM, DTCM_SIZE), (IO, IO_SIZE)):
            self.uc.mem_map(base, size)
        self._image = self._build_image()
        self._hle = {
            symbols.fs_init_file: self._fs_init,
            symbols.fs_open_file: self._fs_open,
            symbols.fs_seek_file: self._fs_seek,
            symbols.fs_read_file: self._fs_read,
            symbols.fs_close_file: self._fs_close,
            symbols.heap_alloc: self._heap_alloc,
            symbols.heap_alloc_at_end: self._heap_alloc_at_end,
            symbols.heap_free: self._heap_free,
            symbols.assert_fail: self._assert_fail,
        }
        for address in self._hle:
            self.uc.hook_add(UC_HOOK_CODE, self._on_hle, begin=address, end=address)
        self.reset_ram()

    def hle(self, address: int, handler) -> None:
        """Replace the game function at `address` by `handler()` (its result goes to r0)."""
        if address not in self._hle:
            self.uc.hook_add(UC_HOOK_CODE, self._on_hle, begin=address, end=address)
        self._hle[address] = handler

    def arg(self, n: int) -> int:
        """Argument n (0-3) of the function a stand-in replaces."""
        return self._arg(n)

    # Memory image ---------------------------------------------------------

    def _build_image(self) -> list[tuple[int, bytes]]:
        import sys as _sys
        _sys.path.insert(0, str(ROOT / 'src'))
        from kirapatch_ds.rom_layout import RomImage, read_module_params
        image_rom = RomImage(self.rom)
        if struct.unpack_from('<I', self.rom, 0x28)[0] != MAIN_RAM:
            raise DsCpuError('unexpected ARM9 load address')
        arm9 = image_rom.arm9_code            # decompressed if the game compresses it (HeartGold, SoulSilver)
        params = read_module_params(arm9)
        image = [(MAIN_RAM, arm9)]
        src = params.autoload_start
        for entry in range(params.autoload_list_start, params.autoload_list_end, 12):
            dest, size, bss = struct.unpack_from('<III', arm9, entry - MAIN_RAM)
            image.append((dest, arm9[src - MAIN_RAM:src - MAIN_RAM + size] + bytes(bss)))
            src += size
        image.append((params.static_bss_start, bytes(params.static_bss_end - params.static_bss_start)))

        ovt_off, ovt_size = struct.unpack_from('<II', self.rom, 0x50)
        for index in self.sym.overlays:
            if index * 32 >= ovt_size:
                raise DsCpuError(f'overlay {index} not in table')
            _id, ram, ram_size, bss_size = struct.unpack_from('<4I', self.rom, ovt_off + index * 32)
            _ram, code = image_rom.overlay_code(index)
            image.append((ram, code + bytes(ram_size - len(code)) + bytes(bss_size)))
        return image

    def reset_ram(self) -> None:
        """Fresh RAM: code and data as loaded, BSS zeroed, empty heap, no open files."""
        self.uc.mem_write(MAIN_RAM, bytes(MAIN_RAM_SIZE))
        self.uc.mem_write(DTCM, bytes(DTCM_SIZE))
        self.uc.mem_write(ITCM, bytes(ITCM_SIZE))
        for address, data in self._image:
            self.uc.mem_write(address, data)
        self._heap_top = HEAP_START
        self._heap_bottom = HEAP_END
        self._files: dict[int, list] = {}

    def read(self, address: int, size: int) -> bytes:
        return bytes(self.uc.mem_read(address, size))

    def write(self, address: int, data: bytes) -> None:
        self.uc.mem_write(address, data)

    def read_u32(self, address: int) -> int:
        return struct.unpack('<I', self.read(address, 4))[0]

    def write_u32(self, address: int, value: int) -> None:
        self.write(address, struct.pack('<I', value & MASK32))

    @property
    def rng(self) -> int:
        return self.read_u32(self.sym.rng_state)

    @rng.setter
    def rng(self, state: int) -> None:
        self.write_u32(self.sym.rng_state, state)

    def heap_mark(self) -> tuple[int, int]:
        return self._heap_top, self._heap_bottom

    def heap_release(self, mark: tuple[int, int]) -> None:
        """Free everything allocated since `mark` (the game's frees are ignored)."""
        self._heap_top, self._heap_bottom = mark

    def alloc(self, size: int) -> int:
        address = self._heap_top
        self._heap_top = (self._heap_top + size + 3) & ~3
        if self._heap_top > self._heap_bottom:
            raise DsCpuError('harness heap exhausted')
        self.write(address, bytes(size))
        return address

    # Calls ----------------------------------------------------------------

    def call(self, function: int, *args: int, max_instructions: int = 20_000_000,
             watch: dict[int, object] | None = None) -> int:
        """Call a Thumb game function and return r0.

        `watch` maps code addresses to callbacks run (with this DsCpu) each time
        that address is reached; they observe and don't change control flow.
        """
        uc = self.uc
        watch_hooks = [uc.hook_add(UC_HOOK_CODE, lambda _uc, _a, _s, cb: cb(self), user_data=callback,
                                   begin=address, end=address)
                       for address, callback in (watch or {}).items()]
        try:
            return self._call(function, args, max_instructions)
        finally:
            for hook in watch_hooks:
                uc.hook_del(hook)

    def _call(self, function: int, args: tuple[int, ...], max_instructions: int) -> int:
        uc = self.uc
        sp = STACK_TOP
        stack_args = list(args[4:])
        sp -= 4 * len(stack_args)
        for i, value in enumerate(stack_args):
            self.write_u32(sp + 4 * i, value)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args[:4]):
            uc.reg_write(reg, value & MASK32)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, RETURN_SENTINEL)
        pc = function | 1
        self._budget = max_instructions
        while True:
            thumb = pc & 1
            cpsr = uc.reg_read(UC_ARM_REG_CPSR)
            uc.reg_write(UC_ARM_REG_CPSR, (cpsr | T_BIT) if thumb else (cpsr & ~T_BIT))
            self._pending = None
            try:
                uc.emu_start(pc, RETURN_SENTINEL, count=self._budget)
            except UcError as exc:
                at = uc.reg_read(UC_ARM_REG_PC)
                raise DsCpuError(f'CPU fault at {at:#010x}: {exc}') from None
            if self._pending is None:
                if uc.reg_read(UC_ARM_REG_PC) != RETURN_SENTINEL:
                    raise DsCpuError(f'instruction budget ran out at {uc.reg_read(UC_ARM_REG_PC):#010x}')
                return uc.reg_read(UC_ARM_REG_R0)
            handler = self._pending
            result = handler()
            if result is not None:
                uc.reg_write(UC_ARM_REG_R0, result & MASK32)
            pc = uc.reg_read(UC_ARM_REG_LR)
            if pc == RETURN_SENTINEL:
                return uc.reg_read(UC_ARM_REG_R0)

    def _on_hle(self, uc, address, _size, _data) -> None:
        self._pending = self._hle[address]
        uc.emu_stop()

    def _arg(self, n: int) -> int:
        return self.uc.reg_read((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)[n])

    # High-level replacements ----------------------------------------------

    def _fs_init(self) -> None:
        self._files.pop(self._arg(0), None)

    def _fs_open(self) -> int:
        handle, path_ptr = self._arg(0), self._arg(1)
        raw = self.read(path_ptr, 128)
        path = raw[:raw.index(0)].decode('ascii')
        try:
            self._files[handle] = [self.files.data(path), 0]
        except KeyError:
            return 0
        return 1

    def _fs_seek(self) -> int:
        handle, offset, whence = self._arg(0), self._arg(1), self._arg(2)
        data, pos = self._files[handle]
        offset = offset - (1 << 32) if offset & 0x80000000 else offset
        base = (0, pos, len(data))[whence]
        self._files[handle][1] = max(0, min(len(data), base + offset))
        return 1

    def _fs_read(self) -> int:
        handle, dest, length = self._arg(0), self._arg(1), self._arg(2)
        data, pos = self._files[handle]
        chunk = data[pos:pos + length]
        self.write(dest, chunk)
        self._files[handle][1] = pos + len(chunk)
        return len(chunk)

    def _fs_close(self) -> int:
        self._files.pop(self._arg(0), None)
        return 1

    def _heap_alloc(self) -> int:
        return self.alloc(self._arg(1))

    def _heap_alloc_at_end(self) -> int:
        size = (self._arg(1) + 3) & ~3
        self._heap_bottom -= size
        if self._heap_bottom < self._heap_top:
            raise DsCpuError('harness heap exhausted')
        self.write(self._heap_bottom, bytes(size))
        return self._heap_bottom

    def _heap_free(self) -> None:
        return None

    def _assert_fail(self) -> None:
        raise DsCpuError(f'game assertion failed (called from {self.uc.reg_read(UC_ARM_REG_LR):#010x})')

    # Generation -------------------------------------------------------------

    def create_mon_with_nature(self, seed: int, species: int, level: int, nature: int,
                               fixed_iv: int = 32) -> tuple[GeneratedMon, int]:
        """The game's CreateMonWithNature from RNG state `seed`; returns (mon, RNG state after)."""
        mark = self.heap_mark()
        try:
            mon = self.alloc(POKEMON_SIZE)
            self.rng = seed
            self.call(self.sym.create_mon_with_nature, mon, species, level, fixed_iv, nature)
            return decode_pokemon(self.read(mon, POKEMON_SIZE)), self.rng
        finally:
            self.heap_release(mark)

    def create_mon(self, seed: int, species: int, level: int, *, fixed_iv: int = 32,
                   fixed_pid: int | None = None, ot_id_type: int = 0, ot_id: int = 0) -> tuple[GeneratedMon, int]:
        """The game's CreateMon from RNG state `seed`; returns (mon, RNG state after)."""
        mark = self.heap_mark()
        try:
            mon = self.alloc(POKEMON_SIZE)
            self.rng = seed
            self.call(self.sym.create_mon, mon, species, level, fixed_iv,
                      int(fixed_pid is not None), fixed_pid or 0, ot_id_type, ot_id)
            return decode_pokemon(self.read(mon, POKEMON_SIZE)), self.rng
        finally:
            self.heap_release(mark)

    def make_mon(self, species: int, level: int, pid: int, *, tid: int = 0, sid: int = 0) -> int:
        """A Pokemon built by the game's CreateMon with a fixed PID; returns its address.

        The RNG state is restored afterwards, so building a lead doesn't move it.
        """
        saved = self.rng
        mon = self.alloc(POKEMON_SIZE)
        self.call(self.sym.create_mon, mon, species, level, 32, 1, pid, 1, ((sid & 0xFFFF) << 16) | (tid & 0xFFFF))
        self.rng = saved
        return mon

    def make_party(self) -> int:
        party = self.alloc(8 + 6 * POKEMON_SIZE)
        self.write_u32(party, 6)
        return party

    def generate_wild(self, seed: int, table: list[tuple[int, int, int]], *, tid: int, sid: int,
                      lead: int, lead_ability: int, lead_is_egg: bool = False, kind: int = 0,
                      repel: bool = False, ignore_lead_level: bool = False, battler: int = 1,
                      rod: int = 1, watch: dict | None = None, max_instructions: int = 20_000_000) -> WildResult:
        """The game's wild encounter (overlay 6) from RNG state `seed`.

        `table` is the 12 encounter slots as (species, min level, max level);
        grass slots use min level. `kind` is 0 grass, 1 surfing, 2 fishing.
        `lead` is the address of the party's first Pokemon (see create_mon).
        `rod` (fishing only) is 0 Old Rod, 1 Good Rod, 2 Super Rod.
        `battler` is 1 for a single battle, 3 for the second Pokemon of a double.
        `watch` adds code hooks ({address: callback(cpu)}) for the call.
        """
        if len(table) != 12:
            raise ValueError('an encounter table has 12 slots')
        mark = self.heap_mark()
        self._wild_budget = max_instructions
        try:
            return self._generate_wild(seed, table, tid, sid, lead, lead_ability, lead_is_egg, kind,
                                       repel, ignore_lead_level, battler, rod, watch or {})
        finally:
            self.heap_release(mark)

    def _generate_wild(self, seed, table, tid, sid, lead, lead_ability, lead_is_egg, kind, repel,
                       ignore_lead_level, battler, rod, watch) -> WildResult:
        slots = self.alloc(12 * 8)
        for i, (species, low, high) in enumerate(table):
            self.write(slots + 8 * i, struct.pack('<IHH', species, low, high))
        params = self.alloc(0x14)
        self.write(params, struct.pack('<IIIBBB', ((sid & 0xFFFF) << 16) | (tid & 0xFFFF), int(repel),
                                       int(ignore_lead_level), self._level_of(lead),
                                       int(lead_is_egg), lead_ability))
        party = self.make_party()
        battle = self.alloc(0x40)
        for slot in range(4):
            self.write_u32(battle + 4 + 4 * slot, party)

        created: dict[str, int] = {}

        def at_create(cpu: DsCpu) -> None:
            created['seed'] = cpu.rng

        def at_add(cpu: DsCpu) -> None:
            created['after_ivs'] = cpu.rng

        self.rng = seed
        made = self.call(self.sym.wild_encounter, lead, rod if kind == 2 else 0xFF, params, slots, kind, battler, battle,
                         watch={self.sym.wild_create_mon: at_create, self.sym.add_wild_to_battle: at_add, **watch},
                         max_instructions=self._wild_budget)
        after = self.rng
        if not made or self.read_u32(party + 4) == 0:
            return WildResult(None, after, created.get('seed'), created.get('after_ivs'))
        mon = decode_pokemon(self.read(party + 8, POKEMON_SIZE))
        return WildResult(mon, after, created['seed'], created['after_ivs'])

    def _level_of(self, mon_address: int) -> int:
        return decode_pokemon(self.read(mon_address, POKEMON_SIZE)).level


@dataclass(frozen=True)
class WildResult:
    mon: GeneratedMon | None  # None: the encounter was cancelled (repel, Intimidate, Keen Eye)
    rng_after: int            # RNG state when the encounter function returned
    rng_at_create: int | None  # RNG state when the nature/PID/IV step began
    rng_after_ivs: int | None  # RNG state when the Pokemon was handed to the battle


# Reference model of the same code, for checking the harness. --------------

def model_create_mon_with_nature(seed: int, nature: int) -> tuple[int, tuple[int, ...], int]:
    """PID loop then IVs, as in pokediamond's CreateMonWithNature + CreateBoxMon."""
    state = seed
    while True:
        state, low = lcg_rand(state)
        state, high = lcg_rand(state)
        pid = low | (high << 16)
        if pid % 25 == nature:
            break
    state, iv1 = lcg_rand(state)
    state, iv2 = lcg_rand(state)
    ivs = (iv1 & 31, (iv1 >> 5) & 31, (iv1 >> 10) & 31, iv2 & 31, (iv2 >> 5) & 31, (iv2 >> 10) & 31)
    return pid, ivs, state


GRASS_SLOT_LIMITS = (20, 40, 50, 60, 70, 80, 85, 90, 94, 98, 99, 100)


def model_grass_no_lead_ability(seed: int, table: list[tuple[int, int, int]]) -> tuple[int, int, int, tuple[int, ...], int]:
    """Method J grass encounter, lead without a relevant ability.

    Returns (slot, species, pid, ivs, RNG state after the IVs).
    """
    state, value = lcg_rand(seed)
    percent = value // 656
    slot = next(i for i, limit in enumerate(GRASS_SLOT_LIMITS) if percent < limit)
    state, value = lcg_rand(state)
    nature = value // 0xA3E
    pid, ivs, state = model_create_mon_with_nature(state, nature)
    return slot, table[slot][0], pid, ivs, state
