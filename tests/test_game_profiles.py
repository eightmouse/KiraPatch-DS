from __future__ import annotations

import unittest

from kirapatch_ds import diamond_wild as dw


class GameProfileTests(unittest.TestCase):
    def test_copied_functions_keep_their_size_in_every_game(self) -> None:
        # A function and its end must move together; a range that shifts one but not
        # the other truncates the copy (this happened with Pearl's range once).
        for game in dw.GAMES.values():
            for name, (start, end, _) in dw.helpers_for(game).items():
                reference = dw.HELPERS[name]
                self.assertEqual(end - start, reference[1] - reference[0], f"{game.key}: {name}")
            for entry, reference in zip(dw.entries_for(game), dw.ENTRIES):
                self.assertEqual(entry.end - entry.start, reference.end - reference.start, f"{game.key}: {entry.name}")

    def test_every_redirect_resolves_to_a_stand_in_or_a_copy(self) -> None:
        names = set(dw.HELPERS) | {e.name for e in dw.ENTRIES}
        for entry in dw.ENTRIES:
            for target in entry.redirects.values():
                self.assertTrue(target in names or target.startswith(("stub_", "fast_")), target)
        for _, _, redirects in dw.HELPERS.values():
            for target in redirects.values():
                self.assertTrue(target in names or target.startswith(("stub_", "fast_")), target)

    def test_games_are_found_by_checksum_and_key(self) -> None:
        self.assertEqual({g.key for g in dw.GAMES.values()}, {"diamond", "pearl", "platinum"})
        self.assertEqual(set(dw.GAMES_BY_KEY), {"diamond", "pearl", "platinum"})
        self.assertEqual(dw.PLATINUM_EU.at(dw.RNG_STATE), 0x021BFB14)   # [0x021BFB10 + 4], not the pointer



class CategoryTests(unittest.TestCase):
    def test_every_entry_belongs_to_exactly_one_category(self) -> None:
        names = [n for entries in dw.CATEGORIES.values() for n in entries]
        self.assertEqual(sorted(names), sorted(e.name for e in dw.ENTRIES))

    def test_rejects_unknown_or_empty_categories(self) -> None:
        with self.assertRaises(ValueError):
            dw.patch_wild(b"", 64, {"wild", "trainers"})
        with self.assertRaises(ValueError):
            dw.patch_wild(b"", 64, set())


if __name__ == "__main__":
    unittest.main()
