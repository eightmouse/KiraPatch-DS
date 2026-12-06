from __future__ import annotations

import unittest

from kirapatch_ds.diamond_wild import attempts_for_odds, lcg_jump
from kirapatch_ds.thumb_reloc import RelocationError, decode_call, encode_call, relocate_thumb


def halfwords(*values: int) -> bytes:
    return b"".join(v.to_bytes(2, "little") for v in values)


def call_at(code: bytes, offset: int, address: int) -> tuple[str, int]:
    hw1 = int.from_bytes(code[offset:offset + 2], "little")
    hw2 = int.from_bytes(code[offset + 2:offset + 4], "little")
    return decode_call(hw1, hw2, address)


class ThumbRelocationTests(unittest.TestCase):
    def test_bl_and_blx_round_trip(self) -> None:
        for address in (0x023C8400, 0x023C8402):
            for kind, target in (("bl", 0x0201B9EC), ("blx", 0x020EBC80), ("bl", 0x0223D1BC)):
                encoded = encode_call(kind, address, target)
                self.assertEqual(call_at(encoded, 0, address), (kind, target))

    def test_calls_keep_their_targets_after_moving(self) -> None:
        # push; bl 0x0201B9EC; blx 0x020EBC80; bl 0x0223D1BC; pop
        old = 0x0223C968
        code = (halfwords(0xB5F0) + encode_call("bl", old + 2, 0x0201B9EC)
                + encode_call("blx", old + 6, 0x020EBC80) + encode_call("bl", old + 10, 0x0223D1BC)
                + halfwords(0xBDF0, 0x46C0))
        new = 0x023C8580
        moved, calls = relocate_thumb(code, old, new, {0x0223D1BC: 0x023C8100})
        self.assertEqual(call_at(moved, 2, new + 2), ("bl", 0x0201B9EC))
        self.assertEqual(call_at(moved, 6, new + 6), ("blx", 0x020EBC80))
        self.assertEqual(call_at(moved, 10, new + 10), ("bl", 0x023C8100))
        self.assertEqual([c[2] for c in calls], [0x0201B9EC, 0x020EBC80, 0x023C8100])

    def test_literal_pool_inside_the_function_is_kept(self) -> None:
        code = halfwords(0x4800, 0x4770) + (0x5556).to_bytes(4, "little")   # ldr r0,[pc,#0]; bx lr; .word
        moved, _ = relocate_thumb(code, 0x0223CA00, 0x023C8600)
        self.assertEqual(moved, code)

    def test_refuses_code_that_leaves_the_function(self) -> None:
        with self.assertRaises(RelocationError):
            relocate_thumb(halfwords(0xE7FE - 0x10, 0x4770), 0x0223CA00, 0x023C8600)   # b backwards, out
        with self.assertRaises(RelocationError):
            relocate_thumb(halfwords(0x4770, 0x4770), 0x0223CA00, 0x023C8602)          # alignment changes


class SearchMathTests(unittest.TestCase):
    def test_lcg_jump_matches_stepping(self) -> None:
        state = 0x12345678
        stepped = state
        for _ in range(1000):
            stepped = (stepped * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        mul, add = lcg_jump(1000)
        self.assertEqual((state * mul + add) & 0xFFFFFFFF, stepped)
        mul, add = lcg_jump(-1000 & 0xFFFFFFFF)      # the cycle is 2^32 long: this goes back
        self.assertEqual((stepped * mul + add) & 0xFFFFFFFF, state)

    def test_attempts_for_odds(self) -> None:
        self.assertEqual(attempts_for_odds(8192), 1)
        self.assertEqual(attempts_for_odds(16), 529)
        p = 1 - (1 - 1 / 8192) ** attempts_for_odds(64)
        self.assertAlmostEqual(1 / p, 64, delta=0.5)


if __name__ == "__main__":
    unittest.main()
