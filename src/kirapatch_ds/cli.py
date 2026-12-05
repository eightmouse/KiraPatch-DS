from __future__ import annotations

import argparse
import json
from pathlib import Path

from .analysis import ExactFinding, ensure_and_analyze_rom
from .catalog import build_catalog_entries, scan_folder, write_catalog
from .extract import default_extract_dir, extract_rom
from .nds import NdsRom, load_nds_rom
from .patcher import PatchNotSupportedError, PatchRequest, default_output_path, patch_rom


DEFAULT_DIAMOND_ROM = Path(".nds/Pokemon - Diamond Version (Europe) (Rev 5).nds")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect and prepare Nintendo DS Pokemon ROMs for future KiraPatch DS support."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="Inspect one Nintendo DS ROM.")
    inspect_parser.add_argument("rom", type=Path, help="Path to a .nds or .srl ROM.")
    inspect_parser.add_argument("--json", action="store_true", dest="json_output", help="Print JSON.")

    scan_parser = subparsers.add_parser("scan", help="Scan a folder for DS ROMs.")
    scan_parser.add_argument(
        "folder",
        nargs="?",
        type=Path,
        default=Path(".nds"),
        help="Folder to scan. Defaults to .nds.",
    )
    scan_parser.add_argument("--no-recursive", action="store_true", help="Disable recursive scanning.")
    scan_parser.add_argument("--json", action="store_true", dest="json_output", help="Print JSON.")

    catalog_parser = subparsers.add_parser("catalog", help="Scan and write a JSON catalog.")
    catalog_parser.add_argument(
        "folder",
        nargs="?",
        type=Path,
        default=Path(".nds"),
        help="Folder to catalog. Defaults to .nds.",
    )
    catalog_parser.add_argument(
        "--output",
        type=Path,
        default=Path("manifests/rom_catalog.json"),
        help="Output JSON path. Defaults to manifests/rom_catalog.json.",
    )
    catalog_parser.add_argument("--no-recursive", action="store_true", help="Disable recursive scanning.")

    extract_parser = subparsers.add_parser("extract", help="Extract ARM9, ARM7, and overlay data for one ROM.")
    extract_parser.add_argument("rom", type=Path, help="Input ROM path.")
    extract_parser.add_argument(
        "--output",
        type=Path,
        help="Output folder. Defaults to .work/<normalized-rom-name>.",
    )
    extract_parser.add_argument(
        "--skip-overlay-files",
        action="store_true",
        help="Only write metadata JSON files and the main ARM binaries.",
    )
    extract_parser.add_argument("--json", action="store_true", dest="json_output", help="Print JSON summary.")

    analyze_parser = subparsers.add_parser("analyze", help="Run heuristic ARM/Thumb analysis on one ROM.")
    analyze_parser.add_argument(
        "rom",
        nargs="?",
        type=Path,
        default=DEFAULT_DIAMOND_ROM,
        help="ROM to analyze. Defaults to the current Diamond Rev 5 target.",
    )
    analyze_parser.add_argument(
        "--extract-dir",
        type=Path,
        help="Existing extract folder. Defaults to .work/<normalized-rom-name>.",
    )
    analyze_parser.add_argument("--json", action="store_true", dest="json_output", help="Print JSON summary.")

    patch_parser = subparsers.add_parser("patch", help="Attempt to patch a supported ROM.")
    patch_parser.add_argument("rom", type=Path, help="Input ROM path.")
    patch_parser.add_argument("--odds", type=int, required=True, help="Desired shiny odds as 1 in N.")
    patch_parser.add_argument("--output", type=Path, help="Output ROM path.")
    patch_parser.add_argument(
        "--overwrite-output",
        action="store_true",
        help="Allow overwriting an existing output ROM.",
    )
    patch_parser.add_argument(
        "--caller-return-allow",
        dest="caller_return_allowlist",
        action="append",
        type=lambda value: int(value, 0),
        help=(
            "Experimental: only apply rerolls when the CreateMon wrapper returns to this THUMB "
            "caller LR value. Repeatable for targeted diagnostics."
        ),
    )
    patch_parser.add_argument(
        "--level-override",
        type=int,
        help=(
            "Experimental diagnostic: override the CreateMon level with this value instead of rerolling. "
            "Use with --caller-return-allow to mark a specific caller path."
        ),
    )

    return parser


def _format_rom_report(rom: NdsRom) -> str:
    header = rom.header
    lines = [
        f"Path:         {rom.path}",
        f"Title:        {header.game_title or '<blank>'}",
        f"Game code:    {header.game_code or '<blank>'}",
        f"Maker code:   {header.maker_code or '<blank>'}",
        f"Unit code:    {header.unit_code}",
        f"ROM version:  {header.rom_version}",
        f"CRC32:        0x{rom.fingerprint.crc32:08X}",
        f"SHA1:         {rom.fingerprint.sha1}",
        f"File size:    {rom.fingerprint.file_size:,} bytes",
        f"ARM9:         rom=0x{header.arm9_rom_offset:X} size=0x{header.arm9_size:X} entry=0x{header.arm9_entry_address:X}",
        f"ARM7:         rom=0x{header.arm7_rom_offset:X} size=0x{header.arm7_size:X} entry=0x{header.arm7_entry_address:X}",
        f"FNT/FAT:      0x{header.fnt_offset:X}/0x{header.fnt_size:X} | 0x{header.fat_offset:X}/0x{header.fat_size:X}",
        f"Overlays:     arm9=0x{header.arm9_overlay_offset:X}/0x{header.arm9_overlay_size:X} arm7=0x{header.arm7_overlay_offset:X}/0x{header.arm7_overlay_size:X}",
        f"Banner:       0x{header.icon_banner_offset:X}",
        f"Franchise:    {header.franchise_hint or 'Unknown'}",
    ]
    if rom.warnings:
        lines.append("Warnings:")
        for warning in rom.warnings:
            lines.append(f"  - {warning}")
    return "\n".join(lines)


def _print_scan_table(entries: list[tuple[NdsRom, object | None]]) -> None:
    if not entries:
        print("No .nds or .srl files found.")
        return

    path_width = max(14, min(46, max(len(str(rom.path)) for rom, _ in entries)))
    title_width = max(10, min(20, max(len(rom.header.game_title or "<blank>") for rom, _ in entries)))
    header = (
        f"{'Path'.ljust(path_width)}  "
        f"{'Title'.ljust(title_width)}  "
        f"{'Code':4}  "
        f"{'CRC32':10}  "
        f"{'Profile':12}"
    )
    print(header)
    print("-" * len(header))
    for rom, profile in entries:
        path_text = str(rom.path)
        title_text = rom.header.game_title or "<blank>"
        if len(path_text) > path_width:
            path_text = "..." + path_text[-(path_width - 3) :]
        if len(title_text) > title_width:
            title_text = title_text[: title_width - 3] + "..."
        profile_text = profile.slug if profile is not None else "-"
        print(
            f"{path_text.ljust(path_width)}  "
            f"{title_text.ljust(title_width)}  "
            f"{(rom.header.game_code or '-'):4}  "
            f"0x{rom.fingerprint.crc32:08X}  "
            f"{profile_text[:12].ljust(12)}"
        )


def _format_related_addresses(finding: ExactFinding) -> str:
    if not finding.related_addresses:
        return "-"
    return ", ".join(f"{name}=0x{address:X}" for name, address in finding.related_addresses)


def _handle_inspect(args: argparse.Namespace) -> int:
    rom = load_nds_rom(args.rom)
    if args.json_output:
        print(json.dumps(rom.to_dict(), indent=2))
        return 0
    print(_format_rom_report(rom))
    return 0


def _handle_scan(args: argparse.Namespace) -> int:
    recursive = not args.no_recursive
    entries = scan_folder(args.folder, recursive=recursive)
    if args.json_output:
        payload = []
        for rom, profile in entries:
            item = rom.to_dict()
            item["patch_profile"] = profile.slug if profile is not None else None
            payload.append(item)
        print(json.dumps(payload, indent=2))
        return 0
    _print_scan_table(entries)
    return 0


def _handle_catalog(args: argparse.Namespace) -> int:
    recursive = not args.no_recursive
    output = write_catalog(args.folder, args.output, recursive=recursive)
    entries = build_catalog_entries(args.folder, recursive=recursive)
    suffix = "y" if len(entries) == 1 else "ies"
    print(f"Wrote {len(entries)} catalog entr{suffix} to {output}")
    return 0


def _handle_extract(args: argparse.Namespace) -> int:
    output_dir = args.output or default_extract_dir(args.rom)
    report = extract_rom(args.rom, output_dir, include_overlay_files=not args.skip_overlay_files)
    if args.json_output:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    print(f"Extracted:     {report.rom.path}")
    print(f"Output dir:    {report.output_dir}")
    print(f"ARM9 path:     {report.arm9_path}")
    print(f"ARM7 path:     {report.arm7_path}")
    print(f"FAT entries:   {report.fat_entry_count}")
    print(f"ARM9 overlays: {report.arm9_overlay_count}")
    print(f"ARM7 overlays: {report.arm7_overlay_count}")
    return 0


def _summarize_tracked_callsites(report) -> list[str]:
    summary: list[str] = []
    by_label: dict[str, list[object]] = {}
    for callsite in report.tracked_callsites:
        by_label.setdefault(callsite.label, []).append(callsite)
    for label in sorted(by_label):
        hits = by_label[label]
        files = sorted({hit.file_name for hit in hits})
        summary.append(f"  {label}: {len(hits)} hit(s) across {len(files)} file(s) -> {', '.join(files)}")
    return summary


def _handle_analyze(args: argparse.Namespace) -> int:
    report = ensure_and_analyze_rom(args.rom, extract_dir=args.extract_dir)
    if args.json_output:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    print(f"Analyzed:      {args.rom}")
    print(f"Extract dir:   {report.extract_dir}")
    if report.matched_profile is None:
        print("Matched:       <none>")
    else:
        print(f"Matched:       {report.matched_profile.slug} ({report.matched_profile.label})")
        if report.matched_profile.addresses:
            print("Profile map:")
            for address in report.matched_profile.addresses:
                print(f"  {address.name}: {address.file_name} {address.mode} 0x{address.address:X}")
    if report.exact_findings:
        print("Exact findings:")
        for finding in report.exact_findings[:12]:
            print(
                f"  {finding.label}: {finding.file_name} {finding.mode} 0x{finding.address:X} "
                f"confidence={finding.confidence:.2f}"
            )
            print(f"    related: {_format_related_addresses(finding)}")
    else:
        print("Exact findings: <none>")
    if report.tracked_callsites:
        print("Tracked callsites:")
        for line in _summarize_tracked_callsites(report):
            print(line)
    else:
        print("Tracked callsites: <none>")
    print(f"Priority set:  {', '.join(report.priority_candidates) if report.priority_candidates else '<none>'}")
    print("Top candidates:")
    for entry in report.ranked_files[:10]:
        print(
            f"  {entry.file_name}: score={entry.score} "
            f"thumb_cmp={entry.thumb_cmp_7_8} thumb_eor={entry.thumb_eor} thumb_lsr16={entry.thumb_lsr_16} "
            f"arm_cmp={entry.arm_cmp_7_8} arm_eor={entry.arm_eor} arm_lsr16={entry.arm_lsr_16}"
        )
    return 0

def _handle_patch(args: argparse.Namespace) -> int:
    output = args.output or default_output_path(args.rom, args.odds)
    request = PatchRequest(
        input_rom=args.rom,
        output_rom=output,
        odds=args.odds,
        overwrite_output=args.overwrite_output,
        caller_return_allowlist=tuple(args.caller_return_allowlist or ()),
        level_override=args.level_override,
    )
    try:
        result = patch_rom(request)
    except PatchNotSupportedError as exc:
        print(f"Patch refused: {exc}")
        return 2
    except NotImplementedError as exc:
        print(f"Patch pipeline pending: {exc}")
        return 3
    print(f"Patched ROM:   {result.output_rom}")
    print(f"Roll budget:   {result.plan.reroll_attempts} total roll(s)")
    print(f"Effective:     ~1/{result.plan.effective_one_in:.3f}")
    if result.plan.reroll_capped:
        print("Warning:       reroll attempts were capped for stability.")
    print(f"Modified:      {'yes' if result.modified else 'no'}")
    for change in result.changes:
        print(f"  - {change}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "inspect":
            return _handle_inspect(args)
        if args.command == "scan":
            return _handle_scan(args)
        if args.command == "catalog":
            return _handle_catalog(args)
        if args.command == "extract":
            return _handle_extract(args)
        if args.command == "analyze":
            return _handle_analyze(args)
        if args.command == "patch":
            return _handle_patch(args)
    except (FileNotFoundError, NotADirectoryError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1

    parser.error(f"Unhandled command: {args.command}")
    return 1
