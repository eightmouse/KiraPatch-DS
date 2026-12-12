from __future__ import annotations

import unittest

from kirapatch_ds import diamond_wild as dw


class GameProfileTests(unittest.TestCase):
    def test_copied_functions_keep_their_size_in_every_game(self) -> None:
        # A function and its end must move together; a range that shifts one but not
        # the other truncates the copy (this happened with Pearl's range once).
        for game in dw.GAMES.values():
            if game.entries is not None:              # HeartGold/SoulSilver: their own code, own sizes
                continue
            for name, (start, end, _) in dw.helpers_for(game).items():
                reference = dw.HELPERS[name]
                self.assertEqual(end - start, reference[1] - reference[0], f"{game.key}: {name}")
            for entry, reference in zip(dw.entries_for(game), dw.ENTRIES):
                self.assertEqual(entry.end - entry.start, reference.end - reference.start, f"{game.key}: {entry.name}")

    def test_every_redirect_resolves_to_a_stand_in_or_a_copy(self) -> None:
        for entries, helpers in ((dw.ENTRIES, dw.HELPERS), (dw.HGSS_ENTRIES, dw.HGSS_HELPERS)):
            names = set(helpers) | {e.name for e in entries}
            for entry in entries:
                for target in entry.redirects.values():
                    self.assertTrue(target in names or target.startswith(("stub_", "fast_")), target)
            for _, _, redirects in helpers.values():
                for target in redirects.values():
                    self.assertTrue(target in names or target.startswith(("stub_", "fast_")), target)

    def test_hgss_ranges_are_ordered_and_categorised(self) -> None:
        for name, (start, end, _) in dw.HGSS_HELPERS.items():
            self.assertLess(start, end, name)
        for entry in dw.HGSS_ENTRIES:
            self.assertLess(entry.start, entry.end, entry.name)
        names = [n for entries in dw.HGSS_CATEGORIES.values() for n in entries]
        self.assertEqual(sorted(names), sorted(e.name for e in dw.HGSS_ENTRIES))
        self.assertTrue(set(dw.HGSS_CATEGORIES) <= set(dw.CATEGORIES))   # the app's switches cover them

    def test_games_are_found_by_checksum_and_key(self) -> None:
        keys = {"diamond", "pearl", "platinum", "heartgold", "soulsilver"}
        keys |= {k + "-us" for k in keys}
        self.assertEqual({g.key for g in dw.GAMES.values()}, keys)
        self.assertEqual(set(dw.GAMES_BY_KEY), keys)
        self.assertEqual(dw.HEARTGOLD_EU.at(dw.RNG_STATE), 0x021D15A8)  # [0x021D15A4 + 4], as in Platinum
        self.assertEqual(dw.PLATINUM_EU.at(dw.RNG_STATE), 0x021BFB14)   # [0x021BFB10 + 4], not the pointer



class UsReleaseTests(unittest.TestCase):
    def test_us_profiles_are_the_eu_profiles_under_their_own_checksums(self) -> None:
        for game in dw.GAMES.values():
            if not game.key.endswith("-us"):
                continue
            eu = dw.GAMES_BY_KEY[game.key.removesuffix("-us")]
            self.assertNotEqual(game.sha1, eu.sha1)
            self.assertIn("(USA)", game.name)
            self.assertEqual((game.addresses, game.overlays, game.entries, game.helpers, game.categories, game.moved),
                             (eu.addresses, eu.overlays, eu.entries, eu.helpers, eu.categories, eu.moved))


class CategoryTests(unittest.TestCase):
    def test_every_entry_belongs_to_exactly_one_category(self) -> None:
        names = [n for entries in dw.CATEGORIES.values() for n in entries]
        self.assertEqual(sorted(names), sorted(e.name for e in dw.ENTRIES))

    def test_rejects_unknown_or_empty_categories(self) -> None:  # checked before the dump is identified
        with self.assertRaises(ValueError):
            dw.patch_wild(b"", 64, {"wild", "trainers"})
        with self.assertRaises(ValueError):
            dw.patch_wild(b"", 64, set())


if __name__ == "__main__":
    unittest.main()


def test_program_fingerprints_name_supported_profiles() -> None:
    for fingerprint, key in dw.PROGRAMS.items():
        assert len(fingerprint) == 40 and key in dw.GAMES_BY_KEY


def test_twins_point_at_their_base() -> None:
    for game in dw.GAMES.values():
        if game.key.endswith("-us"):
            assert game.base == game.key.removesuffix("-us")
            assert dw.GAMES_BY_KEY[game.base].base == ""


def test_game_for_finds_a_twin_by_its_program(monkeypatch) -> None:
    rom = bytearray(0x200)
    rom[0x0C:0x10] = b"CPUF"
    rom[0x1E] = 1
    monkeypatch.setattr(dw, "program_fingerprint", lambda data: "66e564159dce8f390f50ba6d94b69b9edcef36c2")
    game = dw.game_for(bytes(rom))
    assert game is not None and game.base == "platinum" and game.sha1 not in dw.GAMES
    assert game.name == "Pokemon - Platinum Version (French, version 1)"
    assert game.addresses == dw.PLATINUM_EU.addresses
    monkeypatch.setattr(dw, "program_fingerprint", lambda data: "0" * 40)
    assert dw.game_for(bytes(rom)) is None


def test_game_for_rejects_junk() -> None:
    assert dw.game_for(b"not a rom") is None


def test_signature_records_odds_switches_and_game() -> None:
    signature = dw._signature(64, {"wild", "eggs"}, dw.PLATINUM_US)
    assert len(signature) == dw.SIGNATURE.size == 32
    tag, major, minor, patch, odds, mask, key = dw.SIGNATURE.unpack(signature)
    assert tag == b"KPDS" and odds == 64 and key.rstrip(b"\0") == b"platinum-us"
    assert [name for i, name in enumerate(sorted(dw.CATEGORIES)) if mask >> i & 1] == ["eggs", "wild"]
    assert f"{major}.{minor}.{patch}" == dw.__version__


def test_patched_info_ignores_other_files() -> None:
    assert dw.patched_info(b"not a rom") is None
    assert dw.patched_info(bytes(0x4000)) is None
