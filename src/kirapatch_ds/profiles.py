from __future__ import annotations

from dataclasses import dataclass

from .nds import NdsHeader, RomFingerprint


@dataclass(frozen=True)
class PatchProfile:
    slug: str
    label: str
    sha1: str
    crc32: int
    game_code: str
    notes: str = ""


SUPPORTED_PATCH_PROFILES: tuple[PatchProfile, ...] = ()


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
