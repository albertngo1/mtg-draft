"""What a lost game's review says, and what it admits it can't tell (gamelog.py)."""
import json
import unittest

from tests import arena_log as log
from tests.arena_log import ME, THEM, Play
from tests.test_results import EVENT, MAIN, POOL, SIDE, ResultsTest

BEAR, TRICK, LAND = POOL[0], POOL[1], POOL[2]


def held_game():
    """Turn 1: a land, and a creature the player could cast but doesn't. Turn 3: they cast it."""
    g = Play()
    land, bear = g.draw(LAND, "Land"), g.draw(BEAR, "Creature")
    trick, foe = g.draw(TRICK, "Instant"), g.draw("77001", "Creature", THEM)
    g.turn(1, ME); g.play(land, "PlayLand"); g.options([bear, trick])
    g.turn(2, THEM); g.play(foe); g.hit(foe, ME, 3, 17)
    g.turn(3, ME); g.options([bear, trick]); g.play(bear, tap=[land]); g.options([], [trick])
    g.turn(4, THEM); g.hit(foe, ME, 3, 14)
    g.turn(5, ME); g.hit(bear, THEM, 2, 18)
    return g


class Review(ResultsTest):
    def played(self, *games, reason="Game", won=False, results=None):
        self.draft_then(log.course(EVENT, POOL), log.match(
            "m1", EVENT, MAIN, SIDE, won=won, reason=reason, middle="".join(g.lines() for g in games), games=results))
        return self.coach("review")

    def rows(self, n=1):
        return json.loads(next(self.drafts.glob(f"DFT_*/games/m1-{n}.json")).read_text())["turns"]

    def test_a_creature_held_with_the_mana_for_it_is_named(self):
        out = self.played(held_game())
        self.assertIn("Threats held: on 1 of the 2 turns", out)
        self.assertIn(f"your turn 1, 1 land: Card {BEAR}\n", out)
        self.assertNotIn(f"Card {TRICK}\n", out)            # holding a trick is not a held threat
        self.assertEqual([r["held"] for r in self.rows() if r["me"]], [sorted([BEAR, TRICK]), [], None])

    def test_damage_goes_to_whoever_dealt_it(self):
        out = self.played(held_game())
        self.assertIn("you dealt 2 in combat, and took 6.", out)
        self.assertIn("You attacked on 1 of your 3 turns", out)

    def test_conceding_at_a_healthy_life_total_is_pointed_out(self):
        out = self.played(held_game(), reason="Concede")
        self.assertIn("you conceded on turn 5 at 14 life to 18", out)
        self.assertIn("wasn't lost yet by life alone; the log can't tell", out)

    def test_conceding_when_nearly_dead_is_not(self):
        g = held_game()
        g.turn(6, THEM); g.hit(next(iter(g.cards)), ME, 0, 4)
        out = self.played(g, reason="Concede")
        self.assertIn("at 4 life", out)
        self.assertNotIn("by life alone", out)

    def test_dying_shows_zero_life(self):
        g = held_game()
        g.turn(6, THEM); g.hit(104, ME, 14, 0)              # Arena leaves lifeTotal out at zero
        self.assertIn("you at 0 life, the opponent at 18", self.played(g))

    def test_it_says_when_it_cannot_tell(self):
        g = Play()
        lands = [g.draw(LAND, "Land") for _ in range(4)]
        a, b = g.draw(BEAR, "Creature"), g.draw(MAIN[5], "Creature")
        for i in lands:
            g.field.append(i); g.hands[ME].remove(i)
        g.turn(1, ME); g.options([a, b]); g.play(a, tap=lands[:1])      # three lands left, no new list
        g.turn(2, THEM); g.turn(3, ME)
        out = self.played(g)
        self.assertIn("can't tell for 1 other turn", out)
        self.assertNotIn("Threats held: on", out)

    def test_a_flash_creature_cast_on_the_opponents_turn_was_not_held(self):
        g = Play()
        land, bear = g.draw(LAND, "Land"), g.draw(BEAR, "Creature")
        g.turn(1, ME); g.play(land, "PlayLand"); g.options([bear])
        g.turn(2, THEM); g.play(bear)
        g.turn(3, ME)
        self.assertIn("Threats held: none", self.played(g))

    def test_land_trouble_is_counted(self):
        g = Play()
        g.draw(BEAR, "Creature")
        for t in (1, 3, 5):
            g.turn(t, ME); g.options(); g.turn(t + 1, THEM)
        self.assertIn("you had none to add on your turn 1, your turn 2, your turn 3", self.played(g))

    def test_a_recording_that_starts_mid_game_says_so(self):
        lines = held_game().out[7:]                         # from turn 2 on
        self.draft_then(log.course(EVENT, POOL), log.room("m1", EVENT, 1794530000000),
                        "".join(log.gre(m) for m in lines),
                        log.room("m1", EVENT, 1794530600000, [log.result(THEM, scope="Game"), log.result(THEM)]))
        out = self.coach("review")
        self.assertIn("The recording starts at turn 2", out)
        self.assertIn("already in play may be missing", out)

    def test_a_half_game_never_replaces_the_whole_one(self):
        whole = log.match("m1", EVENT, MAIN, SIDE, won=False, middle=held_game().lines())
        half = log.match("m1", EVENT, MAIN, SIDE, won=False, middle="".join(map(log.gre, held_game().out[-3:])))
        self.draft_then(log.course(EVENT, POOL), whole, half)
        self.assertEqual(len(self.rows()), 5)

    def test_the_same_state_sent_twice_counts_once(self):
        g = held_game()
        g.out += g.out[-1:]
        self.assertIn("you dealt 2 in combat", self.played(g))

    def test_best_of_three_reviews_the_lost_game(self):
        self.played(held_game(), Play(2), held_game_as(3), results=[
            log.result(ME, scope="Game"), log.result(THEM, scope="Game"), log.result(THEM, scope="Game")])
        self.assertIn("game 3", self.coach("review", "1"))
        self.assertIn("game 2", self.coach("review", "2"))
        self.assertIn("Only 2 lost games saved", self.coach("review", "3"))

    def test_a_game_that_cannot_be_read_still_counts(self):
        g = held_game()
        g.out[4]["gameStateMessage"]["zones"] = [{"zoneId": 1}]
        self.played(g)
        self.assertIn("0-1 over 1 match", self.coach("results"))

    def test_a_result_without_its_turns(self):
        self.assertIn("Only the result of this game was captured", self.played())

    def test_wins_are_not_reviewed(self):
        self.assertIn("No lost game saved yet", self.played(held_game(), won=True))

    def test_the_saved_game_is_small_and_nameless(self):
        self.played(held_game())
        path = next(self.drafts.glob("DFT_*/games/m1-1.json"))
        self.assertLess(path.stat().st_size, 2000)
        self.assertNotIn("Secret", path.read_text())


def held_game_as(number):
    g = held_game()
    g.out[0]["gameStateMessage"]["gameInfo"]["gameNumber"] = number
    return g


if __name__ == "__main__":
    unittest.main()
