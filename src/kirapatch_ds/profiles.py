from __future__ import annotations

from dataclasses import dataclass

from .nds import NdsHeader, RomFingerprint


@dataclass(frozen=True)
class ProfileAddress:
    name: str
    file_name: str
    mode: str
    address: int

    def to_dict(self) -> dict[str, int | str]:
        return {
            "name": self.name,
            "file_name": self.file_name,
            "mode": self.mode,
            "address": self.address,
        }


@dataclass(frozen=True)
class PatchProfile:
    slug: str
    label: str
    sha1: str
    crc32: int
    game_code: str
    notes: str = ""
    arm9_hook_cave_offset: int | None = None
    arm9_hook_cave_size: int | None = None
    addresses: tuple[ProfileAddress, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "slug": self.slug,
            "label": self.label,
            "sha1": self.sha1,
            "crc32": f"0x{self.crc32:08X}",
            "game_code": self.game_code,
            "notes": self.notes,
            "arm9_hook_cave_offset": self.arm9_hook_cave_offset,
            "arm9_hook_cave_size": self.arm9_hook_cave_size,
            "addresses": [address.to_dict() for address in self.addresses],
        }

    def address_for(self, name: str) -> ProfileAddress:
        for address in self.addresses:
            if address.name == name:
                return address
        raise KeyError(name)


SUPPORTED_PATCH_PROFILES: tuple[PatchProfile, ...] = (
    PatchProfile(
        slug="diamond-eu-rev5",
        label="Pokemon - Diamond (EU) Rev 5",
        sha1="66d2fbfb0dbc1f86a3d726971196989b950092bc",
        crc32=0xDCF7050B,
        game_code="ADAE",
        notes=(
            "Current primary Gen 4 target. Diamond EU Rev 5 ARM9 contains an exact "
            "PID/OTID shiny XOR compare, a reusable shiny predicate, and surrounding "
            "mon-creation helpers that are now tracked here."
        ),
        arm9_hook_cave_offset=0xF5CBC,
        arm9_hook_cave_size=0x58,
        addresses=(
            ProfileAddress("create_mon_wrapper", "arm9.bin", "THUMB", 0x66ACC),
            ProfileAddress("create_mon_core_callsite", "arm9.bin", "THUMB", 0x66AF4),
            ProfileAddress("create_mon_core", "arm9.bin", "THUMB", 0x66B64),
            ProfileAddress("shiny_xor_compare", "arm9.bin", "THUMB", 0x66BCA),
            ProfileAddress("shiny_reroll_branch", "arm9.bin", "THUMB", 0x66BD2),
            ProfileAddress("shiny_check_wrapper", "arm9.bin", "THUMB", 0x68A88),
            ProfileAddress("shiny_check_predicate", "arm9.bin", "THUMB", 0x68AAC),
            ProfileAddress("rng16_helper", "arm9.bin", "THUMB", 0x1B9EC),
            ProfileAddress("pid_mod_25_helper", "arm9.bin", "THUMB", 0x68884),
        ),
    ),
)


def match_patch_profile(fingerprint: RomFingerprint, header: NdsHeader) -> PatchProfile | None:
    for profile in SUPPORTED_PATCH_PROFILES:
        if fingerprint.sha1.lower() != profile.sha1.lower():
            continue
        if fingerprint.crc32 != profile.crc32:
            continue
        if header.game_code != profile.game_code:
            continue
        return profile
    return None

