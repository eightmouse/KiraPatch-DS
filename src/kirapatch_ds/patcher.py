from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .nds import NdsRom, load_nds_rom
from .profiles import PatchProfile, match_patch_profile


class PatchNotSupportedError(RuntimeError):
    pass


@dataclass(frozen=True)
class PatchRequest:
    input_rom: Path
    output_rom: Path
    odds: int
    overwrite_output: bool = False


@dataclass(frozen=True)
class PatchContext:
    rom: NdsRom
    profile: PatchProfile
    request: PatchRequest


def default_output_path(input_rom: Path, odds: int) -> Path:
    suffix = input_rom.suffix or ".nds"
    return input_rom.with_name(f"{input_rom.stem}.shiny_1in{odds}{suffix}")


def prepare_patch_context(request: PatchRequest) -> PatchContext:
    if request.odds <= 0:
        raise ValueError("--odds must be a positive integer.")

    rom = load_nds_rom(request.input_rom)
    profile = match_patch_profile(rom.fingerprint, rom.header)
    if profile is None:
        raise PatchNotSupportedError(
            "No patch profile exists yet for this ROM fingerprint. "
            "Inspect and catalog the dump first, then we can add support for this exact revision."
        )
    return PatchContext(rom=rom, profile=profile, request=request)


def patch_rom(request: PatchRequest) -> PatchContext:
    context = prepare_patch_context(request)

    if context.request.output_rom.exists() and not context.request.overwrite_output:
        raise FileExistsError(
            f"Output ROM already exists: {context.request.output_rom}. "
            "Pass --overwrite-output to replace it."
        )

    raise NotImplementedError(
        f"Patch profile '{context.profile.slug}' exists, but DS patch injection is not implemented yet."
    )
