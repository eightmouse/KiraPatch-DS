#!/usr/bin/env python3
"""Check every Pokemon in a Gen 4 save with PKHeX.Core, headless and read-only.

Ported from the Gen 3 KiraPatch checker. PKHeX.Core loads the save itself (a
copy, so the original is never touched) and runs its legality analysis on the
party and every box. Nothing is repaired or written back.

One-time setup, from a trusted local PKHeX.Core.dll and PowerShell 7 on .NET 10:

    python tools/pkhex_check_save.py prepare --core PATH\\PKHeX.Core.dll --pwsh PATH\\pwsh.exe

Then:

    python tools/pkhex_check_save.py check .work/diamond_test.sav [--output report.json]

Exit code 0 if every Pokemon is legal, 1 if any isn't, 2 on errors.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "tools" / "pkhex_headless"
RUNTIME = ROOT / "artifacts" / "legality_runtime"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def host(pwsh: str, mode: str, *extra: str, timeout: float = 120) -> dict:
    command = [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(SOURCES / "host.ps1"),
               "-Mode", mode, "-Core", str(RUNTIME / "PKHeX.Core.dll"), "-Source", str(SOURCES / "Runner.cs"),
               "-Assembly", str(RUNTIME / "KiraLegality4.dll"), *extra]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"PKHeX host failed ({result.returncode}): {result.stderr[-3000:]}")
    payload = json.loads(result.stdout)
    if payload.get("schema_version") != 1:
        raise ValueError("unexpected response from the PKHeX host")
    return payload


def prepare(core: Path, pwsh: Path) -> dict:
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)              # a fresh build every time; the pin is written last
    RUNTIME.mkdir(parents=True)
    shutil.copyfile(core, RUNTIME / "PKHeX.Core.dll")
    info = host(str(pwsh), "build")
    pin = {
        "schema_version": 1, "engine_version": info["engine_version"], "host_runtime": info["host_runtime"],
        "pwsh": str(pwsh.resolve()),
        "runtime_files": {name: sha256(RUNTIME / name) for name in ("PKHeX.Core.dll", "KiraLegality4.dll")},
        "source_files": {name: sha256(SOURCES / name) for name in ("Runner.cs", "host.ps1")},
    }
    (RUNTIME / "runtime.json").write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")
    return pin


def load_pin() -> dict:
    pin = json.loads((RUNTIME / "runtime.json").read_text(encoding="utf-8"))
    for name, digest in pin["runtime_files"].items():
        if sha256(RUNTIME / name) != digest:
            raise ValueError(f"{name} changed since prepare; run prepare again")
    for name, digest in pin["source_files"].items():
        if sha256(SOURCES / name) != digest:
            raise ValueError(f"{name} changed since prepare; run prepare again")
    return pin


def check(save: Path) -> dict:
    pin = load_pin()
    with tempfile.TemporaryDirectory(prefix="legality_", dir=RUNTIME) as directory:
        copy = Path(directory) / "save.sav"
        shutil.copyfile(save, copy)
        request = Path(directory) / "request.json"
        request.write_text(json.dumps({"schema_version": 1, "save": str(copy)}), encoding="utf-8")
        report = host(pin["pwsh"], "check", "-Request", str(request))
    if report["engine_sha256"] != pin["runtime_files"]["PKHeX.Core.dll"]:
        raise ValueError("the PKHeX.Core that ran is not the pinned one")
    if report["save_sha256"] != hashlib.sha256(save.read_bytes()).hexdigest():
        raise ValueError("the checked save is not the given one")
    return report


def summary(report: dict) -> str:
    lines = [f"{report['save_type']} ({report['game']}), PKHeX.Core {report['engine_version']}: "
             f"{len(report['results'])} Pokemon"]
    for mon in report["results"]:
        problems = [f"{c['identifier']}: {c['code']}" for c in mon["checks"] if not c["valid"]]
        fishy = [f"{c['identifier']}: {c['code']}" for c in mon["checks"] if c["severity"] == "Fishy"]
        verdict = "legal" if mon["valid"] else "NOT LEGAL"
        lines.append(f"  {mon['where']:>16}  #{mon['species']:<3} L{mon['level']:<3}"
                     f"{' shiny' if mon['is_shiny'] else '      '}  {verdict:<9} {mon['encounter']} ({mon['pidiv']})"
                     + (f"  problems: {problems}" if problems else "") + (f"  fishy: {fishy}" if fishy else ""))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("prepare", help="pin PKHeX.Core and build the runner")
    setup.add_argument("--core", type=Path, required=True)
    setup.add_argument("--pwsh", type=Path, required=True)
    run = sub.add_parser("check", help="check every Pokemon in a save")
    run.add_argument("save", type=Path)
    run.add_argument("--output", type=Path, help="write the full report (JSON) here")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            print(json.dumps(prepare(args.core, args.pwsh), indent=2))
            return 0
        if args.output and args.output.exists():
            raise ValueError("output already exists; refusing to overwrite it")
        report = check(args.save)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(summary(report))
        return 0 if all(mon["valid"] for mon in report["results"]) else 1
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
