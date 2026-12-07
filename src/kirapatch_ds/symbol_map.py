"""Find a function from one game revision in another, where code may have moved.

Two revisions of the same game (Diamond and Pearl, or two dumps of one game)
often share their code byte for byte, but shifted: a few bytes added earlier
in a file move everything after them. Moved code still has the same
instructions; only what is relative to its position changes:

- `bl` / `blx` calls (PC-relative)
- literal-pool words holding addresses inside the moved file

The signature of a function masks exactly those, and must match one place,
and only one, in the other revision. That gives the address map without
guessing a shift.
"""
from __future__ import annotations

import re

from .patcher import read_halfword


class SymbolMapError(ValueError):
    pass


def _literals(code: bytes, base: int) -> set[int]:
    words: set[int] = set()
    for off in range(0, len(code) - 1, 2):
        hw = read_halfword(code, off)
        if (hw & 0xF800) == 0x4800:                       # ldr rX, [pc, #imm]
            literal = ((base + off + 4) & ~3) + ((hw & 0xFF) << 2) - base
            if 0 <= literal <= len(code) - 4:
                words.add(literal)
    return words


def signature(code: bytes, base: int, moved: tuple[int, int] | None = None) -> re.Pattern:
    """A byte pattern for `code` that ignores calls, and literals pointing into `moved` (start, end)."""
    parts: list[bytes] = []
    literals = _literals(code, base)
    off = 0
    while off < len(code):
        if off in literals and off + 4 <= len(code):
            word = int.from_bytes(code[off:off + 4], "little")
            if moved and moved[0] <= (word & ~1) < moved[1]:
                parts.append(b"(?s:....)")
            else:
                parts.append(re.escape(code[off:off + 4]))
            off += 4
            continue
        if off + 4 <= len(code):
            hw1, hw2 = read_halfword(code, off), read_halfword(code, off + 2)
            if (hw1 & 0xF800) == 0xF000 and (hw2 & 0xE800) == 0xE800:   # bl / blx
                parts.append(b"(?s:....)")
                off += 4
                continue
        parts.append(re.escape(code[off:off + 2]))
        off += 2
    return re.compile(b"".join(parts), re.DOTALL)


def find_function(code: bytes, base: int, target: bytes, target_base: int,
                  moved: tuple[int, int] | None = None) -> int:
    """Address in `target` (loaded at `target_base`) of the function `code` (from `base`)."""
    pattern = signature(code, base, moved)
    hits = [h for h in _all_matches(pattern, target) if h % 2 == 0]
    if len(hits) != 1:
        raise SymbolMapError(f"function at {base:#x}: {len(hits)} matches in the other revision")
    return target_base + hits[0]


def _all_matches(pattern: re.Pattern, data: bytes) -> list[int]:
    """Every start offset where `pattern` matches (overlapping matches included)."""
    hits, pos = [], 0
    while True:
        m = pattern.search(data, pos)
        if not m:
            return hits
        hits.append(m.start())
        pos = m.start() + 1
