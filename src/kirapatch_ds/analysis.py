from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .extract import default_extract_dir, extract_rom

CMP_RE = re.compile(r'#(7|8)\b')
SHIFT16_RE = re.compile(r'#(0x10|16)\b')


@dataclass(frozen=True)
class FileHeuristics:
    file_name: str
    arm_cmp_7_8: int
    arm_eor: int
    arm_lsr_16: int
    thumb_cmp_7_8: int
    thumb_eor: int
    thumb_lsr_16: int
    score: int

    def to_dict(self) -> dict[str, int | str]:
        return {
            "file_name": self.file_name,
            "arm_cmp_7_8": self.arm_cmp_7_8,
            "arm_eor": self.arm_eor,
            "arm_lsr_16": self.arm_lsr_16,
            "thumb_cmp_7_8": self.thumb_cmp_7_8,
            "thumb_eor": self.thumb_eor,
            "thumb_lsr_16": self.thumb_lsr_16,
            "score": self.score,
        }


@dataclass(frozen=True)
class CandidateWindow:
    file_name: str
    mode: str
    address: int
    trigger: str
    instructions: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "file_name": self.file_name,
            "mode": self.mode,
            "address": self.address,
            "trigger": self.trigger,
            "instructions": list(self.instructions),
        }


@dataclass(frozen=True)
class AnalysisReport:
    extract_dir: Path
    ranked_files: tuple[FileHeuristics, ...]
    priority_candidates: tuple[str, ...]
    xor_windows: tuple[CandidateWindow, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "extract_dir": str(self.extract_dir),
            "ranked_files": [entry.to_dict() for entry in self.ranked_files],
            "priority_candidates": list(self.priority_candidates),
            "xor_windows": [window.to_dict() for window in self.xor_windows],
        }


def candidate_score(
    *,
    arm_cmp_7_8: int,
    arm_eor: int,
    arm_lsr_16: int,
    thumb_cmp_7_8: int,
    thumb_eor: int,
    thumb_lsr_16: int,
) -> int:
    return (
        min(thumb_eor, 6) * 10
        + min(thumb_lsr_16, 8) * 4
        + min(thumb_cmp_7_8, 8) * 2
        + min(arm_eor, 6) * 6
        + min(arm_lsr_16, 8) * 2
        + min(arm_cmp_7_8, 8)
    )


def _load_capstone() -> tuple[object, int, int, int]:
    vendor_root = Path(__file__).resolve().parents[2] / ".vendor_pkg"
    if str(vendor_root) not in sys.path:
        sys.path.insert(0, str(vendor_root))
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
    except ImportError as exc:
        raise RuntimeError(
            "Capstone is not available. Install it into .vendor_pkg before running analysis."
        ) from exc
    return Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB


def _iter_code_files(extract_dir: Path) -> list[Path]:
    files = [extract_dir / "arm9.bin"]
    overlay_dir = extract_dir / "arm9_overlays"
    if overlay_dir.exists():
        files.extend(sorted(overlay_dir.glob("*.bin")))
    return [path for path in files if path.exists()]


def _scan_mode(file_path: Path, mode_name: str, mode_value: int) -> tuple[int, int, int, list[CandidateWindow]]:
    Cs, CS_ARCH_ARM, _, _ = _load_capstone()
    md = Cs(CS_ARCH_ARM, mode_value)
    md.detail = False
    md.skipdata = True

    cmp_7_8 = 0
    eor_count = 0
    lsr_16_count = 0
    windows: list[CandidateWindow] = []
    instructions = list(md.disasm(file_path.read_bytes(), 0))
    for index, insn in enumerate(instructions):
        if insn.mnemonic == "cmp" and CMP_RE.search(insn.op_str):
            cmp_7_8 += 1
        if insn.mnemonic.startswith("eor"):
            eor_count += 1
            start = max(0, index - 6)
            end = min(len(instructions), index + 8)
            context = tuple(f"{item.mnemonic} {item.op_str}" for item in instructions[start:end])
            windows.append(
                CandidateWindow(
                    file_name=file_path.name,
                    mode=mode_name,
                    address=insn.address,
                    trigger=f"{insn.mnemonic} {insn.op_str}",
                    instructions=context,
                )
            )
        if insn.mnemonic.startswith("lsr") and SHIFT16_RE.search(insn.op_str):
            lsr_16_count += 1
    return cmp_7_8, eor_count, lsr_16_count, windows


def analyze_extract_dir(extract_dir: Path) -> AnalysisReport:
    _, _, arm_mode, thumb_mode = _load_capstone()

    ranked: list[FileHeuristics] = []
    xor_windows: list[CandidateWindow] = []
    priority_candidates: list[str] = []

    for file_path in _iter_code_files(extract_dir):
        arm_cmp, arm_eor, arm_lsr, arm_windows = _scan_mode(file_path, "ARM", arm_mode)
        thumb_cmp, thumb_eor, thumb_lsr, thumb_windows = _scan_mode(file_path, "THUMB", thumb_mode)
        score = candidate_score(
            arm_cmp_7_8=arm_cmp,
            arm_eor=arm_eor,
            arm_lsr_16=arm_lsr,
            thumb_cmp_7_8=thumb_cmp,
            thumb_eor=thumb_eor,
            thumb_lsr_16=thumb_lsr,
        )
        ranked.append(
            FileHeuristics(
                file_name=file_path.name,
                arm_cmp_7_8=arm_cmp,
                arm_eor=arm_eor,
                arm_lsr_16=arm_lsr,
                thumb_cmp_7_8=thumb_cmp,
                thumb_eor=thumb_eor,
                thumb_lsr_16=thumb_lsr,
                score=score,
            )
        )
        if thumb_eor and thumb_lsr:
            priority_candidates.append(file_path.name)
        xor_windows.extend(thumb_windows[:4])
        xor_windows.extend(arm_windows[:2])

    ranked.sort(key=lambda item: (-item.score, item.file_name))
    priority_candidates = sorted(set(priority_candidates))
    xor_windows.sort(key=lambda item: (item.file_name, item.mode, item.address))
    return AnalysisReport(
        extract_dir=extract_dir,
        ranked_files=tuple(ranked),
        priority_candidates=tuple(priority_candidates),
        xor_windows=tuple(xor_windows[:40]),
    )


def ensure_and_analyze_rom(rom_path: Path, extract_dir: Path | None = None) -> AnalysisReport:
    output_dir = extract_dir or default_extract_dir(rom_path)
    if not (output_dir / "arm9.bin").exists() or not (output_dir / "arm9_overlays").exists():
        extract_rom(rom_path, output_dir, include_overlay_files=True)
    report = analyze_extract_dir(output_dir)
    (output_dir / "analysis.json").write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return report
