from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .extract import default_extract_dir, extract_rom
from .profiles import PatchProfile, match_patch_profile

CMP_RE = re.compile(r'#(7|8)\b')
SHIFT16_RE = re.compile(r'#(0x10|16)\b')
TARGET_RE = re.compile(r'#(0x[0-9a-fA-F]+|\d+)')
REGISTER_DEST_RE = re.compile(r'^(r[0-7]|lr|pc)\b')
STACK_SLOT_RE = re.compile(r'^\[sp(?:, #(?P<offset>0x[0-9a-fA-F]+|\d+))?\]$')


@dataclass(frozen=True)
class InstructionSnapshot:
    address: int
    mnemonic: str
    op_str: str

    @property
    def text(self) -> str:
        return f"{self.mnemonic} {self.op_str}".strip()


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
class ExactFinding:
    label: str
    file_name: str
    mode: str
    address: int
    confidence: float
    related_addresses: tuple[tuple[str, int], ...] = ()
    instructions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "label": self.label,
            "file_name": self.file_name,
            "mode": self.mode,
            "address": self.address,
            "confidence": self.confidence,
            "related_addresses": {key: value for key, value in self.related_addresses},
            "instructions": list(self.instructions),
        }


@dataclass(frozen=True)
class TrackedCallsite:
    label: str
    file_name: str
    mode: str
    address: int
    offset: int
    target_address: int
    mnemonic: str
    function_start: int | None = None
    function_xref_count: int = 0
    return_address: int | None = None
    register_setup: tuple[tuple[str, str], ...] = ()
    stack_setup: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, int | str | None | dict[str, str]]:
        return {
            "label": self.label,
            "file_name": self.file_name,
            "mode": self.mode,
            "address": self.address,
            "offset": self.offset,
            "target_address": self.target_address,
            "mnemonic": self.mnemonic,
            "function_start": self.function_start,
            "function_xref_count": self.function_xref_count,
            "return_address": self.return_address,
            "register_setup": {key: value for key, value in self.register_setup},
            "stack_setup": {key: value for key, value in self.stack_setup},
        }


@dataclass(frozen=True)
class AnalysisReport:
    extract_dir: Path
    matched_profile: PatchProfile | None
    ranked_files: tuple[FileHeuristics, ...]
    priority_candidates: tuple[str, ...]
    exact_findings: tuple[ExactFinding, ...]
    tracked_callsites: tuple[TrackedCallsite, ...]
    xor_windows: tuple[CandidateWindow, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "extract_dir": str(self.extract_dir),
            "matched_profile": None if self.matched_profile is None else self.matched_profile.to_dict(),
            "ranked_files": [entry.to_dict() for entry in self.ranked_files],
            "priority_candidates": list(self.priority_candidates),
            "exact_findings": [finding.to_dict() for finding in self.exact_findings],
            "tracked_callsites": [callsite.to_dict() for callsite in self.tracked_callsites],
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


def _parse_target(op_str: str) -> int | None:
    match = TARGET_RE.search(op_str)
    if match is None:
        return None
    return int(match.group(1), 0)


def _disassemble(file_path: Path, mode_value: int, base_address: int = 0) -> list[InstructionSnapshot]:
    Cs, CS_ARCH_ARM, _, _ = _load_capstone()
    md = Cs(CS_ARCH_ARM, mode_value)
    md.detail = False
    md.skipdata = True
    return [
        InstructionSnapshot(address=insn.address, mnemonic=insn.mnemonic, op_str=insn.op_str)
        for insn in md.disasm(file_path.read_bytes(), base_address)
    ]


def _find_enclosing_lr_push_index(
    instructions: list[InstructionSnapshot],
    start_index: int,
    limit: int = 96,
) -> int | None:
    lower_bound = max(0, start_index - limit)
    for index in range(start_index, lower_bound - 1, -1):
        insn = instructions[index]
        if insn.mnemonic == "push" and "lr" in insn.op_str:
            return index
    return None


def _find_enclosing_function_start(
    instructions: list[InstructionSnapshot],
    start_index: int,
    limit: int = 96,
) -> int | None:
    prologue_index = _find_enclosing_lr_push_index(instructions, start_index, limit=limit)
    if prologue_index is None:
        return None

    lower_bound = max(0, prologue_index - limit)
    while prologue_index > lower_bound:
        previous = instructions[prologue_index - 1]
        current = instructions[prologue_index]
        if previous.mnemonic != "push":
            break
        if current.address - previous.address > 4:
            break
        prologue_index -= 1
    return instructions[prologue_index].address


def _find_call_indices_to_target(instructions: list[InstructionSnapshot], target: int) -> list[int]:
    matches: list[int] = []
    for index, insn in enumerate(instructions):
        if insn.mnemonic not in {"bl", "blx"}:
            continue
        if _parse_target(insn.op_str) == target:
            matches.append(index)
    return matches


def _parse_dest_register(insn: InstructionSnapshot) -> str | None:
    if not insn.op_str:
        return None
    dest = insn.op_str.split(",", 1)[0].strip()
    if not REGISTER_DEST_RE.match(dest):
        return None
    return dest


def _extract_register_setup(
    instructions: list[InstructionSnapshot],
    call_index: int,
    *,
    function_start: int | None,
    registers: tuple[str, ...] = ("r1", "r2", "r3"),
    limit: int = 20,
) -> tuple[tuple[str, str], ...]:
    setup: dict[str, str] = {}
    lower_address = function_start or 0
    lower_bound = max(0, call_index - limit)
    for index in range(call_index - 1, lower_bound - 1, -1):
        insn = instructions[index]
        if insn.address < lower_address:
            break
        dest = _parse_dest_register(insn)
        if dest is None or dest not in registers or dest in setup:
            continue
        if insn.mnemonic in {"bl", "blx", "b", "bx", "push", "pop", "str", "strb", "strh"}:
            continue
        setup[dest] = insn.text
        if len(setup) == len(registers):
            break
    return tuple(sorted(setup.items()))


def _extract_stack_setup(
    instructions: list[InstructionSnapshot],
    call_index: int,
    *,
    function_start: int | None,
    slots: tuple[int, ...] = (0, 4, 8, 12),
    limit: int = 24,
) -> tuple[tuple[str, str], ...]:
    slot_names = {slot: f"sp+0x{slot:X}" for slot in slots}
    setup: dict[int, str] = {}
    lower_address = function_start or 0
    lower_bound = max(0, call_index - limit)
    for index in range(call_index - 1, lower_bound - 1, -1):
        insn = instructions[index]
        if insn.address < lower_address:
            break
        if not insn.mnemonic.startswith("str"):
            continue
        parts = [part.strip() for part in insn.op_str.split(",", 1)]
        if len(parts) != 2:
            continue
        match = STACK_SLOT_RE.match(parts[1])
        if match is None:
            continue
        offset_value = match.group("offset")
        offset = 0 if offset_value is None else int(offset_value, 0)
        if offset not in slot_names or offset in setup:
            continue
        setup[offset] = insn.text
        if len(setup) == len(slots):
            break
    return tuple((slot_names[offset], setup[offset]) for offset in sorted(setup))


def _thumb_return_address(call_address: int, mnemonic: str) -> int | None:
    if mnemonic not in {"bl", "blx"}:
        return None
    return (call_address + 4) | 1


def find_tracked_callsites(
    file_name: str,
    mode_name: str,
    instructions: list[InstructionSnapshot],
    tracked_targets: dict[str, int],
    *,
    file_base_address: int,
    function_xref_counts: dict[int, int] | None = None,
) -> list[TrackedCallsite]:
    findings: list[TrackedCallsite] = []
    label_by_target = {address: label for label, address in tracked_targets.items()}
    for index, insn in enumerate(instructions):
        if insn.mnemonic not in {"bl", "blx"}:
            continue
        target = _parse_target(insn.op_str)
        if target is None or target not in label_by_target:
            continue
        function_start = None
        function_xref_count = 0
        return_address = None
        register_setup: tuple[tuple[str, str], ...] = ()
        stack_setup: tuple[tuple[str, str], ...] = ()
        if mode_name == "THUMB":
            function_start = _find_enclosing_function_start(instructions, index, limit=512)
            function_xref_count = 0 if function_start is None or function_xref_counts is None else function_xref_counts.get(function_start, 0)
            return_address = _thumb_return_address(insn.address, insn.mnemonic)
            register_setup = _extract_register_setup(instructions, index, function_start=function_start)
            stack_setup = _extract_stack_setup(instructions, index, function_start=function_start)
        findings.append(
            TrackedCallsite(
                label=label_by_target[target],
                file_name=file_name,
                mode=mode_name,
                address=insn.address,
                offset=insn.address - file_base_address,
                target_address=target,
                mnemonic=insn.mnemonic,
                function_start=function_start,
                function_xref_count=function_xref_count,
                return_address=return_address,
                register_setup=register_setup,
                stack_setup=stack_setup,
            )
        )
    return findings


def find_exact_shiny_checks(
    file_name: str,
    mode_name: str,
    instructions: list[InstructionSnapshot],
) -> list[ExactFinding]:
    findings: list[ExactFinding] = []
    for index in range(len(instructions) - 4):
        window = instructions[index : index + 5]
        mnemonics = [item.mnemonic for item in window]
        if mnemonics != ["eors", "eors", "eors", "cmp", "blo"]:
            continue
        if window[3].op_str != "r0, #8":
            continue
        function_start = _find_enclosing_function_start(instructions, index)
        callers = [] if function_start is None else _find_call_indices_to_target(instructions, function_start)
        related: list[tuple[str, int]] = []
        if function_start is not None:
            related.append(("function_start", function_start))
        if callers:
            related.append(("helper_callsite", instructions[callers[0]].address))
            wrapper_start = _find_enclosing_function_start(instructions, callers[0])
            if wrapper_start is not None:
                related.append(("wrapper_start", wrapper_start))
        context = instructions[max(0, index - 8) : index + 8]
        findings.append(
            ExactFinding(
                label="shiny_xor_compare",
                file_name=file_name,
                mode=mode_name,
                address=window[0].address,
                confidence=1.0,
                related_addresses=tuple(related),
                instructions=tuple(item.text for item in context),
            )
        )
    return findings


def find_pid_mod_25_helpers(
    file_name: str,
    mode_name: str,
    instructions: list[InstructionSnapshot],
) -> list[ExactFinding]:
    findings: list[ExactFinding] = []
    for index in range(len(instructions) - 5):
        window = instructions[index : index + 6]
        if window[0].mnemonic != "push" or window[0].op_str != "{r3, lr}":
            continue
        if window[1].text != "movs r1, #0x19":
            continue
        if window[2].mnemonic != "blx":
            continue
        if window[3].text != "lsls r0, r1, #0x18":
            continue
        if window[4].text != "lsrs r0, r0, #0x18":
            continue
        if window[5].text != "pop {r3, pc}":
            continue
        findings.append(
            ExactFinding(
                label="pid_mod_25_helper",
                file_name=file_name,
                mode=mode_name,
                address=window[0].address,
                confidence=0.95,
                instructions=tuple(item.text for item in window),
            )
        )
    return findings


def find_shiny_check_predicates(
    file_name: str,
    mode_name: str,
    instructions: list[InstructionSnapshot],
) -> list[ExactFinding]:
    findings: list[ExactFinding] = []
    expected_mnemonics = [
        "ldr",
        "lsls",
        "ands",
        "ands",
        "lsls",
        "lsrs",
        "lsrs",
        "lsrs",
        "eors",
        "lsrs",
        "eors",
        "eors",
        "cmp",
        "bhs",
        "movs",
        "b",
        "movs",
        "lsls",
        "lsrs",
        "bx",
    ]
    for index in range(len(instructions) - len(expected_mnemonics) + 1):
        window = instructions[index : index + len(expected_mnemonics)]
        if [item.mnemonic for item in window] != expected_mnemonics:
            continue
        if window[12].text != "cmp r0, #8":
            continue
        if window[14].text != "movs r0, #1":
            continue
        if window[16].text != "movs r0, #0":
            continue
        if window[19].text != "bx lr":
            continue
        callers = _find_call_indices_to_target(instructions, window[0].address)
        related: list[tuple[str, int]] = [("function_start", window[0].address), ("compare", window[12].address)]
        if callers:
            wrapper_call_index = min(
                callers,
                key=lambda caller_index: abs(instructions[caller_index].address - window[0].address),
            )
            related.append(("wrapper_callsite", instructions[wrapper_call_index].address))
            wrapper_start = _find_enclosing_function_start(instructions, wrapper_call_index)
            if wrapper_start is not None:
                related.append(("wrapper_start", wrapper_start))
        context = instructions[max(0, index - 4) : index + len(expected_mnemonics)]
        findings.append(
            ExactFinding(
                label="shiny_check_predicate",
                file_name=file_name,
                mode=mode_name,
                address=window[0].address,
                confidence=0.98,
                related_addresses=tuple(related),
                instructions=tuple(item.text for item in context),
            )
        )
    return findings


def _scan_mode(
    file_path: Path,
    file_name: str,
    mode_name: str,
    mode_value: int,
) -> tuple[int, int, int, list[CandidateWindow], list[ExactFinding]]:
    instructions = _disassemble(file_path, mode_value)

    cmp_7_8 = 0
    eor_count = 0
    lsr_16_count = 0
    windows: list[CandidateWindow] = []
    for index, insn in enumerate(instructions):
        if insn.mnemonic == "cmp" and CMP_RE.search(insn.op_str):
            cmp_7_8 += 1
        if insn.mnemonic.startswith("eor"):
            eor_count += 1
            start = max(0, index - 6)
            end = min(len(instructions), index + 8)
            context = tuple(item.text for item in instructions[start:end])
            windows.append(
                CandidateWindow(
                    file_name=file_name,
                    mode=mode_name,
                    address=insn.address,
                    trigger=insn.text,
                    instructions=context,
                )
            )
        if insn.mnemonic.startswith("lsr") and SHIFT16_RE.search(insn.op_str):
            lsr_16_count += 1

    exact = []
    if mode_name == "THUMB":
        exact.extend(find_exact_shiny_checks(file_name, mode_name, instructions))
        exact.extend(find_shiny_check_predicates(file_name, mode_name, instructions))
        exact.extend(find_pid_mod_25_helpers(file_name, mode_name, instructions))

    return cmp_7_8, eor_count, lsr_16_count, windows, exact


def _load_extract_context(extract_dir: Path) -> tuple[PatchProfile | None, dict[str, int]]:
    matched_profile: PatchProfile | None = None
    runtime_bases: dict[str, int] = {}

    rom_json_path = extract_dir / "rom.json"
    if rom_json_path.exists():
        payload = json.loads(rom_json_path.read_text(encoding="utf-8"))
        fingerprint = payload.get("fingerprint", {})
        header = payload.get("header", {})
        from .nds import NdsHeader, RomFingerprint

        runtime_bases["arm9.bin"] = int(header.get("arm9_ram_address", 0))
        matched_profile = match_patch_profile(
            RomFingerprint(
                file_size=int(fingerprint.get("file_size", 0)),
                crc32=int(str(fingerprint.get("crc32", "0")), 0),
                sha1=str(fingerprint.get("sha1", "")),
            ),
            NdsHeader(
                game_title=str(header.get("game_title", "")),
                game_code=str(header.get("game_code", "")),
                maker_code=str(header.get("maker_code", "")),
                unit_code=int(header.get("unit_code", 0)),
                device_type=int(header.get("device_type", 0)),
                device_capacity_code=int(header.get("device_capacity_code", 0)),
                rom_version=int(header.get("rom_version", 0)),
                autostart_flags=int(header.get("autostart_flags", 0)),
                arm9_rom_offset=int(header.get("arm9_rom_offset", 0)),
                arm9_entry_address=int(header.get("arm9_entry_address", 0)),
                arm9_ram_address=int(header.get("arm9_ram_address", 0)),
                arm9_size=int(header.get("arm9_size", 0)),
                arm7_rom_offset=int(header.get("arm7_rom_offset", 0)),
                arm7_entry_address=int(header.get("arm7_entry_address", 0)),
                arm7_ram_address=int(header.get("arm7_ram_address", 0)),
                arm7_size=int(header.get("arm7_size", 0)),
                fnt_offset=int(header.get("fnt_offset", 0)),
                fnt_size=int(header.get("fnt_size", 0)),
                fat_offset=int(header.get("fat_offset", 0)),
                fat_size=int(header.get("fat_size", 0)),
                arm9_overlay_offset=int(header.get("arm9_overlay_offset", 0)),
                arm9_overlay_size=int(header.get("arm9_overlay_size", 0)),
                arm7_overlay_offset=int(header.get("arm7_overlay_offset", 0)),
                arm7_overlay_size=int(header.get("arm7_overlay_size", 0)),
                icon_banner_offset=int(header.get("icon_banner_offset", 0)),
                rom_size_field=int(header.get("rom_size_field", 0)),
                header_size=int(header.get("header_size", 0)),
                logo_crc=int(str(header.get("logo_crc", "0")), 0),
                header_crc=int(str(header.get("header_crc", "0")), 0),
            ),
        )

    overlay_json_path = extract_dir / "arm9_overlays.json"
    if overlay_json_path.exists():
        payload = json.loads(overlay_json_path.read_text(encoding="utf-8"))
        for entry in payload:
            file_name = f"overlay_{int(entry.get('overlay_id', 0)):04d}_file_{int(entry.get('file_id', 0)):04d}.bin"
            runtime_bases[file_name] = int(entry.get("ram_address", 0))

    return matched_profile, runtime_bases


def analyze_extract_dir(extract_dir: Path) -> AnalysisReport:
    _, _, arm_mode, thumb_mode = _load_capstone()

    ranked: list[FileHeuristics] = []
    xor_windows: list[CandidateWindow] = []
    exact_findings: list[ExactFinding] = []
    tracked_callsites: list[TrackedCallsite] = []
    priority_candidates: list[str] = []
    matched_profile, runtime_bases = _load_extract_context(extract_dir)
    runtime_disassembly: dict[tuple[str, str], list[InstructionSnapshot]] = {}
    call_edges: list[tuple[str, str, int, int]] = []

    tracked_targets: dict[str, int] = {}
    arm9_base = runtime_bases.get("arm9.bin")
    if matched_profile is not None and arm9_base is not None:
        for name in ("create_mon_wrapper", "create_mon_core", "shiny_check_wrapper", "shiny_check_predicate"):
            try:
                tracked_targets[name] = arm9_base + matched_profile.address_for(name).address
            except KeyError:
                continue

    for file_path in _iter_code_files(extract_dir):
        arm_cmp, arm_eor, arm_lsr, arm_windows, arm_exact = _scan_mode(file_path, file_path.name, "ARM", arm_mode)
        thumb_cmp, thumb_eor, thumb_lsr, thumb_windows, thumb_exact = _scan_mode(file_path, file_path.name, "THUMB", thumb_mode)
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
        exact_findings.extend(thumb_exact)
        exact_findings.extend(arm_exact)

        file_base_address = runtime_bases.get(file_path.name)
        if file_base_address is not None:
            for mode_name, mode_value in (("ARM", arm_mode), ("THUMB", thumb_mode)):
                runtime_instructions = _disassemble(file_path, mode_value, file_base_address)
                runtime_disassembly[(file_path.name, mode_name)] = runtime_instructions
                for insn in runtime_instructions:
                    if insn.mnemonic not in {"bl", "blx"}:
                        continue
                    target = _parse_target(insn.op_str)
                    if target is None:
                        continue
                    call_edges.append((file_path.name, mode_name, insn.address, target))

    function_xref_counts: dict[int, int] = {}
    for _, mode_name, _, target in call_edges:
        if mode_name != "THUMB":
            continue
        function_xref_counts[target] = function_xref_counts.get(target, 0) + 1

    if tracked_targets:
        for (file_name, mode_name), runtime_instructions in runtime_disassembly.items():
            file_base_address = runtime_bases.get(file_name)
            if file_base_address is None:
                continue
            tracked_callsites.extend(
                find_tracked_callsites(
                    file_name,
                    mode_name,
                    runtime_instructions,
                    tracked_targets,
                    file_base_address=file_base_address,
                    function_xref_counts=function_xref_counts,
                )
            )

    ranked.sort(key=lambda item: (-item.score, item.file_name))
    priority_candidates = sorted(set(priority_candidates))
    xor_windows.sort(key=lambda item: (item.file_name, item.mode, item.address))
    exact_findings.sort(key=lambda item: (item.file_name, item.mode, item.address, item.label))
    tracked_callsites.sort(key=lambda item: (item.label, item.file_name, item.mode, item.address))
    return AnalysisReport(
        extract_dir=extract_dir,
        matched_profile=matched_profile,
        ranked_files=tuple(ranked),
        priority_candidates=tuple(priority_candidates),
        exact_findings=tuple(exact_findings),
        tracked_callsites=tuple(tracked_callsites),
        xor_windows=tuple(xor_windows[:40]),
    )


def ensure_and_analyze_rom(rom_path: Path, extract_dir: Path | None = None) -> AnalysisReport:
    output_dir = extract_dir or default_extract_dir(rom_path)
    if not (output_dir / "arm9.bin").exists() or not (output_dir / "arm9_overlays").exists():
        extract_rom(rom_path, output_dir, include_overlay_files=True)
    report = analyze_extract_dir(output_dir)
    (output_dir / "analysis.json").write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return report
