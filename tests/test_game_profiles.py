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
