"""Tests for card-reference/build_site.py: the GIH grade on each tile, and that the
set page carries the grade key and the search box the site's script drives.

    python3 -m unittest tests.test_build_site -v
"""
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("build_site", REPO / "card-reference" / "build_site.py")
build_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_site)


def tile(name, gih, rarity="Common", notes=("<b>LR:</b> B. **874:** fine.",)):
    g = "GIH <b>%s%%</b>" % gih if gih is not None else "GIH <b>—</b>"
    return ('<td width="33%%" valign="top"><img src="https://example.invalid/%s.jpg" width="240" alt="%s">'
            '<br><b>%s</b><br><sub>W · %s</sub><br><sub>%s · IWD +1.0 · ALSA 3.0 · DS 3.5</sub>'
            '<br><sub>OH 55.0%% · GD 56.0%% · Play 90.0%%</sub><br><br>%s</td>'
            % (name, name, name, rarity, g, "<br>".join("<sub>%s</sub>" % n for n in notes)))


SET_MD = """# TST — Full Card Reference (Visual Grid)

*Every draftable TST card (5 total) as a tile: image, 17Lands ratings, Draftsim grade /5, expert-guide notes, and an AI take.*

## Contents

- [White](#white) (5)

## White

<table>
<tr>
%s
</tr>
</table>
""" % "\n".join([tile("Big Bomb", 64.0, "Mythic"), tile("Solid Two", 57.0), tile("Filler", 55.0),
                 tile("Chaff", 48.0), tile("Unrated", None, "Rare")])


class GradeTests(unittest.TestCase):
    def test_scale_is_mean_and_population_sd_of_rated_cards(self):
        mean, sd, n = build_site.grade_scale([50, 52, 54, None])
        self.assertEqual((mean, n), (52, 3))
        self.assertAlmostEqual(sd, (8 / 3) ** 0.5)
        self.assertIsNone(build_site.grade_scale([55]))
        self.assertIsNone(build_site.grade_scale([55, 55]))

    def test_bands_and_thirds_match_the_live_sites_rule(self):
        scale = (50.0, 2.0, 10)
        cases = [(56, "A+"), (54.4, "A+"), (53.8, "A"), (53, "A−"), (52.9, "B+"), (52, "B"),
                 (51, "B−"), (50.9, "C+"), (50, "C"), (49.2, "C−"), (49, "D+"), (48, "D"),
                 (47.2, "D−"), (47, "F"), (40, "F")]
        for gih, letter in cases:
            self.assertEqual(build_site.grade_for(gih, scale)[0], letter, "GIH %s" % gih)
        self.assertIsNone(build_site.grade_for(None, scale))
        self.assertIsNone(build_site.grade_for(55, None))


class SetPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = pathlib.Path(self.tmp.name) / "TST-card-reference.md"
        path.write_text(SET_MD, encoding="utf-8")
        self.parsed = build_site.parse_set(path)
        self.page = build_site.render_set(self.parsed, [])

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_tile_carries_a_badge_and_the_unrated_one_says_so(self):
        self.assertEqual(self.page.count('class="tile"'), 5)
        self.assertEqual(self.page.count('<span class="grade t-'), 5 + 5)   # 5 tiles + the 5 in the key
        # rated 64 / 57 / 55 / 48: mean 56, sd 5.7, so 64 is +1.4 sigma and 48 is -1.4
        self.assertIn('<b>B+</b><span>64.0%</span>', self.page)
        self.assertIn('<b>D\u2212</b><span>48.0%</span>', self.page)
        self.assertIn('class="grade t-none"', self.page)

    def test_gih_moves_to_the_badge_and_every_other_stat_and_note_stays(self):
        for text in ("IWD", "+1.0", "ALSA", "DS", "3.5", "OH", "55.0%", "GD", "Play", "90.0%"):
            self.assertIn(text, self.page)
        self.assertNotIn('<span class="k">GIH</span>', self.page)
        self.assertIn("<strong>874:</strong>", self.page)     # note emphasis renders, no literal **
        self.assertNotIn("**874", self.page)

    def test_a_card_says_its_rarity_and_colors_and_uses_the_smaller_picture(self):
        self.assertIn('<p class="meta">Mythic, W</p>', self.page)
        self.assertIn('data-gih="64.0"', self.page)
        self.assertIn('data-gih=""', self.page)
        cell = tile("Big", 60).replace("https://example.invalid/Big.jpg", "https://cards.scryfall.io/large/front/a/b/x.jpg")
        got = build_site.render_tile(cell[cell.index(">") + 1:-len("</td>")])
        self.assertIn('href="https://cards.scryfall.io/large/front/a/b/x.jpg"', got)
        self.assertIn('src="https://cards.scryfall.io/normal/front/a/b/x.jpg"', got)

    def test_a_tile_of_an_unknown_shape_loses_nothing(self):
        self.assertIn("odd <i>one</i>", build_site.render_tile("odd <i>one</i>"))

    def test_the_cards_come_before_the_guide_and_both_are_there_without_the_script(self):
        self.assertLess(self.page.index('id="cards"'), self.page.index('id="guide"'))
        self.assertNotIn('id="guide" hidden', self.page)
        for view in ("cards", "list", "tiers"):
            self.assertIn('data-view="%s"' % view, self.page)

    def test_color_pairs_come_from_the_archetype_table(self):
        md = ("text\n| WR | Share | Pair | Plan |\n|---|---|---|---|\n| **55.9%** | 9% | **B/R** | Lizards \u2014 burn <b>& more</b> |\n"
              "| \u2014 | 1% | WU | Birds |\n| 51% | 2% | UR |\n\n| WR | Pair |\n|---|---|\n| 1% | XX |\n")
        self.assertEqual(build_site.color_pairs(md), [
            {"pair": "BR", "wr": "55.9%", "name": "Lizards", "about": "Share: 9%\nPlan: Lizards \u2014 burn & more"},
            {"pair": "UR", "wr": "51%", "name": "", "about": "Share: 2%"}])
        self.assertEqual(build_site.color_pairs(SET_MD), [])
        self.assertNotIn('class="pairs"', self.page)

    def test_every_set_on_disk_keeps_every_card_and_gets_its_pairs(self):
        for path in sorted((REPO / "card-reference").glob("*-card-reference.md")):
            with self.subTest(path.name):
                parsed = build_site.parse_set(path)
                page = build_site.render_set(parsed, [])
                self.assertEqual(page.count('<article class="tile"'), path.read_text(encoding="utf-8").count("<td"))
                self.assertGreaterEqual(len(parsed["pairs"]), 1)

    def test_grade_key_and_pack_search_box(self):
        self.assertIn('class="gradekey"', self.page)
        self.assertIn("TST's 4 rated cards", self.page)
        self.assertIn('id="q"', self.page)
        self.assertIn("commas", self.page)


class SiteScriptTests(unittest.TestCase):
    def test_script_has_pack_search_and_steps_the_header_aside(self):
        js = (REPO / "card-reference" / "site" / "site.js").read_text(encoding="utf-8")
        self.assertIn("split(',')", js)
        self.assertIn("'filtering'", js)
        css = (REPO / "card-reference" / "site" / "site.css").read_text(encoding="utf-8")
        self.assertIn("body.filtering .pairs { display: none; }", css)


class ReviewCreditTests(unittest.TestCase):
    """The written reviews are quoted word for word, so whoever wrote them is named and linked."""

    def test_every_set_page_that_quotes_a_review_credits_and_links_it(self):
        quoting = 0
        for path in sorted((REPO / "card-reference").glob("*-card-reference.md")):
            raw = path.read_text(encoding="utf-8")
            page = build_site.render_set(build_site.parse_set(path), [])
            for tag, folder, site in build_site.REVIEW_SITES:
                shown = "<b>%s:</b>" % tag in raw
                quoting += shown
                self.assertEqual("%s notes are by " % tag in page, shown, (path.name, site))
                if shown:
                    self.assertRegex(page, r'<a href="https://[^"]*%s\.com/[^"]+"[^>]*>%s</a>' % (folder, site))
        self.assertGreaterEqual(quoting, 1)

    def test_a_set_without_quoted_reviews_says_nothing(self):
        self.assertEqual(build_site.review_credit("TST", "<b>LR:</b> B."), "")

    def test_the_readme_names_every_quoted_site(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for _tag, _folder, site in build_site.REVIEW_SITES:
            self.assertIn("[%s](" % site, readme)


class SectionLinkTests(unittest.TestCase):
    def test_the_section_links_sit_under_the_whole_top_bar(self):
        # A fixed offset hid them behind the bar wherever it wraps.
        css = (REPO / "card-reference" / "site" / "site.css").read_text(encoding="utf-8")
        js = (REPO / "card-reference" / "site" / "site.js").read_text(encoding="utf-8")
        self.assertIn("scroll-padding-top: calc(var(--bar)", css)
        self.assertIn("setProperty('--bar', bar.offsetHeight + 'px')", js)

    def test_a_section_link_holds_its_target(self):
        # Tiles get their real height only near the screen, so a plain link to "Black" stopped
        # 10,000px short. Checked in a browser; this only guards the handler that fixes it.
        js = (REPO / "card-reference" / "site" / "site.js").read_text(encoding="utf-8")
        self.assertRegex(js, r"querySelectorAll\('\.jump a'\)")
        self.assertIn("scrollIntoView({ behavior: 'instant' })", js)


class DeployTests(unittest.TestCase):
    def test_a_change_to_a_page_the_site_builds_redeploys_it(self):
        # A guide edited without a trigger here stays live in its old version.
        workflow = (REPO / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        triggers = workflow.split("workflow_dispatch")[0]
        for source in ("card-reference/*-card-reference.md", "card-reference/site/**",
                       "card-reference/build_site.py", "draft-guides/prerelease/**",
                       "src/mtgdraft/scale.py"):
            self.assertIn("- '%s'" % source, triggers)

    def test_the_prerelease_manifest_matches_its_files(self):
        folder = REPO / "draft-guides" / "prerelease"
        for code, entry in json.loads((folder / "manifest.json").read_text())["sets"].items():
            for name, meta in [(entry["file"], entry), *entry["companions"].items()]:
                self.assertEqual(hashlib.sha1((folder / name).read_bytes()).hexdigest(), meta["sha1"], name)


class OnePagerTests(unittest.TestCase):
    def test_one_pagers_declare_charset_and_viewport(self):
        # Without these, iPhone Safari lays the page out at 980px and a file:// open garbles every dash.
        for path in sorted((REPO / "draft-guides" / "prerelease").glob("*.html")):
            head = path.read_text(encoding="utf-8")[:400].lower()
            self.assertTrue(head.startswith("<!doctype html>"), path.name)
            self.assertIn('<meta charset="utf-8">', head, path.name)
            self.assertIn('name="viewport"', head, path.name)


if __name__ == "__main__":
    unittest.main()
