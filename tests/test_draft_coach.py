"""The draft coach against short recorded Player.log excerpts (tests/draft_logs/).

quick.txt      Quick Draft: first three picks and the last three, so it ends on a one-card pack, the
               way a finished Quick Draft stays in the log.
premier.txt    Premier Draft: the join line and the first four packs and picks.
pick_two.txt   Pick-Two Draft: real packs. Its two-card pick lines are written by hand, on the
               one-card shape: no recording kept one.

Ids that identify an account's drafts are replaced; card ids are public card numbers. Every test runs
in its own temp folder with the network replaced by a function that fails the test.
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from mtgdraft import analysis, capture, cli, config, etl, logread, render, scale, sources   # noqa: E402

LOGS = Path(__file__).resolve().parent / "draft_logs"
QUICK, PREMIER, PICK_TWO = ((LOGS / f"{n}.txt").read_text() for n in ("quick", "premier", "pick_two"))
LAST_PREMIER_PACK = ["106306", "106411", "106285", "106394", "106298", "106332", "106247", "106260",
                     "106455", "106460", "106531"]


def ids_in(log):
    """Every card id in a log excerpt (packs and picks)."""
    return sorted(set(re.findall(r"(?<!\d)(?:94|95|106)\d{3,4}(?!\d)", log)))


class CoachTest(unittest.TestCase):
    """A temp copy of every file the coach reads or writes, and no network."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cache, self.drafts = self.tmp / "cache", self.tmp / "drafts"
        self.cache.mkdir(); self.drafts.mkdir()
        self.log, self.stream = self.tmp / "Player.log", self.tmp / "stream.log"
        self.net = []                                   # every url asked for
        self.swap(sources, CACHE=str(self.cache), SCRY_CACHE=str(self.cache / "scryfall_arena.json"),
                  _get=self.fake_get)
        self.swap(sources.time, sleep=lambda s: None)
        self.swap(logread, STREAM=str(self.stream))
        self.swap(etl, STREAM=str(self.stream), DRAFTS=str(self.drafts),
                  _make_replay=lambda draft_json, out_md: Path(out_md).write_text("replay"))
        self.swap(render, DRAFTS=str(self.drafts))
        self.swap(capture, SCRY_CACHE=str(self.cache / "scryfall_arena.json"), LOGDIR=str(self.tmp),
                  DBGLOG=str(self.tmp / "debug.log"), STREAM=str(self.stream))
        self.swap(cli, ensure_capture=lambda cfg: False)
        env = {k: v for k, v in os.environ.items() if not k.startswith("MTG_")}
        env["MTG_REPLAY_AI"] = "0"
        p = mock.patch.dict(os.environ, env, clear=True); p.start(); self.addCleanup(p.stop)
        for fmt, days in (("PremierDraft", 120), ("PremierDraft", 1200), ("QuickDraft", 120), ("TradDraft", 120)):
            self.know("DFT", QUICK, fmt, days); self.know("FRA", PREMIER + PICK_TWO, fmt, days)

    def swap(self, module, **names):
        for name, value in names.items():
            p = mock.patch.object(module, name, value); p.start(); self.addCleanup(p.stop)

    def fake_get(self, url, *a, **k):
        self.net.append(url)
        raise AssertionError(f"network call: {url}")

    def forget(self, code):
        for f in self.cache.glob(f"17lands_{code}_*"):
            f.unlink()

    # -- saved data ---------------------------------------------------------------------------
    def know(self, code, log, fmt="PremierDraft", days=120, rate=lambda i: 0.50 + i % 10 / 100, **card):
        """Save a 17Lands list and Scryfall entries for every card in `log`."""
        ids = ids_in(log)
        rows = [{"mtga_id": int(c), "name": f"Card {c}", "color": "WUBRG"[int(c) % 5], "rarity": "common",
                 "types": ["Creature"], "ever_drawn_win_rate": rate(int(c)), "ever_drawn_game_count": 900,
                 "avg_seen": 4.0, "drawn_improvement_win_rate": 0.01, **card} for c in ids]
        (self.cache / f"17lands_{code}_{fmt}_{days}d.json").write_text(json.dumps(rows))
        path = self.cache / "scryfall_arena.json"
        scry = json.loads(path.read_text()) if path.exists() else {}
        scry.update({c: {"_v": sources.SCRYFALL_SCHEMA, "name": f"Card {c}", "cmc": 2, "pt": "2/2",
                         "mana": "{1}{%s}" % "WUBRG"[int(c) % 5], "color": "WUBRG"[int(c) % 5],
                         "rarity": "C", "type": "Creature", "text": "Flying"} for c in ids})
        path.write_text(json.dumps(scry))
        return rows

    def cfg(self, **over):
        return {**config.DEFAULTS, "set": "FIN", "fmt": "PremierDraft", "colors": "", "ssh": "",
                "log": str(self.log), "refresh": False, "brief": True, "force_local": True, "poll": 0,
                "set_explicit": False, "fmt_explicit": False, "colors_explicit": False, **over}

    def coach(self, *args):
        """What `mtg-draft.py <args>` prints, reading self.log."""
        out = io.StringIO()
        with mock.patch.object(cli, "DEFAULTS", {**config.DEFAULTS, "set": "FIN", "ssh": "", "colors": "",
                                                 "log": str(self.log)}), \
                mock.patch.object(sys, "argv", ["mtg-draft.py", *args]), contextlib.redirect_stdout(out):
            cli.main()
        return out.getvalue()

    def refresh(self, stream, **over):
        """The capture service's own step: rebuild the saved drafts from the stream."""
        self.stream.write_text(stream)
        return etl.refresh_current(self.cfg(**over))

    def folders(self):
        return sorted(p.name for p in self.drafts.iterdir() if p.is_dir())


class RightSet(CoachTest):
    """Finding 1: human drafts were saved as Final Fantasy (the default set) with no win rates."""

    def rated(self, state):
        return [c for p in state["picks"] for c in p["offered"] if c["gih"]]

    def test_the_event_joined_before_the_first_pack_names_the_set(self):
        state, _n, _path = self.refresh(PREMIER)
        self.assertEqual((state["set"], state["fmt"], state["event"]),
                         ("FRA", "PremierDraft", "PremierDraft_FRA_20260929"))
        self.assertEqual(len(self.rated(state)), sum(len(p["offered"]) for p in state["picks"]))

    def test_without_any_event_the_cards_name_the_set(self):
        state, _n, _path = self.refresh(PREMIER.split("\n", 1)[1])
        self.assertEqual((state["set"], state["event"]), ("FRA", ""))
        self.assertTrue(self.rated(state))

    def test_an_event_from_another_draft_is_not_borrowed(self):
        other = PREMIER.split("\n", 1)[0].replace("PremierDraft_FRA", "TradDraft_HOB")
        state, _n, _path = self.refresh(other + "\n" + PREMIER.split("\n", 1)[1])
        self.assertEqual((state["set"], state["event"]), ("FRA", ""))

    def test_a_list_of_every_open_event_is_not_read_as_the_joined_one(self):
        busy = ('{"Courses":[{"CourseId":"cccccccc-0000-4000-8000-000000000001","InternalEventName":'
                '"PremierDraft_HOB_20260811"},{"CourseId":"cccccccc-0000-4000-8000-000000000002",'
                '"InternalEventName":"TradDraft_FRA_20260929"}]}\n')
        join, rest = PREMIER.split("\n", 1)
        state, _n, _path = self.refresh(join + "\n" + busy + rest)
        self.assertEqual(state["event"], "PremierDraft_FRA_20260929")

    def test_a_line_with_the_drafts_own_id_wins(self):
        course = ('{"Course":{"CourseId":"cccccccc-0000-4000-8000-000000000001","InternalEventName":'
                  '"TradDraft_FRA_20260929","DraftId":"aaaaaaaa-0000-4000-8000-000000000002"}}\n')
        state, _n, _path = self.refresh(PREMIER + course)
        self.assertEqual((state["fmt"], state["event"]), ("TradDraft", "TradDraft_FRA_20260929"))

    def test_unknown_cards_are_never_filed_under_the_default_set(self):
        self.forget("FRA")
        state, _n, _path = self.refresh(PREMIER.split("\n", 1)[1])
        self.assertEqual(state["set"], "UNKNOWN")
        self.assertEqual(self.net, [])                   # nothing to ask 17Lands for

    def test_pull_says_so_when_it_cannot_tell(self):
        self.forget("FRA")
        self.log.write_text(PREMIER.split("\n", 1)[1])
        self.assertIn("Couldn't tell which set this is", self.coach("pull", "--brief"))

    def test_words_in_an_event_name_are_not_the_set(self):
        for event, code in (("QuickDraft_Emblem_Omniscience_FRA_20261030", "FRA"),
                            ("QuickDraft_MKM_20260608", "MKM"), ("MWM_SOS_Sealed_20260601", "SOS"),
                            ("PremierDraft_Y25FRA_20261001", "Y25FRA"), ("PremierDraft_MH3_20260101", "MH3"),
                            ("CubeDraft_Arena_20260101", "Arena"), ("QuickDraft_20260101", ""), ("", "")):
            self.assertEqual(logread.event_set(event), code, event)

    def test_a_damaged_card_list_is_skipped(self):
        (self.cache / "17lands_BAD_PremierDraft_120d.json").write_text("[{" + " " * 90000)
        self.assertEqual(sources.set_of_cards(LAST_PREMIER_PACK), "FRA")

    def test_a_draft_saved_under_the_wrong_set_is_moved_not_copied(self):
        fp = etl._draft_fingerprint(etl.reconstruct_drafts(PREMIER)[0])
        old = self.drafts / f"FIN_2026-09-29_1351_{fp}"
        old.mkdir()
        (old / "draft.json").write_text(json.dumps({"set": "FIN", "n_picks": 4, "pool": [1, 2, 3, 4]}))
        (old / "replay.md").write_text("FIN replay")
        self.refresh(PREMIER + QUICK)                    # the Quick Draft is the latest one
        self.assertIn(f"FRA_2026-09-29_1351_{fp}", self.folders())
        self.assertEqual(len(self.folders()), 2)
        new = self.drafts / f"FRA_2026-09-29_1351_{fp}"
        self.assertEqual(json.loads((new / "draft.json").read_text())["set"], "FRA")
        self.assertEqual((new / "replay.md").read_text(), "replay")

    def test_a_known_label_is_not_lost_when_the_set_cannot_be_told(self):
        self.refresh(PREMIER)
        before = self.folders()
        self.swap(logread, set_of_cards=lambda ids: "")
        state, _n, _path = self.refresh(PREMIER.split("\n", 1)[1])     # the join line has scrolled away
        self.assertEqual((state["set"], self.folders()), ("FRA", before))

    def test_set_flag_only_relabels_the_draft_on_screen(self):
        self.refresh(PREMIER + QUICK, set="DFT", set_explicit=True)
        self.assertEqual([f.split("_")[0] for f in self.folders()], ["DFT", "FRA"])


class CurrentDraft(CoachTest):
    """Finding 2: a finished Quick Draft stayed "the current pack" for the next Premier draft."""

    def test_each_kind_on_its_own(self):
        self.log.write_text(QUICK)
        ids, pack, pick, picked, event = logread.pull_pack(self.cfg())
        self.assertEqual((ids, pack, pick, len(picked), event),
                         (["95048"], 2, 13, 41, "QuickDraft_DFT_20261019"))
        self.log.write_text(PREMIER)
        ids, pack, pick, picked, event = logread.pull_pack(self.cfg())
        self.assertEqual((ids, pack, pick), (LAST_PREMIER_PACK, 0, 3))
        self.assertEqual(picked, ["106348", "106351", "106510", "106247"])
        self.assertEqual(event, "PremierDraft_FRA_20260929")

    def test_premier_after_quick_shows_the_premier_pack(self):
        self.log.write_text(QUICK + PREMIER)
        out = self.coach("pull", "--brief")
        self.assertIn("Pack 1 Pick 4", out)
        self.assertIn("FRA PremierDraft  (11 cards", out)
        self.assertEqual(logread.pull_picked(self.cfg()),
                         (["106348", "106351", "106510", "106247"], "PremierDraft_FRA_20260929"))

    def test_quick_after_premier_shows_the_quick_pack(self):
        self.log.write_text(PREMIER + QUICK)
        self.assertEqual(logread.pull_pack(self.cfg())[0], ["95048"])
        self.assertEqual(len(logread.pull_picked(self.cfg())[0]), 41)

    def test_the_same_over_ssh(self):
        """Over SSH the newest line comes from the laptop, the picks from the local copy."""
        asked = []

        def ssh(cmd, **kw):
            asked.append(cmd[-1])
            rx = re.search(r'grep -E "([^"]+)"', cmd[-1]).group(1)
            hits = [ln for ln in (QUICK + PREMIER).splitlines() if re.search(rx, ln)]
            return hits[-1] + "\n"
        self.swap(logread.subprocess, check_output=ssh)
        self.stream.write_text(QUICK + PREMIER)
        os.utime(self.stream, (1, 1))                    # copy not fresh: ask the laptop
        cfg = self.cfg(ssh="me@laptop", ssh_key="key", force_local=False)
        ids, _pack, pick, picked, event = logread.pull_pack(cfg)
        self.assertEqual((ids, pick, len(picked), event),
                         (LAST_PREMIER_PACK, 3, 4, "PremierDraft_FRA_20260929"))
        self.assertEqual(len(asked), 1)
        os.utime(self.stream)                            # copy just written: no round-trip
        self.assertEqual(logread.pull_pack(cfg)[0], LAST_PREMIER_PACK)
        self.assertEqual(len(asked), 1)

    def test_an_empty_quick_pack_means_the_draft_is_over(self):
        done = re.sub(r'DraftPack\\":\[[^\]]*\]', r'DraftPack\\":[]', QUICK.splitlines()[-1])
        self.log.write_text(PREMIER + QUICK + done + "\n")
        with self.assertRaisesRegex(SystemExit, "finished"):
            logread.pull_pack(self.cfg())

    def test_no_draft_at_all(self):
        self.log.write_text("Arena started\n")
        with self.assertRaisesRegex(SystemExit, "Is a draft open"):
            logread.pull_pack(self.cfg())
        with self.assertRaisesRegex(SystemExit, "Has the draft started"):
            logread.pull_picked(self.cfg())


class PickTwo(CoachTest):
    """Finding 3: a Pick-Two pick logs two cards, and neither was kept."""
    TAKEN = ["106394", "106330", "106289", "106354"]

    def test_pull_knows_both_cards_of_every_pick(self):
        self.log.write_text(PICK_TWO)
        ids, pack, pick, picked, event = logread.pull_pack(self.cfg())
        self.assertEqual((len(ids), pack, pick, picked, event),
                         (10, 0, 2, self.TAKEN, "PickTwoDraft_FRA_20260929"))
        self.assertIn("(4 cards already taken", self.coach("pull", "--brief"))

    def test_both_cards_reach_the_saved_draft(self):
        state, _n, _path = self.refresh(PICK_TWO)
        self.assertEqual([c["id"] for c in state["pool"]], self.TAKEN)
        self.assertEqual(state["analysis"]["counts"]["total"], 4)
        first = state["picks"][0]
        self.assertEqual({c["id"] for c in first["offered"] if c["taken"]}, {"106394", "106330"})
        self.assertEqual([first["taken"]["id"]] + [c["id"] for c in first["also_taken"]],
                         ["106394", "106330"])           # 54% leads 50%
        self.assertEqual(first["running"]["n"], 2)
        self.assertNotIn("also_taken", state["picks"][2])

    def test_one_card_drafts_are_unchanged(self):
        state, _n, _path = self.refresh(PREMIER)
        self.assertEqual([p["taken"]["id"] for p in state["picks"]], ["106348", "106351", "106510", "106247"])
        self.assertFalse([p for p in state["picks"] if "also_taken" in p])

    def test_the_replay_names_both_cards(self):
        state, _n, path = self.refresh(PICK_TWO)
        out = self.tmp / "replay.md"
        (self.tmp / "data" / "cache").mkdir(parents=True)
        # replay.py is a script that works from its own repo folder: run it from a copy
        import shutil, subprocess
        shutil.copytree(ROOT / "src", self.tmp / "src", ignore=shutil.ignore_patterns("mtgcommander", "ingest"))
        shutil.copy(self.cache / "scryfall_arena.json", self.tmp / "data" / "cache")
        r = subprocess.run([sys.executable, str(self.tmp / "src" / "replay.py"), path, str(out), "--no-ai"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = out.read_text()
        self.assertIn("### P1P1 — took Card 106394 + Card 106330", text)
        self.assertIn("Second card: **Card 106330**", text)
        self.assertEqual(text.count("| ✅ |"), 4)

    def test_the_summary_names_both_cards(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            render.print_draft_summary(*self.refresh(PICK_TWO))
        self.assertIn("P1P1  Card 106394 (G 54.0%) + Card 106330 (W 50.0%)", out.getvalue())


class HybridMana(CoachTest):
    """Finding 8: a hybrid card you can cast was marked off-color."""

    def setUp(self):
        super().setUp()
        path = self.cache / "scryfall_arena.json"
        scry = json.loads(path.read_text())
        for cid, mana in (("106306", "{1}{R/W}"), ("106411", "{2}{B/G}"), ("106285", "{R}{W}"), ("106394", "{2/B}")):
            scry[cid]["mana"] = mana
        path.write_text(json.dumps(scry))
        for f in self.cache.glob("17lands_FRA_*"):
            rows = json.loads(f.read_text())
            for c in rows:
                c["color"] = {106306: "WR", 106411: "BG", 106285: "WR", 106394: "B"}.get(c["mtga_id"], c["color"])
            f.write_text(json.dumps(rows))

    def test_the_table_marks_only_what_you_cannot_cast(self):
        out = self.coach("rank", "--set", "FRA", "--colors", "WG", "--brief", "106306", "106411", "106285", "106394")
        off = {ln.split()[1] for ln in out.splitlines() if "(off)" in ln}
        self.assertEqual(off, {"106285"}, out)           # only the card that needs red AND white

    def test_the_pool_does_not_call_it_uncastable(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            render.print_pool(["106306", "106411", "106285"], self.cfg(set="FRA", colors="WG"))
        castable, off = out.getvalue().split("Off-color / uncastable")
        self.assertIn("Card 106306", castable)
        self.assertIn("Card 106411", castable)
        self.assertIn("Card 106285", off)


class Grades(CoachTest):
    """Findings 4 and 5: tier words had fixed cut-offs, so nearly every best-of-three card was a
    "bomb"; and cards the format has no win rate for yet showed n/a although Premier data exists."""
    PACK = LAST_PREMIER_PACK[:5]

    def table(self, fmt, *ids):
        """{card id: (GIHWR, GRADE)} in printed order, and the whole output."""
        out = self.coach("rank", "--set", "FRA", "--fmt", fmt, "--brief", *(ids or self.PACK))
        rows = [ln.replace("(off)", "").split() for ln in out.splitlines() if re.match(r"  .Card \d", ln)]
        # Card <id> <clr> <r> <mv> <GIHWR> <IWD> <ALSA> <N> <reviewer grade> [GRADE]
        return {r[1]: (r[5], r[-1] if re.fullmatch(r"[A-F][\u2212+]?", r[-1]) else "") for r in rows}, out

    def test_a_grade_is_relative_to_the_set_and_format(self):
        premier, out = self.table("PremierDraft")
        self.assertIn("GRADE = GIHWR against the average FRA card here, 54.", out)
        for f in self.cache.glob("17lands_FRA_TradDraft_*"):       # best-of-three: everything 8 points up
            rows = [{**c, "ever_drawn_win_rate": c["ever_drawn_win_rate"] + 0.08} for c in json.loads(f.read_text())]
            f.write_text(json.dumps(rows))
        trad, _out = self.table("TradDraft")
        self.assertEqual({c: g for c, (_w, g) in premier.items()}, {c: g for c, (_w, g) in trad.items()})
        self.assertGreater(len({g[0] for _w, g in trad.values()}), 2)  # and they differ from each other

    def test_the_site_grades_with_the_same_rule(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_site", ROOT / "card-reference" / "build_site.py")
        site = importlib.util.module_from_spec(spec); spec.loader.exec_module(site)
        self.assertIs(site.grade_for, scale.grade_for)
        rates = [None, .48, .52, .55, .55, .56, .58, .64]
        by = scale.grade_scale(rates)
        for r in rates[1:]:
            self.assertEqual(scale.grade_for(r, by)[0], scale.grade_letter(scale.z_score(r, by)))
        self.assertIsNone(scale.grade_for(None, by))
        self.assertEqual(scale.grade_letter(None), "")

    def test_premium_means_well_above_this_lists_average(self):
        data, _fmt = sources.ratings("FRA", "PremierDraft", 120)
        share = sum(map(analysis.is_premium, data)) / len(data)
        self.assertTrue(0.15 < share < 0.45, share)
        self.assertFalse(analysis.is_premium({"gih": 0.70}))        # no grade: not counted

    def only_rated(self, *ids, rate=0.60):
        """Early in a Quick Draft window: just these cards have a win rate."""
        path = self.cache / "17lands_FRA_QuickDraft_120d.json"
        rows = json.loads(path.read_text())
        for i, c in enumerate(rows):
            if str(c["mtga_id"]) in ids:
                c["ever_drawn_win_rate"] = rate + ids.index(str(c["mtga_id"])) / 100
            else:
                c.update(ever_drawn_win_rate=None, ever_drawn_game_count=0, drawn_improvement_win_rate=None)
        path.write_text(json.dumps(rows))

    def test_unrated_cards_borrow_their_premier_win_rate(self):
        self.only_rated("106306", "106411", "106285")
        quick, out = self.table("QuickDraft")
        premier, _out = self.table("PremierDraft")
        self.assertEqual(quick["106306"], ("60.0%", quick["106306"][1]))
        self.assertEqual(quick["106298"], (premier["106298"][0] + "*", premier["106298"][1]))
        self.assertRegex(out, r"ratings: QuickDraft, \d+ of \d+ cards from PremierDraft")
        self.assertIn("too few QuickDraft games yet", out)
        # 106298 is one of the best cards in Premier, 106306 the worst of the three rated here
        self.assertLess(list(quick).index("106298"), list(quick).index("106306"), out)

    def test_borrowed_rates_reach_the_saved_draft(self):
        self.only_rated("106306", "106411", "106285")
        cards, label = etl.export_cards(self.cfg(set="FRA", fmt="QuickDraft"))
        by_id = {c["id"]: c for c in cards}
        self.assertEqual(by_id["106298"]["rated_in"], "PremierDraft")
        self.assertNotIn("rated_in", by_id["106306"])
        self.assertTrue(by_id["106298"]["vs_set"])
        self.assertIn("from PremierDraft", label)

    def test_a_format_with_no_rates_uses_premier_whole(self):
        self.only_rated()
        data, label = sources.ratings("FRA", "QuickDraft", 120)
        self.assertEqual(label, "PremierDraft (historical proxy)")
        self.assertFalse([c for c in data if c.get("rated_in")])

    def test_no_premier_data_leaves_the_cards_unrated(self):
        self.only_rated("106306", "106411", "106285")
        (self.cache / "17lands_FRA_PremierDraft_1200d.json").unlink()
        quick, _out = self.table("QuickDraft")
        self.assertEqual(quick["106298"], ("n/a", ""))
        self.assertEqual(set(list(quick)[-2:]), {"106298", "106394"})   # unrated cards go last

    def test_premier_never_asks_twice(self):
        sources.ratings("FRA", "PremierDraft", 120)
        self.assertEqual(self.net, [])


class QuickHistory(CoachTest):
    def test_a_quick_draft_is_rebuilt_with_its_picks(self):
        state, n, _path = self.refresh(QUICK)
        self.assertEqual((state["set"], state["fmt"], n), ("DFT", "QuickDraft", 1))
        self.assertEqual([p["taken"]["id"] for p in state["picks"]][:2], ["94979", "94867"])

    def test_the_last_pick_is_kept_when_the_next_draft_starts_in_the_same_moment(self):
        head = "\n".join(PREMIER.splitlines()[:-1]) + "\n"
        self.refresh(head)                               # last pack seen, its pick not yet logged
        self.refresh(PREMIER + QUICK)                    # pick and the next draft arrive together
        saved = json.loads(next(self.drafts.glob("FRA_*/draft.json")).read_text())
        self.assertEqual(len(saved["pool"]), 4)


if __name__ == "__main__":
    unittest.main()
