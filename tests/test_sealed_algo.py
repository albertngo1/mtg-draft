"""The Sealed deck builder (src/sealed_algo.py) on made-up pools."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import sealed_algo   # noqa: E402


def build(*groups):
    """build(("w", "{W}", "Creature", 12, 0.56), ...): that many different cards, each a bit worse."""
    db = {f"{name}{i}": {"mana_cost": cost, "types": [kind], "cmc": 3, "rarity": "common", "gih": rate - i / 1000}
          for name, cost, kind, n, rate in groups for i in range(n)}
    scores = {n: {"score": c["gih"], "play_adj": 1.0} for n, c in db.items()}
    return sealed_algo.build(list(db), db, scores, {p: 0 for p in sealed_algo.PAIRS})


class Build(unittest.TestCase):
    def test_the_deck_is_always_forty_cards(self):
        for white in range(4, 20):
            for duals in range(4):
                deck = build(("w", "{W}", "Creature", white, 0.6), ("u", "{U}", "Creature", 22 - white, 0.6),
                             ("rock", "{3}", "Artifact", 1, 0.6), ("dual", "", "Land", duals, 0.6))
                total = len(deck["spells"]) + len(deck["utility_lands"]) + sum(deck["basics"].values())
                self.assertEqual(total, 40, (white, duals, deck["basics"]))

    def test_only_hybrid_costs_still_get_lands(self):
        self.assertEqual(sum(build(("h", "{W/U}", "Creature", 23, 0.6))["basics"].values()), 17)

    def test_the_cards_just_below_the_line_are_not_in_the_deck(self):
        deck = build(("spell", "{W}", "Instant", 14, 0.6), ("bear", "{U}", "Creature", 16, 0.5))
        self.assertEqual(deck["creatures"], sealed_algo.CREATURE_FLOOR)
        self.assertEqual(set(deck["cut"]) & set(deck["spells"]), set())
        self.assertIn("spell13", deck["cut"])           # made room for a creature


if __name__ == "__main__":
    unittest.main()
