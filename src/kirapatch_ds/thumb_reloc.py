"""Copy a Thumb function to another address, keeping every call pointing where it should.

The wild hook dry-runs the game's own generation functions. Rather than
rewrite them, it runs copies of them, with only the calls that would create
or hand over a Pokemon sent to stand-ins. Moving Thumb code means fixing
everything that is relative to the program counter:

- `bl` / `blx` calls are re-encoded for the new address, to the same target
  (or to a replacement given in `redirect`)
- branches inside the function stay as they are, since the whole function
  moves together; a branch leaving the function is refused
- literal loads (`ldr rX, [pc, #n]`) and `add rX, pc, #n` must point inside
  the copied range; the copy keeps the original's position modulo 4, so they
  keep working unchanged
"""
from __future__ import annotations

from .patcher import THUMB_BL_MAX_DELTA, THUMB_BL_MIN_DELTA, read_halfword


class RelocationError(ValueError):
    pass


def decode_call(hw1: int, hw2: int, address: int) -> tuple[str, int] | None:
    """('bl' | 'blx', target) for a Thumb call pair at `address`, else None."""
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xE800) != 0xE800:
        return None
    offset = ((hw1 & 0x7FF) << 12) | ((hw2 & 0x7FF) << 1)
    if offset & (1 << 22):
        offset -= 1 << 23
    target = (address + 4 + offset) & 0xFFFFFFFF
    if hw2 & 0x1000:
        return "bl", target
    return "blx", target & ~3


def encode_call(kind: str, address: int, target: int) -> bytes:
    """A Thumb `bl` (to Thumb code) or `blx` (to ARM code) at `address`."""
    if kind == "bl":
        delta, suffix = target - (address + 4), 0xF800
    elif kind == "blx":
        if target % 4:
            raise RelocationError(f"blx target 0x{target:08X} is not word aligned")
        delta, suffix = target - ((address + 4) & ~3), 0xE800  # low offset bit must stay clear
    else:
        raise RelocationError(f"unknown call kind {kind}")
    if delta % 2 or not THUMB_BL_MIN_DELTA <= delta <= THUMB_BL_MAX_DELTA:
        raise RelocationError(f"call at 0x{address:08X} cannot reach 0x{target:08X}")
    imm = delta & ((1 << 23) - 1)
    hw1 = 0xF000 | ((imm >> 12) & 0x7FF)
    hw2 = suffix | ((imm >> 1) & 0x7FF)
    return hw1.to_bytes(2, "little") + hw2.to_bytes(2, "little")


def _literal_words(code: bytes, base: int) -> set[int]:
    """Offsets of halfwords that are literal-pool data, not instructions."""
    data: set[int] = set()
    for off in range(0, len(code) - 1, 2):
        hw = read_halfword(code, off)
        if (hw & 0xF800) == 0x4800:                       # ldr rX, [pc, #imm]
            literal = ((base + off + 4) & ~3) + ((hw & 0xFF) << 2) - base
            data.update((literal, literal + 2))
    return data


def relocate_thumb(code: bytes, old_base: int, new_base: int,
                   redirect: dict[int, int] | None = None) -> tuple[bytes, list[tuple[int, str, int]]]:
    """Return the function's bytes for `new_base`, and its calls as (offset, kind, final target).

    `redirect` maps an original call target to a replacement (Thumb code); a redirected blx
    (a call into ARM code) becomes a bl to the Thumb replacement.
    """
    if (old_base - new_base) % 4:
        raise RelocationError("the copy must keep the original's position modulo 4")
    redirect = redirect or {}
    out = bytearray(code)
    literals = _literal_words(code, old_base)
    calls: list[tuple[int, str, int]] = []
    off = 0
    while off < len(code) - 1:
        if off in literals:
            off += 2
            continue
        hw = read_halfword(code, off)
        address = old_base + off
        if (hw & 0xF800) == 0xF000 and off + 4 <= len(code):
            decoded = decode_call(hw, read_halfword(code, off + 2), address)
            if decoded is None:
                raise RelocationError(f"unpaired call prefix at 0x{address:08X}")
            kind, target = decoded
            if target in redirect:                    # replacements are Thumb code: a blx becomes a bl
                kind, target = "bl", redirect[target]
            out[off:off + 4] = encode_call(kind, new_base + off, target)
            calls.append((off, kind, target))
            off += 4
            continue
        if (hw & 0xF000) == 0xD000 and (hw & 0x0F00) < 0x0E00:   # b<cond>
            delta = ((hw & 0xFF) ^ 0x80) - 0x80
            _check_inside(address, address + 4 + 2 * delta, old_base, len(code))
        elif (hw & 0xF800) == 0xE000:                              # b
            delta = ((hw & 0x7FF) ^ 0x400) - 0x400
            _check_inside(address, address + 4 + 2 * delta, old_base, len(code))
        elif (hw & 0xF800) in (0x4800, 0xA000):                    # ldr [pc] / add rX, pc
            _check_inside(address, ((address + 4) & ~3) + ((hw & 0xFF) << 2), old_base, len(code))
        elif (hw & 0xFF00) == 0x4700 and (hw & 0x78) == 0x78:     # bx pc / blx pc
            raise RelocationError(f"bx pc at 0x{address:08X}")
        off += 2
    return bytes(out), calls


def _check_inside(address: int, target: int, base: int, size: int) -> None:
    if not base <= target < base + size:
        raise RelocationError(f"0x{address:08X} reaches 0x{target:08X}, outside the copied function")
