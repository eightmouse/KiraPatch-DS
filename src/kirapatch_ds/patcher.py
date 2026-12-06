from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from .nds import NdsHeader, NdsRom, load_nds_rom
from .profiles import PatchProfile, match_patch_profile

BASE_SHINY_ONE_IN = 8192.0
MAX_CANONICAL_REROLL_ATTEMPTS = 1024
NDS_ARM9_SIZE_OFFSET = 0x02C
NDS_HEADER_CRC_OFFSET = 0x15E
THUMB_BL_MIN_DELTA = -0x400000
THUMB_BL_MAX_DELTA = 0x3FFFFE
THUMB_B_MIN_DELTA = -2048
THUMB_B_MAX_DELTA = 2046
THUMB_BCOND_MIN_DELTA = -256
THUMB_BCOND_MAX_DELTA = 254


class PatchNotSupportedError(RuntimeError):
    pass


@dataclass(frozen=True)
class PatchRequest:
    input_rom: Path
    output_rom: Path
    odds: int
    overwrite_output: bool = False
    caller_return_allowlist: tuple[int, ...] = ()
    level_override: int | None = None


@dataclass(frozen=True)
class PatchContext:
    rom: NdsRom
    profile: PatchProfile
    request: PatchRequest


@dataclass(frozen=True)
class CanonicalOddsPlan:
    requested_odds: int
    reroll_attempts: int
    extra_rerolls: int
    effective_one_in: float
    reroll_capped: bool = False


@dataclass(frozen=True)
class PatchResult:
    context: PatchContext
    output_rom: Path
    plan: CanonicalOddsPlan
    modified: bool
    changes: tuple[str, ...]


class ThumbPatchBuilder:
    def __init__(self) -> None:
        self.data = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[str, int, object, object | None]] = []

    @property
    def offset(self) -> int:
        return len(self.data)

    def label(self, name: str) -> None:
        self.labels[name] = self.offset

    def emit_halfword(self, value: int) -> None:
        self.data += int(value & 0xFFFF).to_bytes(2, "little")

    def emit_word(self, value: int) -> None:
        self.data += int(value & 0xFFFFFFFF).to_bytes(4, "little")

    def align(self, alignment: int, fill_halfword: int = 0x46C0) -> None:
        while self.offset % alignment:
            self.emit_halfword(fill_halfword)

    def emit_bl(self, target: str | int) -> None:
        position = self.offset
        self.data += b"\x00\x00\x00\x00"
        self.fixups.append(("bl", position, target, None))

    def emit_b(self, target: str | int) -> None:
        position = self.offset
        self.emit_halfword(0)
        self.fixups.append(("b", position, target, None))

    def emit_b_cond(self, condition: str, target: str | int) -> None:
        position = self.offset
        self.emit_halfword(0)
        self.fixups.append(("bcond", position, target, condition))

    def emit_ldr_literal(self, rd: int, target: str | int) -> None:
        position = self.offset
        self.emit_halfword(0)
        self.fixups.append(("ldr_literal", position, target, rd))

    def build(self, base_address: int) -> bytes:
        data = bytearray(self.data)
        for kind, position, target, extra in self.fixups:
            target_address = self._resolve_target(base_address, target)
            if kind == "bl":
                data[position : position + 4] = encode_thumb_bl(base_address + position, target_address)
                continue
            if kind == "b":
                write_halfword(data, position, encode_thumb_b(base_address + position, target_address))
                continue
            if kind == "bcond":
                write_halfword(
                    data,
                    position,
                    encode_thumb_b_cond(base_address + position, target_address, str(extra)),
                )
                continue
            if kind == "ldr_literal":
                literal_base = (base_address + position + 4) & ~0x3
                delta = target_address - literal_base
                if delta < 0 or delta % 4 != 0 or delta // 4 > 0xFF:
                    raise ValueError(
                        f"Literal load at 0x{base_address + position:X} cannot reach 0x{target_address:X}."
                    )
                write_halfword(data, position, encode_thumb_ldr_literal(int(extra), delta // 4))
                continue
            raise ValueError(f"Unknown Thumb fixup kind: {kind}")
        return bytes(data)

    def _resolve_target(self, base_address: int, target: str | int) -> int:
        if isinstance(target, int):
            return target
        if target not in self.labels:
            raise ValueError(f"Unknown Thumb label: {target}")
        return base_address + self.labels[target]


def default_output_path(input_rom: Path, odds: int) -> Path:
    suffix = input_rom.suffix or ".nds"
    return input_rom.with_name(f"{input_rom.stem}.shiny_1in{odds}{suffix}")


def prepare_patch_context(request: PatchRequest) -> PatchContext:
    if request.odds <= 0:
        raise ValueError("--odds must be a positive integer.")

    rom = load_nds_rom(request.input_rom)
    profile = match_patch_profile(rom.fingerprint, rom.header)
    if profile is None:
        raise PatchNotSupportedError(
            "No patch profile exists yet for this ROM fingerprint. "
            "Inspect and catalog the dump first, then I can add support for this exact revision."
        )
    return PatchContext(rom=rom, profile=profile, request=request)


def build_canonical_plan(odds: int) -> CanonicalOddsPlan:
    if odds <= 0:
        raise ValueError("--odds must be a positive integer.")
    if odds > int(BASE_SHINY_ONE_IN):
        raise ValueError("Canonical reroll mode only supports odds from 1/1 up to 1/8192.")

    base_p = 1.0 / BASE_SHINY_ONE_IN
    target_p = 1.0 / float(odds)
    if target_p < base_p:
        raise ValueError("Canonical reroll mode cannot make odds rarer than the base game.")

    if target_p >= 1.0:
        uncapped_attempts = 65536
    else:
        raw_attempts = math.log1p(-target_p) / math.log1p(-base_p)
        lower = max(1, int(math.floor(raw_attempts)))
        upper = max(1, int(math.ceil(raw_attempts)))
        lower_p = 1.0 - ((1.0 - base_p) ** lower)
        upper_p = 1.0 - ((1.0 - base_p) ** upper)
        uncapped_attempts = lower if abs(lower_p - target_p) <= abs(upper_p - target_p) else upper

    reroll_attempts = min(uncapped_attempts, MAX_CANONICAL_REROLL_ATTEMPTS)
    effective_p = 1.0 - ((1.0 - base_p) ** reroll_attempts)
    effective_one_in = (1.0 / effective_p) if effective_p > 0 else 1.0
    return CanonicalOddsPlan(
        requested_odds=odds,
        reroll_attempts=reroll_attempts,
        extra_rerolls=max(0, reroll_attempts - 1),
        effective_one_in=effective_one_in,
        reroll_capped=reroll_attempts != uncapped_attempts,
    )


def crc16_nintendo(data: bytes, initial: int = 0xFFFF) -> int:
    crc = initial & 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
            crc &= 0xFFFF
    return crc


def read_halfword(data: bytes | bytearray, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "little")


def write_halfword(data: bytearray, offset: int, value: int) -> None:
    data[offset : offset + 2] = int(value & 0xFFFF).to_bytes(2, "little")


def write_word(data: bytearray, offset: int, value: int) -> None:
    data[offset : offset + 4] = int(value & 0xFFFFFFFF).to_bytes(4, "little")


def decode_thumb_bl(encoded: bytes, from_address: int) -> int:
    if len(encoded) != 4:
        raise ValueError("Thumb BL decoding requires exactly 4 bytes.")
    hw1 = int.from_bytes(encoded[:2], "little")
    hw2 = int.from_bytes(encoded[2:], "little")
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xF800) != 0xF800:
        raise ValueError(f"Expected Thumb BL encoding, found 0x{hw1:04X} 0x{hw2:04X}.")
    imm23 = ((hw1 & 0x07FF) << 12) | ((hw2 & 0x07FF) << 1)
    if hw1 & 0x0400:
        imm23 -= 1 << 23
    return (from_address + 4 + imm23) & 0xFFFFFFFF


def encode_thumb_bl(from_address: int, target_address: int) -> bytes:
    delta = target_address - (from_address + 4)
    if delta % 2 != 0:
        raise ValueError(f"Thumb BL target must be halfword aligned: 0x{target_address:X}")
    if delta < THUMB_BL_MIN_DELTA or delta > THUMB_BL_MAX_DELTA:
        raise ValueError(f"Thumb BL target is out of range: 0x{from_address:X} -> 0x{target_address:X}")
    imm23 = delta & ((1 << 23) - 1)
    hw1 = 0xF000 | ((imm23 >> 12) & 0x07FF)
    hw2 = 0xF800 | ((imm23 >> 1) & 0x07FF)
    return hw1.to_bytes(2, "little") + hw2.to_bytes(2, "little")


def encode_thumb_b(from_address: int, target_address: int) -> int:
    delta = target_address - (from_address + 4)
    if delta % 2 != 0:
        raise ValueError(f"Thumb B target must be halfword aligned: 0x{target_address:X}")
    if delta < THUMB_B_MIN_DELTA or delta > THUMB_B_MAX_DELTA:
        raise ValueError(f"Thumb B target is out of range: 0x{from_address:X} -> 0x{target_address:X}")
    return 0xE000 | ((delta >> 1) & 0x07FF)


def encode_thumb_b_cond(from_address: int, target_address: int, condition: str) -> int:
    condition_codes = {
        "eq": 0x0,
        "ne": 0x1,
        "hs": 0x2,
        "cs": 0x2,
        "lo": 0x3,
        "cc": 0x3,
        "mi": 0x4,
        "pl": 0x5,
        "hi": 0x8,
        "ls": 0x9,
        "ge": 0xA,
        "lt": 0xB,
        "gt": 0xC,
        "le": 0xD,
    }
    if condition not in condition_codes:
        raise ValueError(f"Unsupported Thumb condition code: {condition}")
    delta = target_address - (from_address + 4)
    if delta % 2 != 0:
        raise ValueError(f"Thumb conditional target must be halfword aligned: 0x{target_address:X}")
    if delta < THUMB_BCOND_MIN_DELTA or delta > THUMB_BCOND_MAX_DELTA:
        raise ValueError(
            f"Thumb conditional branch target is out of range: 0x{from_address:X} -> 0x{target_address:X}"
        )
    return 0xD000 | (condition_codes[condition] << 8) | ((delta >> 1) & 0xFF)


def encode_thumb_push(registers: list[int], *, include_lr: bool = False) -> int:
    return 0xB400 | (0x0100 if include_lr else 0) | _register_mask(registers)


def encode_thumb_pop(registers: list[int], *, include_pc: bool = False) -> int:
    return 0xBC00 | (0x0100 if include_pc else 0) | _register_mask(registers)


def encode_thumb_add_sub_sp(amount: int, *, subtract: bool) -> int:
    if amount % 4 != 0:
        raise ValueError("Thumb add/sub sp immediate must be a multiple of 4 bytes.")
    imm7 = amount // 4
    if not 0 <= imm7 <= 0x7F:
        raise ValueError(f"Thumb add/sub sp immediate is out of range: {amount}")
    return (0xB080 if subtract else 0xB000) | imm7


def encode_thumb_adds_imm3(rd: int, rs: int, imm3: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= rs <= 7 or not 0 <= imm3 <= 7:
        raise ValueError("Thumb adds imm3 only supports low registers and 3-bit immediates.")
    return 0x1C00 | ((imm3 & 0x7) << 6) | ((rs & 0x7) << 3) | (rd & 0x7)


def encode_thumb_mov_low(rd: int, rs: int) -> int:
    return encode_thumb_adds_imm3(rd, rs, 0)


def encode_thumb_mov_reg(rd: int, rs: int) -> int:
    if not 0 <= rd <= 15 or not 0 <= rs <= 15:
        raise ValueError("Thumb mov register only supports r0-r15.")
    return 0x4600 | ((rd & 0x8) << 4) | ((rs & 0xF) << 3) | (rd & 0x7)


def encode_thumb_bx(rs: int) -> int:
    if not 0 <= rs <= 15:
        raise ValueError("Thumb bx only supports r0-r15.")
    return 0x4700 | ((rs & 0xF) << 3)


def encode_thumb_cmp_imm8(rd: int, imm8: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= imm8 <= 0xFF:
        raise ValueError("Thumb cmp imm8 only supports low registers and 8-bit immediates.")
    return 0x2800 | (rd << 8) | imm8


def encode_thumb_cmp_reg(rdn: int, rm: int) -> int:
    if not 0 <= rdn <= 7 or not 0 <= rm <= 7:
        raise ValueError("Thumb cmp reg only supports low registers.")
    return 0x4280 | ((rm & 0x7) << 3) | (rdn & 0x7)


def encode_thumb_movs_imm8(rd: int, imm8: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= imm8 <= 0xFF:
        raise ValueError("Thumb movs imm8 only supports low registers and 8-bit immediates.")
    return 0x2000 | (rd << 8) | imm8


def encode_thumb_subs_imm8(rd: int, imm8: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= imm8 <= 0xFF:
        raise ValueError("Thumb subs imm8 only supports low registers and 8-bit immediates.")
    return 0x3800 | (rd << 8) | imm8


def encode_thumb_str_sp(rd: int, imm_words: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= imm_words <= 0xFF:
        raise ValueError("Thumb str [sp,#imm] only supports low registers and 8-bit word offsets.")
    return 0x9000 | (rd << 8) | imm_words


def encode_thumb_ldr_sp(rd: int, imm_words: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= imm_words <= 0xFF:
        raise ValueError("Thumb ldr [sp,#imm] only supports low registers and 8-bit word offsets.")
    return 0x9800 | (rd << 8) | imm_words


def encode_thumb_ldr_literal(rd: int, imm_words: int) -> int:
    if not 0 <= rd <= 7 or not 0 <= imm_words <= 0xFF:
        raise ValueError("Thumb ldr literal only supports low registers and 8-bit word offsets.")
    return 0x4800 | (rd << 8) | imm_words


def find_arm9_gap(header: NdsHeader) -> tuple[int, int]:
    arm9_end_rom = header.arm9_rom_offset + header.arm9_size
    candidates = [
        offset
        for offset in (
            header.arm9_overlay_offset,
            header.arm7_rom_offset,
            header.fnt_offset,
            header.fat_offset,
            header.arm7_overlay_offset,
            header.icon_banner_offset,
        )
        if offset and offset > arm9_end_rom
    ]
    if not candidates:
        raise NotImplementedError("This ROM does not expose a safe post-ARM9 gap for hook injection.")
    gap_end_rom = min(candidates)
    return header.arm9_size, gap_end_rom - arm9_end_rom


def resolve_arm9_hook_cave(
    *,
    rom_bytes: bytes | bytearray,
    header: NdsHeader,
    profile: PatchProfile,
) -> tuple[int, int, bool]:
    if profile.arm9_hook_cave_offset is not None and profile.arm9_hook_cave_size is not None:
        cave_offset = profile.arm9_hook_cave_offset
        cave_size = profile.arm9_hook_cave_size
        if cave_offset < 0 or cave_size <= 0 or cave_offset + cave_size > header.arm9_size:
            raise ValueError(f"Profile '{profile.slug}' has an invalid ARM9 hook cave definition.")
        cave_file_offset = header.arm9_rom_offset + cave_offset
        cave_bytes = rom_bytes[cave_file_offset : cave_file_offset + cave_size]
        if any(cave_bytes):
            raise ValueError(
                f"Profile '{profile.slug}' expected ARM9+0x{cave_offset:X}..0x{cave_offset + cave_size:X} to be zero-filled."
            )
        return cave_offset, cave_size, False
    cave_offset, cave_size = find_arm9_gap(header)
    return cave_offset, cave_size, True


def build_diamond_reroll_hook(
    *,
    cave_address: int,
    create_mon_core_address: int,
    shiny_check_wrapper_address: int,
    resume_address: int,
    extra_rerolls: int,
    caller_return_allowlist: tuple[int, ...] = (),
    level_override: int | None = None,
) -> bytes:
    if extra_rerolls < 0:
        raise ValueError("extra_rerolls cannot be negative.")
    if level_override is not None and not 1 <= level_override <= 100:
        raise ValueError("level_override must be between 1 and 100.")
    if level_override is not None and extra_rerolls > 0:
        raise NotImplementedError("level_override diagnostics currently only support base-odds marker hooks.")

    builder = ThumbPatchBuilder()
    if extra_rerolls > 0:
        builder.emit_halfword(encode_thumb_ldr_sp(0, 0))
        builder.emit_halfword(encode_thumb_cmp_imm8(0, 0))
        builder.emit_b_cond("ne", "skip_rerolls")
        if caller_return_allowlist:
            builder.emit_halfword(encode_thumb_ldr_sp(0, 15))
            for index, caller_return in enumerate(caller_return_allowlist):
                builder.emit_ldr_literal(1, f"caller_return_{index}")
                builder.emit_halfword(encode_thumb_cmp_reg(0, 1))
                builder.emit_b_cond("eq", "store_budget")
            builder.emit_halfword(encode_thumb_movs_imm8(0, 0))
            builder.emit_b("store_budget_done")
            builder.label("store_budget")
            builder.emit_ldr_literal(0, "extra_rerolls_literal")
            builder.label("store_budget_done")
        else:
            builder.emit_ldr_literal(0, "extra_rerolls_literal")
        builder.emit_b("write_budget")
        builder.label("skip_rerolls")
        builder.emit_halfword(encode_thumb_movs_imm8(0, 0))
        builder.label("write_budget")
        builder.emit_halfword(encode_thumb_str_sp(0, 8))
        builder.label("loop")

    if level_override is None:
        builder.emit_halfword(encode_thumb_ldr_sp(2, 18))
    elif caller_return_allowlist:
        builder.emit_halfword(encode_thumb_ldr_sp(0, 15))
        for index, caller_return in enumerate(caller_return_allowlist):
            builder.emit_ldr_literal(1, f"caller_return_{index}")
            builder.emit_halfword(encode_thumb_cmp_reg(0, 1))
            builder.emit_b_cond("eq", "apply_level_override")
        builder.emit_halfword(encode_thumb_ldr_sp(2, 18))
        builder.emit_b("level_ready")
        builder.label("apply_level_override")
        builder.emit_halfword(encode_thumb_movs_imm8(2, level_override))
        builder.label("level_ready")
    else:
        builder.emit_halfword(encode_thumb_movs_imm8(2, level_override))
    builder.emit_halfword(encode_thumb_mov_reg(0, 5))
    builder.emit_halfword(encode_thumb_mov_reg(1, 4))
    builder.emit_halfword(encode_thumb_mov_reg(3, 6))
    builder.emit_bl(create_mon_core_address)

    if extra_rerolls > 0:
        builder.emit_halfword(encode_thumb_mov_reg(0, 5))
        builder.emit_bl(shiny_check_wrapper_address)
        builder.emit_halfword(encode_thumb_cmp_imm8(0, 0))
        builder.emit_b_cond("ne", "done")
        builder.emit_halfword(encode_thumb_ldr_sp(0, 8))
        builder.emit_halfword(encode_thumb_cmp_imm8(0, 0))
        builder.emit_b_cond("eq", "done")
        builder.emit_halfword(encode_thumb_subs_imm8(0, 1))
        builder.emit_halfword(encode_thumb_str_sp(0, 8))
        builder.emit_b("loop")

    builder.label("done")
    builder.emit_ldr_literal(3, "resume_address_literal")
    builder.emit_halfword(encode_thumb_bx(3))
    builder.align(4)
    if extra_rerolls > 0:
        builder.label("extra_rerolls_literal")
        builder.emit_word(extra_rerolls)
    for index, caller_return in enumerate(caller_return_allowlist):
        builder.label(f"caller_return_{index}")
        builder.emit_word(caller_return)
    builder.label("resume_address_literal")
    builder.emit_word(resume_address | 1)
    return builder.build(cave_address)


def patch_rom(request: PatchRequest) -> PatchResult:
    context = prepare_patch_context(request)

    if context.request.output_rom.resolve() == context.request.input_rom.resolve():
        raise FileExistsError("Refusing to patch in place. Choose a separate output ROM path.")
    if context.request.output_rom.exists() and not context.request.overwrite_output:
        raise FileExistsError(
            f"Output ROM already exists: {context.request.output_rom}. "
            "Pass --overwrite-output to replace it."
        )

    if context.profile.slug != "diamond-eu-rev5":
        raise NotImplementedError(
            f"Patch profile '{context.profile.slug}' exists, but no DS hook recipe is implemented for it yet."
        )

    plan = build_canonical_plan(context.request.odds)
    rom_bytes = bytearray(context.request.input_rom.read_bytes())
    changes: list[str] = []

    if plan.extra_rerolls == 0 and context.request.level_override is None:
        context.request.output_rom.parent.mkdir(parents=True, exist_ok=True)
        context.request.output_rom.write_bytes(rom_bytes)
        return PatchResult(
            context=context,
            output_rom=context.request.output_rom,
            plan=plan,
            modified=False,
            changes=("Requested odds match the base game; output ROM is an unchanged copy.",),
        )

    arm9_ram_base = context.rom.header.arm9_ram_address
    callsite = context.profile.address_for("create_mon_core_callsite").address
    create_mon_core = context.profile.address_for("create_mon_core").address
    shiny_check_wrapper = context.profile.address_for("shiny_check_wrapper").address

    cave_offset, cave_available, cave_extends_arm9 = resolve_arm9_hook_cave(
        rom_bytes=rom_bytes,
        header=context.rom.header,
        profile=context.profile,
    )
    hook = build_diamond_reroll_hook(
        cave_address=arm9_ram_base + cave_offset,
        create_mon_core_address=arm9_ram_base + create_mon_core,
        shiny_check_wrapper_address=arm9_ram_base + shiny_check_wrapper,
        resume_address=arm9_ram_base + callsite + 4,
        extra_rerolls=plan.extra_rerolls,
        caller_return_allowlist=context.request.caller_return_allowlist,
        level_override=context.request.level_override,
    )
    if len(hook) > cave_available:
        location_label = "post-ARM9 gap" if cave_extends_arm9 else "internal ARM9 cave"
        raise NotImplementedError(
            f"Diamond EU Rev 5 needs a {len(hook)}-byte hook, but the {location_label} is only 0x{cave_available:X} bytes."
        )

    arm9_file_offset = context.rom.header.arm9_rom_offset
    callsite_file_offset = arm9_file_offset + callsite
    cave_file_offset = arm9_file_offset + cave_offset
    original_bl_target = decode_thumb_bl(rom_bytes[callsite_file_offset : callsite_file_offset + 4], callsite)
    if original_bl_target != create_mon_core:
        raise ValueError(
            f"Validation failed at ARM9+0x{callsite:X}: expected BL 0x{create_mon_core:X}, found 0x{original_bl_target:X}."
        )

    rom_bytes[callsite_file_offset : callsite_file_offset + 4] = encode_thumb_bl(callsite, cave_offset)
    rom_bytes[cave_file_offset : cave_file_offset + len(hook)] = hook

    old_arm9_size = context.rom.header.arm9_size
    new_arm9_size = old_arm9_size
    if cave_extends_arm9:
        new_arm9_size = cave_offset + len(hook)
        write_word(rom_bytes, NDS_ARM9_SIZE_OFFSET, new_arm9_size)
    write_halfword(rom_bytes, NDS_HEADER_CRC_OFFSET, crc16_nintendo(rom_bytes[:NDS_HEADER_CRC_OFFSET]))

    changes.append(
        f"ARM9+0x{callsite:X}: replaced BL 0x{create_mon_core:X} with BL 0x{cave_offset:X}"
    )
    if context.request.level_override is None:
        changes.append(
            f"ARM9+0x{cave_offset:X}: wrote {len(hook)}-byte canonical reroll hook (extra_rerolls={plan.extra_rerolls})"
        )
    else:
        changes.append(
            f"ARM9+0x{cave_offset:X}: wrote {len(hook)}-byte caller marker hook (level_override={context.request.level_override})"
        )
    if context.request.caller_return_allowlist:
        allow_text = ", ".join(f"0x{value:08X}" for value in context.request.caller_return_allowlist)
        if context.request.level_override is None:
            changes.append(f"Caller-return filter: rerolls only for {allow_text}")
        else:
            changes.append(f"Caller-return filter: level override only for {allow_text}")
    if cave_extends_arm9:
        changes.append(f"Header ARM9 size: 0x{old_arm9_size:X} -> 0x{new_arm9_size:X}")
    else:
        changes.append(f"Header ARM9 size: unchanged at 0x{old_arm9_size:X} (internal cave)")
    changes.append(f"Header CRC16: 0x{crc16_nintendo(rom_bytes[:NDS_HEADER_CRC_OFFSET]):04X}")

    context.request.output_rom.parent.mkdir(parents=True, exist_ok=True)
    context.request.output_rom.write_bytes(rom_bytes)
    return PatchResult(
        context=context,
        output_rom=context.request.output_rom,
        plan=plan,
        modified=True,
        changes=tuple(changes),
    )


def _register_mask(registers: list[int]) -> int:
    mask = 0
    for register in registers:
        if not 0 <= register <= 7:
            raise ValueError(f"Thumb low-register mask cannot include r{register}.")
        mask |= 1 << register
    return mask



