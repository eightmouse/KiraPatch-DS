from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kirapatch_ds.profiles import SUPPORTED_PATCH_PROFILES
from kirapatch_ds.patcher import (
    build_canonical_plan,
    build_diamond_reroll_hook,
    crc16_nintendo,
    decode_thumb_bl,
    encode_thumb_bl,
)


class PatcherTests(unittest.TestCase):
    def test_build_canonical_plan_keeps_base_odds_at_one_roll(self) -> None:
        plan = build_canonical_plan(8192)
        self.assertEqual(plan.reroll_attempts, 1)
        self.assertEqual(plan.extra_rerolls, 0)
        self.assertAlmostEqual(plan.effective_one_in, 8192.0, delta=1.0)

    def test_build_canonical_plan_uses_two_rolls_for_one_in_4096(self) -> None:
        plan = build_canonical_plan(4096)
        self.assertEqual(plan.reroll_attempts, 2)
        self.assertEqual(plan.extra_rerolls, 1)
        self.assertLess(plan.effective_one_in, 4097.0)
        self.assertGreater(plan.effective_one_in, 4095.0)

    def test_thumb_bl_round_trip(self) -> None:
        encoded = encode_thumb_bl(0x66AF4, 0x107724)
        self.assertEqual(decode_thumb_bl(encoded, 0x66AF4), 0x107724)

    def test_build_diamond_reroll_hook_targets_core_and_shiny_wrapper(self) -> None:
        hook = build_diamond_reroll_hook(
            cave_address=0x02107724,
            create_mon_core_address=0x02066B64,
            shiny_check_wrapper_address=0x02068A88,
            resume_address=0x02066AF8,
            extra_rerolls=7,
        )
        self.assertEqual(int.from_bytes(hook[:2], "little"), 0x9800)
        self.assertEqual(decode_thumb_bl(hook[22:26], 0x02107724 + 22), 0x02066B64)
        self.assertEqual(decode_thumb_bl(hook[28:32], 0x02107724 + 28), 0x02068A88)
        self.assertEqual(int.from_bytes(hook[-8:-4], "little"), 7)
        self.assertEqual(int.from_bytes(hook[-4:], "little"), 0x02066AF9)
        self.assertLessEqual(len(hook), 0x58)

    def test_build_diamond_reroll_hook_supports_caller_return_filters(self) -> None:
        unfiltered = build_diamond_reroll_hook(
            cave_address=0x020F5CBC,
            create_mon_core_address=0x02066B64,
            shiny_check_wrapper_address=0x02068A88,
            resume_address=0x02066AF8,
            extra_rerolls=7,
        )
        filtered = build_diamond_reroll_hook(
            cave_address=0x020F5CBC,
            create_mon_core_address=0x02066B64,
            shiny_check_wrapper_address=0x02068A88,
            resume_address=0x02066AF8,
            extra_rerolls=7,
            caller_return_allowlist=(0x021D8119,),
        )
        self.assertGreater(len(filtered), len(unfiltered))
        self.assertIn((0x021D8119).to_bytes(4, "little"), filtered)
        self.assertIn((7).to_bytes(4, "little"), filtered)
        self.assertLessEqual(len(filtered), 0x58)

    def test_build_diamond_reroll_hook_supports_level_override_markers(self) -> None:
        hook = build_diamond_reroll_hook(
            cave_address=0x020F5CBC,
            create_mon_core_address=0x02066B64,
            shiny_check_wrapper_address=0x02068A88,
            resume_address=0x02066AF8,
            extra_rerolls=0,
            caller_return_allowlist=(0x020778D9, 0x02077DB5),
            level_override=100,
        )
        self.assertEqual(int.from_bytes(hook[:2], "little"), 0x980F)
        self.assertIn((0x020778D9).to_bytes(4, "little"), hook)
        self.assertIn((0x02077DB5).to_bytes(4, "little"), hook)
        self.assertIn((0x2264).to_bytes(2, "little"), hook)
        self.assertEqual(int.from_bytes(hook[-4:], "little"), 0x02066AF9)
        self.assertLessEqual(len(hook), 0x58)

    def test_diamond_profile_declares_internal_hook_cave(self) -> None:
        profile = next(profile for profile in SUPPORTED_PATCH_PROFILES if profile.slug == "diamond-eu-rev5")
        self.assertEqual(profile.arm9_hook_cave_offset, 0xF5CBC)
        self.assertEqual(profile.arm9_hook_cave_size, 0x58)

    def test_crc16_nintendo_matches_standard_modbus_vector(self) -> None:
        self.assertEqual(crc16_nintendo(b"123456789"), 0x4B37)


if __name__ == "__main__":
    unittest.main()



