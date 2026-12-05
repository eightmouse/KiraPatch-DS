from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kirapatch_ds.analysis import (
    AnalysisReport,
    CandidateWindow,
    ExactFinding,
    FileHeuristics,
    InstructionSnapshot,
    TrackedCallsite,
    candidate_score,
    find_exact_shiny_checks,
    find_pid_mod_25_helpers,
    find_shiny_check_predicates,
    find_tracked_callsites,
)


class AnalysisTests(unittest.TestCase):
    def test_candidate_score_prefers_mixed_math_signals(self) -> None:
        mixed = candidate_score(
            arm_cmp_7_8=2,
            arm_eor=1,
            arm_lsr_16=1,
            thumb_cmp_7_8=2,
            thumb_eor=2,
            thumb_lsr_16=3,
        )
        cmp_only = candidate_score(
            arm_cmp_7_8=8,
            arm_eor=0,
            arm_lsr_16=0,
            thumb_cmp_7_8=8,
            thumb_eor=0,
            thumb_lsr_16=0,
        )
        self.assertGreater(mixed, cmp_only)

    def test_report_serialization_is_json_safe(self) -> None:
        entry = FileHeuristics(
            file_name="arm9.bin",
            arm_cmp_7_8=1,
            arm_eor=0,
            arm_lsr_16=2,
            thumb_cmp_7_8=3,
            thumb_eor=1,
            thumb_lsr_16=4,
            score=42,
        )
        window = CandidateWindow(
            file_name="arm9.bin",
            mode="THUMB",
            address=0x1234,
            trigger="eors r0, r1",
            instructions=("lsrs r0, r0, #0x10", "eors r0, r1"),
        )
        finding = ExactFinding(
            label="shiny_xor_compare",
            file_name="arm9.bin",
            mode="THUMB",
            address=0x66BCA,
            confidence=1.0,
            related_addresses=(("function_start", 0x66B64),),
            instructions=("eors r0, r3", "eors r0, r1"),
        )
        callsite = TrackedCallsite(
            label="create_mon_wrapper",
            file_name="overlay_0005_file_0005.bin",
            mode="THUMB",
            address=0x021ECF3E,
            offset=0xCF3E,
            target_address=0x02066ACC,
            mnemonic="bl",
            function_start=0x021ECF14,
            function_xref_count=2,
            return_address=0x021ECF43,
            register_setup=(("r2", "movs r2, #1"), ("r3", "movs r3, #0x20")),
            stack_setup=(("sp+0x0", "str r0, [sp]"),),
        )
        report = AnalysisReport(
            extract_dir=Path(".work/demo"),
            matched_profile=None,
            ranked_files=(entry,),
            priority_candidates=("arm9.bin",),
            exact_findings=(finding,),
            tracked_callsites=(callsite,),
            xor_windows=(window,),
        )
        payload = report.to_dict()
        self.assertTrue(payload["extract_dir"].endswith("demo"))
        self.assertEqual(payload["ranked_files"][0]["score"], 42)
        self.assertEqual(payload["xor_windows"][0]["mode"], "THUMB")
        self.assertEqual(payload["exact_findings"][0]["label"], "shiny_xor_compare")
        self.assertEqual(payload["exact_findings"][0]["related_addresses"]["function_start"], 0x66B64)
        self.assertEqual(payload["tracked_callsites"][0]["target_address"], 0x02066ACC)
        self.assertEqual(payload["tracked_callsites"][0]["function_start"], 0x021ECF14)
        self.assertEqual(payload["tracked_callsites"][0]["function_xref_count"], 2)
        self.assertEqual(payload["tracked_callsites"][0]["return_address"], 0x021ECF43)
        self.assertEqual(payload["tracked_callsites"][0]["register_setup"]["r2"], "movs r2, #1")
        self.assertEqual(payload["tracked_callsites"][0]["stack_setup"]["sp+0x0"], "str r0, [sp]")
        self.assertIsNone(payload["matched_profile"])

    def test_find_exact_shiny_checks_detects_compare_pattern(self) -> None:
        instructions = [
            InstructionSnapshot(address=0x100, mnemonic="push", op_str="{r0, r1, r2, r3}"),
            InstructionSnapshot(address=0x102, mnemonic="push", op_str="{r4, lr}"),
            InstructionSnapshot(address=0x104, mnemonic="bl", op_str="#0x200"),
            InstructionSnapshot(address=0x200, mnemonic="push", op_str="{r0, r1, r2, r3}"),
            InstructionSnapshot(address=0x202, mnemonic="push", op_str="{r4, lr}"),
            InstructionSnapshot(address=0x20A, mnemonic="eors", op_str="r0, r3"),
            InstructionSnapshot(address=0x20C, mnemonic="eors", op_str="r0, r1"),
            InstructionSnapshot(address=0x20E, mnemonic="eors", op_str="r0, r2"),
            InstructionSnapshot(address=0x210, mnemonic="cmp", op_str="r0, #8"),
            InstructionSnapshot(address=0x212, mnemonic="blo", op_str="#0x1FE"),
        ]

        findings = find_exact_shiny_checks("arm9.bin", "THUMB", instructions)

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].address, 0x20A)
        self.assertEqual(dict(findings[0].related_addresses)["function_start"], 0x200)
        self.assertEqual(dict(findings[0].related_addresses)["helper_callsite"], 0x104)
        self.assertEqual(dict(findings[0].related_addresses)["wrapper_start"], 0x100)

    def test_find_shiny_check_predicates_detects_leaf_helper(self) -> None:
        instructions = [
            InstructionSnapshot(address=0x300, mnemonic="push", op_str="{r4, lr}"),
            InstructionSnapshot(address=0x304, mnemonic="bl", op_str="#0x400"),
            InstructionSnapshot(address=0x400, mnemonic="ldr", op_str="r3, [pc, #0x24]"),
            InstructionSnapshot(address=0x402, mnemonic="lsls", op_str="r2, r1, #0x10"),
            InstructionSnapshot(address=0x404, mnemonic="ands", op_str="r1, r3"),
            InstructionSnapshot(address=0x406, mnemonic="ands", op_str="r3, r0"),
            InstructionSnapshot(address=0x408, mnemonic="lsls", op_str="r0, r0, #0x10"),
            InstructionSnapshot(address=0x40A, mnemonic="lsrs", op_str="r3, r3, #0x10"),
            InstructionSnapshot(address=0x40C, mnemonic="lsrs", op_str="r0, r0, #0x10"),
            InstructionSnapshot(address=0x40E, mnemonic="lsrs", op_str="r1, r1, #0x10"),
            InstructionSnapshot(address=0x410, mnemonic="eors", op_str="r0, r3"),
            InstructionSnapshot(address=0x412, mnemonic="lsrs", op_str="r2, r2, #0x10"),
            InstructionSnapshot(address=0x414, mnemonic="eors", op_str="r0, r1"),
            InstructionSnapshot(address=0x416, mnemonic="eors", op_str="r0, r2"),
            InstructionSnapshot(address=0x418, mnemonic="cmp", op_str="r0, #8"),
            InstructionSnapshot(address=0x41A, mnemonic="bhs", op_str="#0x420"),
            InstructionSnapshot(address=0x41C, mnemonic="movs", op_str="r0, #1"),
            InstructionSnapshot(address=0x41E, mnemonic="b", op_str="#0x422"),
            InstructionSnapshot(address=0x420, mnemonic="movs", op_str="r0, #0"),
            InstructionSnapshot(address=0x422, mnemonic="lsls", op_str="r0, r0, #0x18"),
            InstructionSnapshot(address=0x424, mnemonic="lsrs", op_str="r0, r0, #0x18"),
            InstructionSnapshot(address=0x426, mnemonic="bx", op_str="lr"),
        ]

        findings = find_shiny_check_predicates("arm9.bin", "THUMB", instructions)

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].label, "shiny_check_predicate")
        self.assertEqual(findings[0].address, 0x400)
        self.assertEqual(dict(findings[0].related_addresses)["compare"], 0x418)
        self.assertEqual(dict(findings[0].related_addresses)["wrapper_callsite"], 0x304)
        self.assertEqual(dict(findings[0].related_addresses)["wrapper_start"], 0x300)

    def test_find_tracked_callsites_detects_runtime_calls(self) -> None:
        instructions = [
            InstructionSnapshot(address=0x021ECF14, mnemonic="push", op_str="{r4, lr}"),
            InstructionSnapshot(address=0x021ECF16, mnemonic="movs", op_str="r0, #0"),
            InstructionSnapshot(address=0x021ECF18, mnemonic="str", op_str="r0, [sp]"),
            InstructionSnapshot(address=0x021ECF1A, mnemonic="movs", op_str="r0, #1"),
            InstructionSnapshot(address=0x021ECF1C, mnemonic="str", op_str="r0, [sp, #4]"),
            InstructionSnapshot(address=0x021ECF1E, mnemonic="movs", op_str="r2, #1"),
            InstructionSnapshot(address=0x021ECF20, mnemonic="movs", op_str="r3, #0x20"),
            InstructionSnapshot(address=0x021ECF22, mnemonic="ldr", op_str="r1, [r4]"),
            InstructionSnapshot(address=0x021ECF3E, mnemonic="bl", op_str="#0x2066acc"),
            InstructionSnapshot(address=0x021ED000, mnemonic="push", op_str="{r4, lr}"),
            InstructionSnapshot(address=0x021ED004, mnemonic="movs", op_str="r0, #0"),
            InstructionSnapshot(address=0x021ED03A, mnemonic="bl", op_str="#0x2068aac"),
            InstructionSnapshot(address=0x021ED200, mnemonic="bl", op_str="#0x2061234"),
        ]

        findings = find_tracked_callsites(
            "overlay_0005_file_0005.bin",
            "THUMB",
            instructions,
            {
                "create_mon_wrapper": 0x02066ACC,
                "shiny_check_predicate": 0x02068AAC,
            },
            file_base_address=0x021E0000,
            function_xref_counts={0x021ECF14: 2, 0x021ED000: 1},
        )

        self.assertEqual(len(findings), 2)
        self.assertEqual(findings[0].label, "create_mon_wrapper")
        self.assertEqual(findings[0].offset, 0xCF3E)
        self.assertEqual(findings[0].function_start, 0x021ECF14)
        self.assertEqual(findings[0].function_xref_count, 2)
        self.assertEqual(findings[0].return_address, 0x021ECF43)
        self.assertEqual(dict(findings[0].register_setup)["r2"], "movs r2, #1")
        self.assertEqual(dict(findings[0].register_setup)["r3"], "movs r3, #0x20")
        self.assertEqual(dict(findings[0].stack_setup)["sp+0x0"], "str r0, [sp]")
        self.assertEqual(findings[1].label, "shiny_check_predicate")
        self.assertEqual(findings[1].target_address, 0x02068AAC)
        self.assertEqual(findings[1].function_start, 0x021ED000)

    def test_find_pid_mod_25_helpers_detects_helper_shape(self) -> None:
        instructions = [
            InstructionSnapshot(address=0x68884, mnemonic="push", op_str="{r3, lr}"),
            InstructionSnapshot(address=0x68886, mnemonic="movs", op_str="r1, #0x19"),
            InstructionSnapshot(address=0x68888, mnemonic="blx", op_str="#0xEBE8C"),
            InstructionSnapshot(address=0x6888C, mnemonic="lsls", op_str="r0, r1, #0x18"),
            InstructionSnapshot(address=0x6888E, mnemonic="lsrs", op_str="r0, r0, #0x18"),
            InstructionSnapshot(address=0x68890, mnemonic="pop", op_str="{r3, pc}"),
        ]

        findings = find_pid_mod_25_helpers("arm9.bin", "THUMB", instructions)

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].label, "pid_mod_25_helper")
        self.assertEqual(findings[0].address, 0x68884)
        self.assertAlmostEqual(findings[0].confidence, 0.95)


if __name__ == "__main__":
    unittest.main()
