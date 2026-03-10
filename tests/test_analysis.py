from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kirapatch_ds.analysis import AnalysisReport, CandidateWindow, FileHeuristics, candidate_score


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
        report = AnalysisReport(
            extract_dir=Path(".work/demo"),
            ranked_files=(entry,),
            priority_candidates=("arm9.bin",),
            xor_windows=(window,),
        )
        payload = report.to_dict()
        self.assertTrue(payload["extract_dir"].endswith("demo"))
        self.assertEqual(payload["ranked_files"][0]["score"], 42)
        self.assertEqual(payload["xor_windows"][0]["mode"], "THUMB")


if __name__ == "__main__":
    unittest.main()
