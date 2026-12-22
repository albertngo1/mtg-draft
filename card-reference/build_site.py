#!/usr/bin/env python3
"""Build the static GitHub Pages site from the card-reference Markdown files.

Reads every ``card-reference/<SET>-card-reference.md`` on disk at build time and
emits a browsable site into ``docs/`` (the GitHub Pages source):

    docs/index.html          landing page — one card per set
    docs/sets/<SET>.html     that set's full reference
    docs/prerelease/*.html   prerelease guides + player one-pagers (draft-guides/prerelease/)
    docs/assets/site.css     styles  (copied from card-reference/site/)
    docs/assets/site.js      search + filters (copied from card-reference/site/)

Nothing is transcribed into this script: the Markdown is the single source of
truth, so re-running the build picks up any edit to those files.

    python3 card-reference/build_site.py            # -> ./docs
    python3 card-reference/build_site.py --out /tmp/preview

Standard library only, matching the rest of the repo.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
from mtgdraft.scale import grade_for, grade_scale   # noqa: E402
REF_DIR = REPO / "card-reference"
GUIDE_DIR = REPO / "draft-guides" / "lords-of-limited"
PRERELEASE_DIR = REPO / "draft-guides" / "prerelease"
TEMPLATE_DIR = REF_DIR / "site"

SITE_TITLE = "MTG Card Reference"
SITE_TAGLINE = (
    "Every draftable card in a set as a tile — the card image, its 17Lands "
    "win-rate numbers, an expert letter grade, notes from podcasts, videos and "
    "written reviews, and an AI take."
)
REPO_URL = "https://github.com/albertngo1/mtg-draft"

# Colour section -> the class of its dot (site.css). Spelling varies between references.
SECTION_DOT = {
    "white": "w", "blue": "u", "black": "b", "red": "r", "green": "g",
    "multicolor": "m", "multicolour": "m", "colorless": "c", "colourless": "c", "lands": "l",
}


# --------------------------------------------------------------------------
# Markdown -> HTML.  A deliberately small renderer for the exact subset that
# build_card_reference.py emits: ATX headings, paragraphs, blockquotes, GFM
# pipe tables, bullet/ordered lists, and raw HTML blocks passed straight
# through (that is how the card tiles arrive).
# --------------------------------------------------------------------------

def slug(text: str) -> str:
    """GitHub-style heading slug, so the file's own '#white' anchors work."""
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "-", text.strip())


_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.S)
_EM_RE = re.compile(r"(?<![\*\w])\*([^*\n]+?)\*(?!\*)")


def _href(target: str) -> str:
    """Point relative Markdown links at the built page, not the source file.

    The prerelease guides cross-link each other as ``./FRA.md``; on the site
    those neighbours are ``FRA.html`` in the same folder. Absolute URLs and
    in-page anchors are left alone.
    """
    if target.startswith(("http://", "https://", "#", "mailto:")):
        return target
    base = target.split("#", 1)
    frag = "#" + base[1] if len(base) > 1 else ""
    path = base[0]
    if path.endswith(".md"):
        path = path[:-3] + ".html"
    if path.startswith("./"):
        path = path[2:]
    return path + frag


def inline(text: str) -> str:
    """Inline markdown. Raw HTML in the source is intentionally left alone."""
    stash: list[str] = []

    def keep(match: re.Match) -> str:
        stash.append("<code>%s</code>" % html.escape(match.group(1), quote=False))
        return "\x00%d\x00" % (len(stash) - 1)

    text = _CODE_RE.sub(keep, text)
    text = _LINK_RE.sub(
        lambda m: '<a href="%s">%s</a>' % (html.escape(_href(m.group(2)), quote=True), m.group(1)),
        text,
    )
    text = _BOLD_RE.sub(r"<strong>\1</strong>", text)
    text = _EM_RE.sub(r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], text)


_DELIM_RE = re.compile(r"^\|?[\s:|-]+\|[\s:|-]*$")
_ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|(\d+)\.)\s+(.*)$")


def _row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def render_markdown(md: str) -> str:
    lines = md.split("\n")
    out: list[str] = []
    i, n = 0, len(lines)

    while i < n:
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        # Thematic break. The prerelease guides use --- between sections; without
        # this it rendered as a literal "---" paragraph.
        if re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line):
            out.append("<hr>")
            i += 1
            continue

        # Raw HTML block: everything up to the next blank line, verbatim.
        if line.lstrip().startswith("<"):
            buf = []
            while i < n and lines[i].strip():
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            lvl, txt = len(m.group(1)), m.group(2).strip()
            out.append('<h%d id="%s">%s</h%d>' % (lvl, slug(txt), inline(txt), lvl))
            i += 1
            continue

        if line.lstrip().startswith(">"):
            buf = []
            while i < n and lines[i].lstrip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>%s</blockquote>" % render_markdown("\n".join(buf)))
            continue

        # GFM pipe table: header row followed by a |---|---| delimiter.
        if line.lstrip().startswith("|") and i + 1 < n and _DELIM_RE.match(lines[i + 1].strip()):
            header = _row(line)
            i += 2
            body = []
            while i < n and lines[i].lstrip().startswith("|"):
                body.append(_row(lines[i]))
                i += 1
            cells = "".join("<th>%s</th>" % inline(c) for c in header)
            rows = "".join(
                "<tr>%s</tr>" % "".join("<td>%s</td>" % inline(c) for c in r) for r in body
            )
            out.append(
                '<div class="tablescroll"><table><thead><tr>%s</tr></thead>'
                "<tbody>%s</tbody></table></div>" % (cells, rows)
            )
            continue

        # List: consecutive item lines plus their lazy continuation lines.
        m = _ITEM_RE.match(line)
        if m:
            ordered = m.group(2) is not None
            items: list[list[str]] = []
            while i < n and lines[i].strip():
                mm = _ITEM_RE.match(lines[i])
                if mm:
                    items.append([mm.group(3)])
                elif items:
                    items[-1].append(lines[i].strip())
                else:
                    break
                i += 1
            tag = "ol" if ordered else "ul"
            body = "".join("<li>%s</li>" % inline(" ".join(p)) for p in items)
            out.append("<%s>%s</%s>" % (tag, body, tag))
            continue

        # Paragraph.
        buf = []
        while i < n and lines[i].strip() and not lines[i].lstrip().startswith(("#", ">", "|", "<")):
            buf.append(lines[i].strip())
            i += 1
        if not buf:                       # defensive: never spin on one line
            buf.append(lines[i].strip())
            i += 1
        text = " ".join(buf)
        cls = ' class="lede"' if text.startswith("*") and text.endswith("*") else ""
        out.append("<p%s>%s</p>" % (cls, inline(text)))

    return "\n".join(out)


# --------------------------------------------------------------------------
# Card tiles.  The Markdown holds them as a raw 3-per-row <table> of <td>
# cells; we re-emit each cell as a real element in a responsive CSS grid so
# the page can filter, search and reflow it.
# --------------------------------------------------------------------------

TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TILE_RE = re.compile(
    r'^<img\s+src="([^"]+)"[^>]*alt="([^"]*)"[^>]*>(?:<br>)?'
    r"<b>(.*?)</b><br><sub>(.*?)</sub>(.*)$",
    re.S,
)
SUB_RE = re.compile(r"<sub>(.*?)</sub>", re.S)
STAT_KEYS = ("GIH", "OH", "IWD", "ALSA", "Play", "GD")


GIH_RE = re.compile(r"GIH\s*<b>([\d.]+)%</b>")


# --------------------------------------------------------------------------
# The grade on each tile: how far the card's GIH win rate sits from its own
# set's average, as a letter.  The rule is in src/mtgdraft/scale.py, which the
# draft tool uses too, so a card gets the same letter in both places.
# --------------------------------------------------------------------------

def tile_gih(cell: str) -> float | None:
    m = GIH_RE.search(cell)
    return float(m.group(1)) if m else None


def _grade_badge(gih: float | None, scale, code: str) -> str:
    g = grade_for(gih, scale)
    if g is None:
        return ('<span class="grade t-none" title="No GIH win rate: 17Lands hides cards under '
                '500 games drawn"><b>&mdash;</b><span>no data</span></span>')
    letter, tier, z = g
    title = "GIH %.1f%% \u2014 %s%.1f\u03c3 against %s's average rated card (%.1f%%)" % (
        gih, "+" if z >= 0 else "\u2212", abs(z), code, scale[0])
    return '<span class="grade t-%s" title="%s"><b>%s</b><span>%.1f%%</span></span>' % (
        tier, html.escape(title, quote=True), letter, gih)


def _stat_chips(rows: list[str]) -> str:
    chips = []
    for tok in "·".join(rows).split("·"):
        tok = re.sub(r"<[^>]+>", "", tok).strip()
        if not tok or tok in {"—", "-"}:
            continue
        key, _, val = tok.partition(" ")
        if not val:
            key, val = "", tok
        if key == "GIH":          # the grade badge carries it
            continue
        chips.append('<li class="s-%s"><span class="k">%s</span><span class="v">%s</span></li>'
                     % (html.escape(key.lower(), quote=True), html.escape(key), html.escape(val)))
    return '<ul class="stats">%s</ul>' % "".join(chips) if chips else ""


def render_tile(cell: str, scale=None, code: str = "") -> str:
    m = TILE_RE.match(cell.strip())
    if not m:                       # unknown shape: keep the content, lose nothing
        return '<article class="tile plain"><p class="ai">%s</p></article>' % cell

    img, alt, name, meta, rest = m.groups()

    parts = [p.strip() for p in meta.split("·")]
    colors = parts[0] if parts else ""
    rarity = parts[-1] if len(parts) > 1 else ""

    subs = list(SUB_RE.finditer(rest))
    stats, notes, ai_from = [], [], 0
    for idx, sub in enumerate(subs):
        text = sub.group(1)
        if not notes and text.split(" ")[0].strip("<b>") in STAT_KEYS:
            stats.append(text)
            ai_from = sub.end()
        else:
            notes.append(text)
    ai_to = subs[len(stats)].start() if len(subs) > len(stats) else len(rest)
    ai = rest[ai_from:ai_to].strip()
    ai = re.sub(r"^(?:<br>\s*)+", "", ai)
    ai = re.sub(r"(?:<br>\s*)+$", "", ai)

    gih = tile_gih(cell)
    src = html.escape(img, quote=True)
    # The small Scryfall picture is enough at this size; the link opens the full one.
    small = src.replace("/large/", "/normal/") if "scryfall.io/" in src else src
    bits = [
        '<article class="tile" data-rarity="%s" data-name="%s" data-gih="%s">'
        % (html.escape(rarity.lower(), quote=True), html.escape(html.unescape(name).lower(), quote=True),
           "" if gih is None else gih),
        '<a class="art" href="%s" target="_blank" rel="noopener"><img src="%s" alt="%s" width="488" height="680" '
        'loading="lazy" decoding="async"></a>' % (src, small, alt),
        '<div class="head"><h3 class="cname">%s</h3><p class="meta">%s</p>%s%s</div>'
        % (name, ", ".join(x for x in (html.escape(rarity), html.escape(colors)) if x),
           _grade_badge(gih, scale, code), _stat_chips(stats)),
    ]
    if ai:
        bits.append('<p class="ai">%s</p>' % ai)
    if notes:
        bits.append(
            '<section class="notes">%s</section>'
            # The distilled guides use markdown emphasis inside a note; run it through the
            # same inline renderer the prose uses, or the tile shows literal ** asterisks.
            % "".join('<p class="note">%s</p>' % inline(t) for t in notes)
        )
    bits.append("</article>")
    return "".join(bits)


def render_grid(block: str, scale=None, code: str = "") -> tuple[str, int]:
    cells = TD_RE.findall(block)
    tiles = "".join(render_tile(c, scale, code) for c in cells)
    return '<div class="grid">%s</div>' % tiles, len(cells)


# --------------------------------------------------------------------------
# Written set reviews.  Their notes are the reviewers' own words, cut to the
# first sentences, so a page that shows them says whose they are and links them.
# --------------------------------------------------------------------------

REVIEW_SITES = (("\U0001f4dd DS", "draftsim", "Draftsim"),
                ("\U0001f170 AZ", "mtgazone", "MTG Arena Zone"),
                ("\U0001f0cf TCG", "tcgplayer", "TCGplayer"))


def review_credit(code: str, raw: str, guides: Path = GUIDE_DIR.parent) -> str:
    """HTML crediting every written review whose notes appear in this set's reference, or ''."""
    said = []
    for tag, folder, site in REVIEW_SITES:
        if "<b>%s:</b>" % tag not in raw:
            continue
        entry = json.loads((guides / folder / "manifest.json").read_text(encoding="utf-8"))["sets"][code]
        who = re.sub(r"\s*\([^)]*\)", "", entry["reviewer"]).replace(", ", " and ")
        url = entry.get("source_url") or entry["source_urls"][0]
        said.append('%s notes are by %s, from <a href="%s" target="_blank" rel="noopener">%s</a>' % (
            tag, html.escape(who), html.escape(url, quote=True), site))
    if not said:
        return ""
    return ('<p class="gradekey">%s. They are the reviewers\' own words, shortened to the first '
            'sentences. Read the full reviews on their sites.</p>' % "; ".join(said))


# --------------------------------------------------------------------------
# Parsing one <SET>-card-reference.md into the pieces the page needs.
# --------------------------------------------------------------------------

def set_display_name(code: str) -> str:
    """Full set name, read out of the Lords of Limited draft guide if present."""
    guide = GUIDE_DIR / ("%s-draft-guide.md" % code)
    if not guide.exists():
        return ""
    first = guide.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ").strip()
    m = re.match(r"^(.+?)\s*\(%s\)" % re.escape(code), first)
    if m:
        return m.group(1).strip()
    m = re.match(r"^%s\s*[—:-]\s*(.+?)(?:\s*\(.*)?$" % re.escape(code), first)
    if m:
        return m.group(1).strip()
    return ""


def _cells(line: str) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>|\*\*|`", "", c)).strip() for c in line.strip().strip("|").split("|")]


def color_pairs(md: str) -> list[dict]:
    """The first table with a WR and a Pair column, as [{pair, wr, name, about}].

    Sets name the describing column differently (Plan, Theme, Name); a set without
    such a table has no strip."""
    lines = md.split("\n")
    at = next((i for i, l in enumerate(lines) if l.startswith("|") and {"WR", "Pair"} <= set(_cells(l))), None)
    if at is None:
        return []
    cols = _cells(lines[at])
    wr, pair = cols.index("WR"), cols.index("Pair")
    plan = next((cols.index(c) for c in ("Name", "Theme", "Plan") if c in cols), None)
    out = []
    for line in lines[at + 2:]:
        if not line.startswith("|"):
            break
        c = _cells(line) + [""] * len(cols)
        if not re.fullmatch(r"[\d.]+%", c[wr]):
            continue
        out.append({"pair": c[pair].replace("/", ""), "wr": c[wr],
                    "name": "" if plan is None else re.split(r" — |[.;:]", c[plan])[0].strip(),
                    "about": "\n".join("%s: %s" % (k, c[i]) for i, k in enumerate(cols) if i not in (wr, pair) and c[i])})
    return out


def parse_set(path: Path) -> dict:
    code = path.name.split("-")[0]
    raw = path.read_text(encoding="utf-8")
    lines = raw.split("\n")

    title = lines[0].lstrip("# ").strip() if lines else code

    # Split: front matter (up to '## Contents') / sections (after it).
    contents_at = next(
        (i for i, l in enumerate(lines) if l.strip().lower().startswith("## contents")),
        None,
    )
    if contents_at is None:
        contents_at = next((i for i, l in enumerate(lines) if re.match(r"^## \w", l)), len(lines))
    front = lines[1:contents_at]
    # Skip the Contents list itself; sections start at the next '## '.
    rest_start = next(
        (i for i in range(contents_at + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    body = lines[rest_start:]

    # Front matter splits again at its first sub-heading: everything before is
    # the page lede/caveat, everything after is the (collapsible) format brief.
    brief_at = next((i for i, l in enumerate(front) if re.match(r"^#{2,3} \w", l)), len(front))
    hero_md = "\n".join(front[:brief_at]).strip()
    brief_md = "\n".join(front[brief_at:]).strip()
    # Not every set has the long-form "## Format brief" essay; some only carry
    # the archetype table. Label the section for what is actually there.
    has_brief = any(l.lower().startswith("## format brief") for l in front)

    # Sections: '## Name' followed by the raw card-tile <table>. Collected first,
    # rendered second: the grade scale is the whole set's, not one colour's.
    chunks: list[tuple[str, str]] = []
    cur_name, cur_buf = None, []

    def flush():
        if cur_name is not None:
            chunks.append((cur_name, "\n".join(cur_buf)))

    for line in body:
        if line.startswith("## "):
            flush()
            cur_name, cur_buf = line[3:].strip(), []
        elif cur_name is not None:
            cur_buf.append(line)
    flush()

    scale = grade_scale([tile_gih(c) for _, chunk in chunks for c in TD_RE.findall(chunk)])
    sections = []
    for name, chunk in chunks:
        grid, count = render_grid(chunk, scale, code)
        sections.append({
            "name": name,
            "id": slug(name),
            "html": grid,
            "count": count,
            "dot": SECTION_DOT.get(name.lower(), "c"),
        })

    total = sum(s["count"] for s in sections)

    # Cheap facts for the landing page, all pulled out of the file itself.
    lede = next((l for l in front if l.strip().startswith("*") and "draftable" in l), "")
    grade_src = ""
    m = re.search(r"17Lands ratings,\s*(.+?),\s*expert-guide notes", lede)
    if m:
        grade_src = m.group(1).strip()
    legend = next((l for l in front if l.strip().startswith("**Legend**")), "")
    guides = re.findall(r"[·—]\s*(?:\S{1,2}\s+)?((?:[A-Z][\w.\-']*\s?)+)", legend.split(".")[-1])
    guides = [g.strip() for g in guides if g.strip() and g.strip() != "AI"]

    return {
        "code": code,
        "name": set_display_name(code),
        "title": title,
        "hero_html": render_markdown(hero_md),
        "brief_html": render_markdown(brief_md),
        "brief_words": len(brief_md.split()),
        "has_brief": has_brief,
        "sections": sections,
        "total": total,
        "grade_src": grade_src,
        "guides": guides,
        "scale": scale,
        "pairs": color_pairs(raw),
        "credit": review_credit(code, raw),
        "mtime": dt.datetime.fromtimestamp(path.stat().st_mtime),
        "bytes": path.stat().st_size,
    }


# --------------------------------------------------------------------------
# Page templates.
# --------------------------------------------------------------------------

def shell(title: str, head_extra: str, body: str, depth: int) -> str:
    up = "../" * depth
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(SITE_TAGLINE)}">
<meta name="color-scheme" content="dark">
<link rel="stylesheet" href="{up}assets/site.css">
<link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 16 16%22><rect width=%2216%22 height=%2216%22 rx=%223%22 fill=%22%231b1c1f%22/><rect x=%224%22 y=%223%22 width=%228%22 height=%2210%22 rx=%221.5%22 fill=%22%238fb3ff%22/></svg>">
{head_extra}</head>
<body>
{body}
<script src="{up}assets/site.js" defer></script>
</body>
</html>
"""


def masthead(title: str, sub: str, links: list[tuple[str, str]], depth: int, tabs: str = "") -> str:
    """The top of every page: name, one line about it, links out, and the page's tabs."""
    tools = "".join('<a class="btn" href="%s"%s>%s</a>'
                    % (html.escape(href, quote=True),
                       ' target="_blank" rel="noopener"' if href.startswith("http") else "", html.escape(label))
                    for label, href in links)
    home = '<a href="%sindex.html">All sets</a>' % ("../" * depth) if depth else ""
    return ('<header class="masthead"><div class="title"><h1>%s</h1><p>%s</p></div><div class="tools">%s</div></header>'
            '<nav class="tabs" aria-label="Pages">%s%s</nav>' % (title, html.escape(sub), tools, home, tabs))


def footer(depth: int) -> str:
    up = "../" * depth
    return f"""<footer class="foot">
<p>Generated from the Markdown in <a href="{REPO_URL}/tree/main/card-reference" target="_blank" rel="noopener"><code>card-reference/</code></a>
by <code>build_site.py</code> — rebuild with <code>python3 card-reference/build_site.py</code>.</p>
<p>Card images are hotlinked from <a href="https://scryfall.com/" target="_blank" rel="noopener">Scryfall</a> and TCGplayer; win-rate data from
<a href="https://www.17lands.com/" target="_blank" rel="noopener">17Lands</a>. Magic: The Gathering is &copy; Wizards of the Coast — an
unofficial fan project, not affiliated with or endorsed by Wizards.</p>
<p><a href="{up}index.html">All sets</a>, <a href="{REPO_URL}" target="_blank" rel="noopener">mtg-draft on GitHub</a></p>
</footer>"""


PRERELEASE_SKIP = {"README"}


def collect_prerelease(src: Path) -> list[dict]:
    """Every <SET>.md and <SET>-onepager.md in draft-guides/prerelease/.

    These are the event-day documents — the build reference the deckbuilders
    consult and the short primer handed to a player who isn't building. They
    live outside card-reference/ but belong on the same site, because the set
    page and the prerelease guide are read in the same sitting.
    """
    if not src.is_dir():
        return []
    out = []
    for path in sorted(src.glob("*.md")):
        stem = path.stem
        if stem in PRERELEASE_SKIP:
            continue
        code = stem.split("-")[0]
        onepager = stem.endswith("-onepager")
        md = path.read_text(encoding="utf-8")
        # Drop the H1 — the page template supplies its own title.
        body = re.sub(r"\A#\s+[^\n]*\n", "", md)
        words = len(md.split())
        standalone = path.with_suffix(".html")
        out.append({
            "stem": stem, "code": code, "onepager": onepager,
            "title": ("%s — player one-pager" % code) if onepager else ("%s — prerelease guide" % code),
            "kind": "Player one-pager" if onepager else "Build reference",
            "words": words,
            "html": render_markdown(body),
            "standalone": standalone if standalone.exists() else None,
        })
    return out


def render_prerelease(doc: dict) -> str:
    links = [("GitHub", REPO_URL)]
    if doc["standalone"]:
        links.insert(0, ("Printable version", "%s-standalone.html" % doc["stem"]))
    code = html.escape(doc["code"])
    tabs = '<a href="../sets/%s.html">%s cards</a><a aria-current="page">%s</a>' % (code, code, html.escape(doc["kind"]))
    body = f"""<main class="page">
{masthead("%s <span>%s</span>" % (html.escape(doc['kind']), code), "For the prerelease, %s words" % format(doc['words'], ','), links, 1, tabs)}
<div class="prose">{doc['html']}</div>
{footer(1)}
</main>"""
    return shell("%s — %s" % (doc["title"], SITE_TITLE), "", body, depth=1)


def render_index(sets: list[dict], pre: list[dict]) -> str:
    total_cards = sum(s["total"] for s in sets)
    cards = "".join(
        '<a href="sets/%s.html"><b>%s</b><span>%s</span><small>%d cards</small></a>'
        % (s["code"], s["code"], html.escape(s["name"] or "Draft set reference"), s["total"]) for s in sets)
    guides = "".join('<a href="prerelease/%s.html"><b>%s</b><span>%s</span></a>'
                     % (html.escape(d["stem"]), html.escape(d["code"]), html.escape(d["kind"]))
                     for d in sorted(pre, key=lambda x: (x["code"], x["onepager"])))
    pre_section = '<h2>Prerelease guides</h2><nav class="sets">%s</nav>' % guides if pre else ""

    body = f"""<main class="page">
{masthead(SITE_TITLE, "%d sets, %s cards, graded by 17Lands win rate" % (len(sets), format(total_cards, ',')), [("GitHub", REPO_URL)], 0)}
<h2>Sets</h2>
<nav class="sets">{cards}</nav>
{pre_section}
<h2>How to read a card</h2>
  <div class="prose">
    <p><strong>GIH</strong> — games-in-hand win rate, the primary signal.
       <strong>IWD</strong> — improvement when drawn, in percentage points.
       <strong>ALSA</strong> — average last seen at, so lower means the card is taken earlier.
       <strong>OH / GD</strong> — opening-hand and drawn win rates. <strong>Play</strong> — play rate.
       The letter grade beside them comes from a pre-data expert review, so where a grade and a win
       rate disagree, the win rate is the result and the grade was the prediction.</p>
    <p>A win rate is the win rate of <em>the decks that drafted the card</em>, not a context-free
       score — build-around payoffs post their deck's number. The AI take and the expert notes on
       each tile exist to say which deck a number belongs to.</p>
    <p>The big letter on each card stands for the GIH win rate measured against the rest of its set
       &mdash; A is 1.5 standard deviations above the set&rsquo;s average card or more, C is average, F is
       1.5 below &mdash; so a reader doesn&rsquo;t have to remember that 56% is average in one set and good in
       another.</p>
    <p>On a set page, type a card&rsquo;s name to find it, or several names separated by commas to read a
       whole pack side by side. A name that matches no card searches every note instead. Any letter key
       starts a search, <kbd>/</kbd> focuses the box and <kbd>Esc</kbd> clears it.</p>
  </div>
{footer(0)}
</main>"""
    return shell(SITE_TITLE, "", body, depth=0)


def render_set(s: dict, pre: list[dict] | None = None) -> str:
    jump = "".join('<a href="#%s"><i class="pip %s"></i>%s<b>%d</b></a>'
                   % (sec["id"], sec["dot"], html.escape(sec["name"]), sec["count"]) for sec in s["sections"])
    sections = "".join(
        f"""<section class="cardsection" id="{sec['id']}" data-total="{sec['count']}" data-dot="{sec['dot']}">
<h2><i class="pip {sec['dot']}"></i>{html.escape(sec['name'])}<span class="n">{sec['count']}</span></h2>
{sec['html']}
</section>"""
        for sec in s["sections"]
    )
    guide_name = "Format guide" if s["has_brief"] else "Archetypes"
    brief = ""
    if s["brief_html"]:
        brief = '<section id="brief"><div class="prose">%s</div></section>' % s["brief_html"]
    pairs = "".join('<a href="#brief" title="%s"><b>%s</b> %s<span>%s</span></a>'
                    % tuple(html.escape(p[k], quote=True) for k in ("about", "pair", "wr", "name")) for p in s.get("pairs", []))
    if pairs:
        pairs = '<nav class="pairs" aria-label="Color pairs by win rate">%s</nav>' % pairs

    def seg(kind: str, label: str, options) -> str:
        return '<div class="seg" role="group" aria-label="%s">%s</div>' % (label, "".join(
            '<button type="button" data-%s="%s" aria-pressed="%s">%s</button>' % (kind, v, "true" if i == 0 else "false", t)
            for i, (v, t) in enumerate(options)))
    views = seg("view", "Show as", [("cards", "Cards"), ("list", "List"), ("tiers", "Tiers")])
    rarities = seg("rarity", "Rarity", [("", "All")] + [(r.lower(), r) for r in ("Common", "Uncommon", "Rare", "Mythic")])

    pre_tabs = "".join('<a href="../prerelease/%s.html">%s</a>' % (html.escape(d["stem"]), html.escape(d["kind"]))
                       for d in sorted(pre or [], key=lambda x: x["onepager"]) if d["code"] == s["code"])
    name = s["name"] or ""
    gradekey = ""
    if s.get("scale"):
        mean, sd, n = s["scale"]
        gradekey = (
            '<p class="gradekey">The big letter on each card grades its GIH win rate against %s\'s %d rated '
            'cards (average %.1f%%, &sigma; %.1f points): <span class="grade t-a"><b>A</b></span> +1.5&sigma; '
            'and up, <span class="grade t-b"><b>B</b></span> +0.5&sigma;, <span class="grade t-c"><b>C</b></span> '
            'within &plusmn;0.5&sigma;, <span class="grade t-d"><b>D</b></span> &minus;0.5&sigma;, '
            '<span class="grade t-f"><b>F</b></span> &minus;1.5&sigma; and below; + and &minus; are the top and '
            'bottom third of a band. The letter grades inside the notes are the reviewers\' own. To read a pack, '
            'search several names separated by commas.</p>' % (html.escape(s["code"]), n, mean, sd))
    sub = "Graded by 17Lands win rate, set average %.1f%%" % s["scale"][0] if s.get("scale") else "No win rates yet"
    source = "%s/blob/main/card-reference/%s-card-reference.md" % (REPO_URL, s["code"])
    tabs = '<a href="#top" data-tab="cards" aria-current="page">%s cards</a><a href="#guide" data-tab="guide">%s</a>%s' % (
        s["code"], guide_name, pre_tabs)
    # The cards come first; the guide is the second tab (site.js), or simply follows them without JavaScript.
    body = f"""<main class="page" id="top">
{masthead("%s <span>%s</span>" % (html.escape(name or s['code']), s['code'] if name else ""), sub, [("Markdown", source), ("GitHub", REPO_URL)], 1, tabs)}
<div id="cards">
{pairs}
<div class="stick">
<div class="bar">
<input id="q" type="search" placeholder="Card name, or a whole pack with commas" aria-label="Find cards by name; separate several names with commas" autocomplete="off" spellcheck="false">
{views}{rarities}
<label>Order <select id="order"><option value="pick">Pick order</option><option value="wr">Win rate</option></select></label>
<button type="button" class="btn" id="notes" aria-pressed="false">Hide notes</button>
<span class="count" id="count" role="status">{s['total']} cards</span>
</div>
<nav class="jump" aria-label="Colors">{jump}</nav>
</div>
<div id="tiers" hidden></div>
<div id="sections">{sections}</div>
<p class="empty">No card matches. Try part of a name.</p>
</div>
<div id="guide">
<div class="prose">{s['hero_html']}</div>
{gradekey}
{s.get("credit", "")}
{brief}
</div>
{footer(1)}
</main>
<dialog id="card" aria-label="Card"><button type="button" class="btn">Close</button><div></div></dialog>"""
    title = "%s — %s" % (s["code"], SITE_TITLE)
    return shell(title, "", body, depth=1)


# --------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(REPO / "docs"), help="output directory (default ./docs)")
    ap.add_argument("--ref-dir", default=str(REF_DIR), help="folder holding *-card-reference.md")
    args = ap.parse_args()

    ref_dir = Path(args.ref_dir)
    out = Path(args.out)
    files = sorted(ref_dir.glob("*-card-reference.md"))
    if not files:
        raise SystemExit("no *-card-reference.md files in %s" % ref_dir)

    (out / "sets").mkdir(parents=True, exist_ok=True)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    for asset in ("site.css", "site.js"):
        shutil.copyfile(TEMPLATE_DIR / asset, out / "assets" / asset)
    # Serve the files as-is: no Jekyll pass, no underscore-folder surprises.
    (out / ".nojekyll").write_text("", encoding="utf-8")

    pre = collect_prerelease(PRERELEASE_DIR)
    if pre:
        (out / "prerelease").mkdir(parents=True, exist_ok=True)
        for d in pre:
            (out / "prerelease" / ("%s.html" % d["stem"])).write_text(render_prerelease(d), encoding="utf-8")
            if d["standalone"]:
                shutil.copyfile(d["standalone"],
                                out / "prerelease" / ("%s-standalone.html" % d["stem"]))
            print("  pre  %-22s %5d words -> prerelease/%s.html" % (d["stem"], d["words"], d["stem"]))

    sets = []
    for path in files:
        s = parse_set(path)
        (out / "sets" / ("%s.html" % s["code"])).write_text(render_set(s, pre), encoding="utf-8")
        sets.append(s)
        print("  %-4s %3d cards, %d sections -> sets/%s.html"
              % (s["code"], s["total"], len(s["sections"]), s["code"]))

    (out / "index.html").write_text(render_index(sets, pre), encoding="utf-8")
    print("built %d sets, %d card tiles -> %s"
          % (len(sets), sum(s["total"] for s in sets), out))


if __name__ == "__main__":
    main()
