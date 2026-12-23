"""Third colors, splashes, and the submitted deck's colors (analysis.pick_colors / deck_colors)."""
import json
import unittest
from pathlib import Path

from tests import arena_log as log
from tests import test_draft_coach as base
from tests.test_results import BASICS, EVENT, MAIN, POOL, SIDE
from mtgdraft import analysis, etl, logread, results


def cards(*costs):
    """cards(("{1}{W}", 8), "{2}{U/B}") -> eight white cards and a hybrid one."""
    out = []
    for c in costs:
        mana, n = c if isinstance(c, tuple) else (c, 1)
        out += [{"mana": mana, "type": "Creature"}] * n
    return out


class FromPicks(unittest.TestCase):
    def colors(self, *costs):
        return analysis.pick_colors(cards(*costs))

    def test_two_colors_with_strays_stay_two(self):
        self.assertEqual(self.colors(("{1}{W}", 12), ("{U}", 10), ("{2}{R}", 3), ("{G}", 2)), "WU")

    def test_a_third_color_as_deep_as_the_second_counts(self):
        self.assertEqual(self.colors(("{1}{G}", 9), ("{2}{U}", 7), ("{1}{W}", 6)), "WUG")

    def test_a_few_early_picks_do_not_make_three_colors(self):
        self.assertEqual(self.colors("{W}", "{U}", "{B}"), "WU")

    def test_gold_cards_with_a_main_color_are_a_splash(self):
        self.assertEqual(self.colors(("{1}{G}", 10), ("{2}{U}", 9), ("{2}{U}{R}", 2)), "UGr")

    def test_gold_cards_that_need_two_of_it_are_not(self):
        self.assertEqual(self.colors(("{1}{G}", 10), ("{2}{U}", 9), ("{U}{R}{R}", 2)), "UG")

    def test_nothing_yet(self):
        self.assertEqual((self.colors(), self.colors("{3}")), ("", ""))


class FromTheDeck(unittest.TestCase):
    def test_every_card_in_the_deck_is_castable(self):
        for deck in (cards(("{1}{G}", 9), ("{2}{U}", 8), ("{W}{W}", 1), ("{3}{B}", 2)),
                     cards(("{1}{G}", 9), ("{2}{U}", 8), "{R}{W}"), cards(("{1}{G}", 20), "{U/B}"),
                     cards(("{G}", 9), ("{U}", 9), ("{2}{W}", 4))):
            colors = analysis.deck_colors(deck)
            self.assertEqual([c["mana"] for c in deck if not analysis._castable_in(c, colors)], [], colors)

    def test_a_small_third_color_is_a_splash(self):
        self.assertEqual(analysis.deck_colors(cards(("{1}{G}", 9), ("{2}{U}", 8), ("{3}{B}", 3))), "UGb")
        self.assertEqual(analysis.deck_colors(cards(("{1}{G}", 9), ("{2}{U}", 8), ("{3}{B}", 4))), "UBG")

    def test_an_unreadable_deck_gives_no_answer(self):
        self.assertEqual(analysis.deck_colors(cards("{G}") + [{"color": "?", "type": "(lookup failed)"}] * 3), "")


class Castable(unittest.TestCase):
    def test_a_splash_pays_for_one_pip(self):
        for mana, ok in (("{2}{W}", True), ("{G}{W}", True), ("{W}{W}", False), ("{W/B}", True), ("{B}", False)):
            self.assertEqual(analysis._castable_in({"mana": mana}, "UGw"), ok, mana)

    def test_either_side_of_a_split_card_is_enough(self):
        self.assertTrue(analysis._castable_in({"mana": "{1}{G} // {2}{R}"}, "UG"))
        self.assertFalse(analysis._castable_in({"mana": "{1}{B} // {2}{R}"}, "UG"))

    def test_colors_typed_in_small_letters_are_plain_colors(self):
        self.assertTrue(analysis._castable_in({"mana": "{U}{U}"}, "ur"))


class Tribes(unittest.TestCase):
    def tribes(self, text):
        return (analysis._tribal_payoff({"text": text}) or {}).get("tribes")

    def test_a_trigger_at_the_start_of_a_sentence_counts(self):
        self.assertEqual(self.tribes("Whenever a Bird enters, draw a card."), ["Bird"])
        self.assertEqual(self.tribes("Whenever another Squirrel you control enters, scry 1."), ["Squirrel"])

    def test_plurals_become_the_type_printed_on_the_creature(self):
        for many, one in (("Heroes", "Hero"), ("Allies", "Ally"), ("Werewolves", "Werewolf"),
                          ("Zombies", "Zombie"), ("Faeries", "Faerie")):
            self.assertEqual(self.tribes(f"Other {many} you control get +1/+1."), [one])

    def test_things_that_are_no_creature_type_are_not_a_tribe(self):
        for text in ("Whenever an Aura enters, draw a card.", "Whenever an Equipment enters, scry 1.",
                     "This spell costs {1} less for each Forest you control."):
            self.assertIsNone(self.tribes(text), text)


class InTheTool(base.CoachTest):
    """The fixtures' cards cost {1}{W}, {1}{U}, ... by their id, so a deck of any colors can be put together."""

    def save(self, *lines):
        self.stream.write_text("".join(lines))
        out = self.coach("results", "scan")
        return out, json.loads(next(self.drafts.glob("DFT_*/draft.json")).read_text())

    def recost(self, costs):
        path = Path(self.cache / "scryfall_arena.json")
        scry = json.loads(path.read_text())
        for i, cid in enumerate(MAIN[:23]):
            scry.setdefault(cid, dict(scry["94979"]))["mana"] = costs[i % len(costs)]
        for cid in BASICS:
            scry[cid] = {**scry["94979"], "mana": "", "type": "Land", "type_line": "Basic Land — Forest"}
        path.write_text(json.dumps(scry))

    def test_the_submitted_deck_decides_from_then_on(self):
        self.recost(["{1}{W}", "{1}{B}", "{1}{R}"])
        state, _n, _path = self.refresh(base.QUICK, colors_explicit=False)
        self.assertNotEqual(state["analysis"]["colors"], "WBR")
        (next(self.drafts.glob("DFT_*")) / "replay.md").write_text(
            f"**Final deck: {state['analysis']['colors'] or '—'}** · lean")
        _out, saved = self.save(log.course(EVENT, POOL), log.submit(EVENT, MAIN, SIDE))
        self.assertEqual(saved["analysis"]["colors"], "WBR")
        state, _n, _path = self.refresh(base.QUICK)         # rebuilding it doesn't go back to the guess
        self.assertEqual(state["analysis"]["colors"], "WBR")
        self.assertEqual(logread.infer_colors(POOL, self.cfg(set="DFT")), "WBR")
        self.assertEqual(json.loads((self.drafts / "current.json").read_text())["analysis"]["colors"], "WBR")
        self.assertIn("**Final deck: WBR**", next(self.drafts.glob("DFT_*/replay.md")).read_text())

    def test_another_drafts_deck_does_not_decide(self):
        self.recost(["{1}{W}", "{1}{B}", "{1}{R}"])
        self.refresh(base.QUICK)
        self.save(log.course(EVENT, POOL), log.submit(EVENT, MAIN, SIDE))
        self.assertEqual(results.submitted_colors(POOL[:20]), "")
        self.assertEqual(results.submitted_colors([str(int(i) + 300000) for i in POOL]), "")

    def test_the_running_state_sees_a_third_color(self):
        taken = [{**c, "id": str(i), "cmc": 2} for i, c in
                 enumerate(cards(("{1}{G}", 8), ("{2}{U}", 7), ("{1}{W}", 6)))]
        self.assertEqual(etl._running_metrics(taken, [], [], {})["colors"], "WUG")

    def test_the_table_explains_a_splash(self):
        out = self.coach("rank", "--set", "DFT", "--colors", "BGw", "--brief", "94979")
        self.assertIn("on-color = BGw)  ·  splashing white", out)


if __name__ == "__main__":
    unittest.main()
