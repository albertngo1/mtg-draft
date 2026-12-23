"""Decks and match results saved beside each draft (results.py, matchlog.py)."""
import json
import threading
import unittest
from collections import Counter
from unittest import mock

from tests import arena_log as log
from tests import test_draft_coach as base
from mtgdraft import capture, etl, results      # test_draft_coach puts src/ on the path

EVENT, SEALED = "QuickDraft_DFT_20261019", "Sealed_TRK_20261110"
POOL = [str(i) for i in etl.reconstruct_drafts(base.QUICK)[0]["pool"]] + ["95048"]     # and the forced last card
BASICS = ["900001"] * 9 + ["900002"] * 8
MAIN, SIDE = POOL[:23] + BASICS, POOL[23:]
OTHER = [str(200000 + i) for i in range(84)]                # a Sealed pool


class ResultsTest(base.CoachTest):
    def save(self, *lines):
        self.stream.write_text("".join(lines))
        return results.scan()

    def saved(self, prefix="DFT"):
        found = [p for p in self.drafts.glob(f"{prefix}_*/results.json")]
        self.assertEqual(len(found), 1, found)
        return json.loads(found[0].read_text())

    def draft_then(self, *lines):
        """A captured draft, then the rest of the evening."""
        self.refresh(base.QUICK)
        return self.save(base.QUICK, "\n", *lines)


class Saving(ResultsTest):
    def test_a_match_is_filed_beside_the_draft_it_was_played_with(self):
        self.draft_then(log.course(EVENT, POOL, stage="DeckSelect"), log.submit(EVENT, MAIN, SIDE),
                        log.match("m1", EVENT, MAIN, SIDE, won=True),
                        log.match("m2", EVENT, MAIN, SIDE, won=False, reason="Concede"),
                        log.course(EVENT, POOL, MAIN, SIDE, wins=1, losses=1))
        self.assertEqual(len(self.folders()), 1)
        res = self.saved()
        self.assertEqual(results.record(res), (1, 1))
        self.assertEqual([(m["result"], m["how"]) for m in res["matches"].values()],
                         [("win", "played out"), ("loss", "concession")])
        self.assertEqual(sum(res["decks"][0]["main"].values()), 40)
        self.assertEqual(res["matches"]["m1"]["deck"], res["decks"][0]["id"])

    def test_nobodys_name_is_kept(self):
        self.draft_then(log.course(EVENT, POOL), log.match("m1", EVENT, MAIN, SIDE))
        self.assertNotIn("Secret", json.dumps(self.saved()))

    def test_every_deck_version_is_kept_once(self):
        swapped = POOL[1:24] + BASICS
        self.draft_then(log.course(EVENT, POOL), log.submit(EVENT, MAIN, SIDE),
                        log.submit(EVENT, MAIN, SIDE, when="2026-11-12T19:33:00-05:00"),
                        log.submit(EVENT, swapped, [POOL[0], *POOL[24:]], when="2026-11-12T20:10:00-05:00"),
                        log.course(EVENT, POOL, swapped, [POOL[0], *POOL[24:]]))
        self.assertEqual([d["id"] for d in self.saved()["decks"]],
                         [results.deck_id(dict(Counter(d))) for d in (MAIN, swapped)])

    def test_going_back_to_the_first_deck_makes_it_the_current_one(self):
        other = ([*POOL[1:24], *BASICS], [POOL[0], *POOL[24:]])
        lines = (log.course(EVENT, POOL), log.submit(EVENT, MAIN, SIDE),
                 log.submit(EVENT, *other, when="2026-11-12T20:10:00-05:00"),
                 log.submit(EVENT, MAIN, SIDE, when="2026-11-12T20:40:00-05:00"))
        self.draft_then(*lines)
        saved = self.saved()
        self.assertEqual([d["id"] for d in saved["decks"]],
                         [results.deck_id(dict(Counter(d))) for d in (other[0], MAIN)])
        self.assertLess(saved["decks"][1]["when"], saved["decks"][0]["when"])       # its first use is kept
        self.assertEqual((self.save(*lines)[0], self.saved()), (set(), saved))      # reading again changes nothing

    def test_rebuilding_the_draft_keeps_the_results(self):
        self.draft_then(log.course(EVENT, POOL), log.match("m1", EVENT, MAIN, SIDE))
        before = self.saved()
        for f in self.drafts.glob("DFT_*/draft.json"):
            f.unlink()
        self.refresh(base.QUICK)
        self.assertEqual(self.saved(), before)
        self.save("")                                       # the stream was trimmed away
        self.assertEqual(self.saved(), before)

    def test_reading_the_log_again_from_an_earlier_point_loses_nothing(self):
        lines = (log.course(EVENT, POOL), log.match("m1", EVENT, MAIN, SIDE),
                 log.match("m2", EVENT, MAIN, SIDE), log.course(EVENT, POOL, MAIN, SIDE, wins=2))
        self.draft_then(*lines)
        before = self.saved()
        changed, _loose, _bad = self.save(*lines[:2], log.course(EVENT, POOL, MAIN, SIDE, wins=1))
        self.assertEqual((changed, self.saved()), (set(), before))

    def test_two_drafts_of_the_same_event_are_told_apart(self):
        self.refresh(base.QUICK)
        second = [str(int(i) + 300000) for i in POOL]
        self.save(log.course(EVENT, POOL, cid="a"), log.match("m1", EVENT, MAIN, SIDE),
                  log.course(EVENT, second, cid="b"),
                  log.match("m2", EVENT, second[:23] + BASICS, second[23:], won=False))
        by_match = {m: p.parent for p in self.drafts.glob("*/results.json")
                    for m in json.loads(p.read_text())["matches"]}
        self.assertTrue((by_match["m1"] / "draft.json").exists())
        self.assertNotEqual(by_match["m1"], by_match["m2"])

    def test_an_event_without_a_draft_gets_its_own_folder(self):
        self.save(log.course(SEALED, OTHER), log.match("m1", SEALED, OTHER[:23] + BASICS, OTHER[23:]))
        self.assertEqual(results.record(self.saved("TRK")), (1, 0))

    def test_ladder_matches_are_left_out(self):
        self.save(log.course(EVENT, POOL), log.match("m1", "Ladder", MAIN, SIDE))
        self.assertEqual(self.folders(), [])

    def test_a_recording_that_starts_mid_match_still_counts_it(self):
        whole = log.match("m1", EVENT, MAIN, SIDE, won=False,
                          middle=log.gre({"type": "GREMessageType_ActionsAvailableReq", "systemSeatIds": [log.ME]}))
        self.draft_then(*whole.splitlines(True)[2:], log.course(EVENT, POOL, MAIN, SIDE, losses=1))
        self.assertEqual(self.saved()["matches"]["m1"]["result"], "loss")

    def test_a_result_for_an_unknown_seat_is_not_guessed(self):
        whole = log.match("m1", EVENT, MAIN, SIDE).splitlines(True)
        self.draft_then(whole[-1], log.course(EVENT, POOL, MAIN, SIDE))
        self.assertIsNone(self.saved()["matches"]["m1"]["result"])
        self.assertEqual(results.record(self.saved()), (0, 0))

    def test_damaged_lines_do_not_cost_the_rest(self):
        good = log.match("m1", EVENT, MAIN, SIDE)
        _c, _l, bad = self.draft_then('{"greToClientEvent": {broken\n', '{"Courses":[7]}\n',
                                      log.course(EVENT, POOL), good)
        self.assertEqual(len(bad), 2)
        self.assertEqual(results.record(self.saved()), (1, 0))

    def test_a_damaged_results_file_is_set_aside_not_overwritten(self):
        self.draft_then(log.course(EVENT, POOL), log.match("m1", EVENT, MAIN, SIDE))
        path = next(self.drafts.glob("DFT_*/results.json"))
        path.write_text('{"v": 1, "matches"')
        self.save(log.course(EVENT, POOL), log.match("m2", EVENT, MAIN, SIDE))
        self.assertEqual(list(self.saved()["matches"]), ["m2"])
        self.assertEqual(next(path.parent.glob("*.damaged-*")).read_text(), '{"v": 1, "matches"')

    def test_two_writers_at_once_both_land(self):
        folder = self.drafts / "DFT_x"
        def write(n):
            for i in range(10):
                results.save(str(folder), {"matches": {f"{n}-{i}": {"result": "win"}}})
        threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(len(results.load(str(folder))["matches"]), 40)


class LiveCapture(ResultsTest):
    def follow(self, *chunks, **cfg):
        (self.tmp / "cfg.json").write_text(json.dumps({"out": str(self.stream), "log": str(self.log), **cfg}))
        self.swap(capture, _follow_local=lambda c, on_data: [on_data(b) for b in chunks])
        capture.tail_follow(str(self.tmp / "cfg.json"))

    def test_results_are_saved_from_the_live_bytes_not_the_trimmed_copy(self):
        self.refresh(base.QUICK)
        self.stream.write_text("")                          # everything already trimmed away
        data = (log.course(EVENT, POOL) + log.match("m1", EVENT, MAIN, SIDE)).encode()
        self.follow(*(data[i:i + 700] for i in range(0, len(data), 700)))      # lines cut anywhere
        self.assertEqual(results.record(self.saved()), (1, 0))

    def test_a_failure_here_never_stops_the_capture(self):
        self.swap(capture, Recorder=mock.Mock(return_value=mock.Mock(
            feed=mock.Mock(side_effect=ValueError("odd")), errors=[])))
        self.follow(b"x\n", b"y\n")
        self.assertIn("results FAILED: ValueError: odd", (self.tmp / "debug.log").read_text())


class Reading(ResultsTest):
    def test_the_draft_output_shows_the_record_and_the_deck(self):
        self.draft_then(log.course(EVENT, POOL), log.match("m1", EVENT, MAIN, SIDE, won=False),
                        log.course(EVENT, POOL, MAIN, SIDE, losses=1))
        self.log.write_text(base.QUICK)
        out = self.coach("draft")
        self.assertIn("RECORD: 0-1", out)
        self.assertIn("SUBMITTED DECK, 40 cards:", out)

    def test_a_match_the_capture_missed_is_admitted(self):
        self.draft_then(log.course(EVENT, POOL), log.match("m1", EVENT, MAIN, SIDE),
                        log.course(EVENT, POOL, MAIN, SIDE, wins=2, losses=1))
        self.assertIn("2-1  (Arena's count; 1 of these 3 matches were captured)", self.coach("results"))

    def test_results_scan_backfills_and_reports(self):
        self.refresh(base.QUICK)
        self.stream.write_text(log.course(EVENT, POOL) + log.match("m1", EVENT, MAIN, SIDE))
        out = self.coach("results", "scan")
        self.assertIn("1 event with something new", out)
        self.assertIn("1-0 over 1 match, 1 event", out)
        self.assertIn("anywhere from 21% to 100%", out)

    def test_nothing_saved_yet(self):
        self.assertIn("No results saved yet", self.coach("results"))

    def test_small_groups_are_never_compared(self):
        self.assertIn("too few", results.compare((10, 0), (0, 10)))
        self.assertIn("too few", results.compare((60, 0), (0, 29)))

    def test_big_groups_are_only_called_different_beyond_luck(self):
        self.assertIn("luck couldn't explain", results.compare((22, 18), (18, 22)))
        self.assertIn("bigger gap", results.compare((32, 8), (12, 28)))
        self.assertAlmostEqual(results.chance((3, 1), (1, 3)), 34 / 70)     # Fisher's tea tasting


if __name__ == "__main__":
    unittest.main()
