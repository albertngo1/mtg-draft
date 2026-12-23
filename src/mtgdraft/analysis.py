import re
from .scale import PREMIUM_Z

def is_premium(c):
    """A strong card for its set and format: grade B- or better (see scale.py). Used everywhere we
    read openness (premiums seen/passed late by color). A fixed win rate can't do this: 55% is half of
    all Premier cards and nearly every best-of-three card."""
    return c.get("z") is not None and c["z"] >= PREMIUM_Z
# A premium surviving to this pick (or later) means the color is underdrafted upstream — too early
# before this and a strong card showing up means nothing.
OPEN_LATE_PICK = 5

_CONVERGE_RX = re.compile(r"\bconverge\b|colou?rs? of mana spent|for each colou?r of mana", re.I)
def _inflation(meta, tags):
    """Flag (with a plain-English caveat) cards whose GIH overstates their value in a clean 2-color
    deck. Only the *mechanically verifiable* cases — Converge/colors-of-mana and {X} costs — never a
    fuzzy 'this looks like a payoff' guess, which would re-introduce over-correction."""
    text = meta.get("text", "") or ""
    mana = meta.get("mana", "") or ""
    if "converge" in tags or _CONVERGE_RX.search(text):
        return {"kind": "converge",
                "note": "GIH reflects 4–5c soup pilots (scales with colors of mana spent); in a "
                        "2-color deck this plays as X≈2 — read it well below the headline."}
    if "{X}" in mana:
        return {"kind": "x-cost",
                "note": "X-cost: GIH skews to games where X was paid large; its value tracks the "
                        "mana you have spare, not the headline number."}
    return None
_REMOVAL_RX = re.compile(
    r"destroy target|exile target (creature|permanent|artifact|enchantment|nonland|tapped)|"
    r"deals \d+ damage to (any target|target|each|it)|fight|gets [-−]\d+/[-−]\d+|"
    r"[-−]\d+/[-−]\d+ until|tap target|can't block", re.I)
def _kind(type_line):
    t = type_line or ""
    if "Land" in t:
        return "land"
    if "Creature" in t or "Vehicle" in t:
        return "creature"
    if "Instant" in t or "Sorcery" in t:
        return "spell"
    return "other"
_TAG_RX = [
    # --- generic / always-on ---
    ("life-loss",       re.compile(r"loses? \d+ life|lose life|each opponent loses|drain", re.I)),
    ("lifegain",        re.compile(r"gains? \d+ life|gain life|lifelink", re.I)),
    ("ward",            re.compile(r"\bward\b", re.I)),
    ("counters",        re.compile(r"\+1/\+1 counter", re.I)),
    ("sacrifice",       re.compile(r"sacrifice", re.I)),
    ("graveyard",       re.compile(r"graveyard", re.I)),
    ("tokens",          re.compile(r"create .*token", re.I)),
    ("exile",           re.compile(r"\bexile", re.I)),
    ("evasion",         re.compile(r"flying|menace|can't be blocked|skulk|intimidate|trample", re.I)),
    ("card-draw",       re.compile(r"draw (a|one|two|three|\d+) card", re.I)),
    # --- MKM (Murders at Karlov Manor) ---
    ("clues",           re.compile(r"investigate|\bclue", re.I)),
    ("disguise",        re.compile(r"disguise|\bcloak\b", re.I)),
    ("collect-evidence", re.compile(r"collect evidence", re.I)),
    ("suspect",         re.compile(r"\bsuspect", re.I)),
    ("cases",           re.compile(r"to solve|solved\b", re.I)),
    # --- SOS / Secrets of Strixhaven (school spellslinger · soup · the five colleges) ---
    # Verified against the cached SOS pool — these are SOS's real keywords (magecraft/learn/lesson
    # from the ORIGINAL Strixhaven do NOT appear here; this set uses prepared/converge/paradigm).
    ("spells-matter",   re.compile(r"instant or sorcery|noncreature spell|whenever you cast", re.I)),
    ("prepared",        re.compile(r"\bprepared\b", re.I)),                 # creature ⁠// spell-half copy
    ("converge",        re.compile(r"\bconverge\b", re.I)),                 # soup payoff: scales w/ colors of mana
    ("paradigm",        re.compile(r"\bparadigm\b", re.I)),                 # recast the spell from exile
    ("fractal",         re.compile(r"\bfractal\b", re.I)),                  # Quandrix 0/0 +1/+1-counter token
    ("flashback",       re.compile(r"\bflashback\b|cast .{0,30}from your graveyard", re.I)),  # Lorehold gy value

    # --- MSH (Marvel Super Heroes) ---
    ("teamwork",      re.compile(r"\bteamwork\b", re.I)),                   # WU: tap creatures to pay teamwork costs
    ("power-up",      re.compile(r"\bpower-up\b", re.I)),                   # RG: once-per-game activated abilities
    ("villain",       re.compile(r"\bvillain\b", re.I)),                    # BR: Villain creature type / payoffs
    ("hero",          re.compile(r"\bhero\b", re.I)),                       # GW: Hero creature type / payoffs
    ("plan-counter",  re.compile(r"\bplan counter\b", re.I)),               # WR/WB: plan-counter enchantments
    ("attacks-alone", re.compile(r"attacks? alone", re.I)),                   # WB: solo-attacker payoffs
    ("draw-two",      re.compile(r"second card you draw|draw your second card", re.I)),  # UB: draw-two payoffs
]
# --- Typal / tribal detection (set-agnostic) -----------------------------------------------------
# In MTG oracle text creature types are Capitalized when used as a type ("other Squirrels you
# control", "whenever a Bird enters"), so we capture Capitalized tokens inside genuinely typal
# phrasings and drop the non-type words a capitalized-token grab would otherwise catch.
_NOT_A_TRIBE = {"Creature", "Creatures", "Token", "Tokens", "Permanent", "Permanents", "Player",
                "Players", "Opponent", "Opponents", "Card", "Cards", "Spell", "Spells", "Land",
                "Lands", "Color", "Colors", "Counter", "Counters", "Artifact", "Enchantment",
                "This", "Whenever", "When", "Target", "Each", "Another", "Other", "Attacking",
                "Blocking", "Blocked", "Tapped", "Untapped", "Defending", "Nonland", "Nontoken",
                "Legendary", "Basic", "Snow", "Modified", "Equipped", "Enchanted", "Saddled",
                "Chosen", "Named", "Up", "All", "Any", "Until", "Their", "Your", "Damage",
                "Noncreature", "Nonland", "Sacrificed", "Attacked",
                # subtypes and colors of cards that are not creatures
                "Equipment", "Aura", "Shrine", "Room", "Case", "Saga", "Lesson", "Rune", "Food",
                "Clue", "Treasure", "Blood", "Planeswalker", "Plains", "Island", "Swamp", "Mountain",
                "Forest", "Gate", "Town", "Cave", "Desert", "White", "Blue", "Black", "Red", "Green",
                "Colorless", "Multicolored", "Nonlegendary", "The", "Then"}
_IRREGULAR = {"mice": "Mouse", "wolves": "Wolf", "elves": "Elf", "dwarves": "Dwarf",
              "thieves": "Thief", "leeches": "Leech", "foxes": "Fox", "sphinxes": "Sphinx",
              "werewolves": "Werewolf", "heroes": "Hero", "allies": "Ally", "armies": "Army",
              "mercenaries": "Mercenary", "harpies": "Harpy", "oxen": "Ox", "cyclops": "Cyclops"}
def _norm_tribe(s):
    """Normalize a captured payoff-tribe token to its canonical singular Capitalized form so it
    matches Scryfall subtypes ('Squirrels'->'Squirrel', 'Mice'->'Mouse'). Leaves -ss/-us singulars
    (Fungus) alone."""
    k = (s or "").strip().lower()
    if k in _IRREGULAR:
        return _IRREGULAR[k]
    if k.endswith("s") and not k.endswith(("ss", "us")) and len(k) > 3:
        k = k[:-1]
    return k.capitalize()
_CHANGELING_RX = re.compile(r"is every creature type|\bchangeling\b", re.I)
# Typal-payoff phrasings → capture the referenced creature type(s). Patchwork-Banner-style
# "of the chosen type" is a FLEX anthem (names whatever your dominant tribe is).
_PAYOFF_RXS = [
    re.compile(r"\b([A-Z][a-z]+)s?\s+(?:creatures?\s+)?you control\s+(?:get|gets|gain|gains|have|has)\b"),
    re.compile(r"[Ww]henever (?:a|an|another)\s+([A-Z][a-z]+)(?:\s+or\s+(?:a|an|another)?\s*([A-Z][a-z]+))?\b"),
    re.compile(r"for each (?:other\s+)?([A-Z][a-z]+)\b"),
    re.compile(r"\b([A-Z][a-z]+)\s+spells?\s+you cast\b"),
]
def _changeling(meta):
    return bool(_CHANGELING_RX.search(meta.get("text", "") or ""))
def _tribal_payoff(meta):
    """If the card rewards a creature type (lord/anthem/typal-ETB/count/cast payoff), return
    {tribes:[...], flex:bool, kind:str}; else None. `flex` = names "the chosen type" (Patchwork
    Banner), so it serves whatever tribe you're densest in. Set-agnostic — works off oracle text."""
    text = meta.get("text", "") or ""
    if not text:
        return None
    flex = bool(re.search(r"of the chosen type", text, re.I))
    tribes = set()
    for rx in _PAYOFF_RXS:
        for m in rx.finditer(text):
            for g in m.groups():
                if g:
                    tribes.add(g)
    tribes = {_norm_tribe(t) for t in tribes if not {t, _norm_tribe(t)} & _NOT_A_TRIBE}
    if not tribes and not flex:
        return None
    return {"tribes": sorted(tribes), "flex": flex, "kind": "anthem" if flex else "typal"}
def _card_tags(meta):
    """Tag a card by mechanic/theme + role so pool-wide archetype leanings can be aggregated."""
    text = meta.get("text", "") or ""
    cmc, tl = meta.get("cmc"), meta.get("type", "")
    tags = [name for name, rx in _TAG_RX if rx.search(text)]
    if _REMOVAL_RX.search(text):
        tags.append("removal")
    if _changeling(meta):
        tags.append("changeling")
    if _tribal_payoff(meta):
        tags.append("tribal-payoff")
    if _kind(tl) == "creature" and isinstance(cmc, int):
        if cmc <= 2:
            tags.append("early-creature")
        if cmc >= 5:
            tags.append("top-end")
    return tags
def _tribes(cards):
    """Count creature subtypes across a card pool to surface tribal axes (e.g. Detective is a
    real MKM axis). Only counts subtypes on creature-type cards — subtypes also exist on lands /
    artifacts / enchantments (e.g. 'Equipment', 'Aura'), which aren't tribes. Returns an ordered
    {subtype: count} dict, most-common first."""
    from collections import Counter
    c = Counter()
    for card in cards:
        if _kind(card.get("type_line") or card.get("type")) != "creature":
            continue
        for st in card.get("subtypes") or []:
            c[st] += 1
    return dict(c.most_common())
def _tribes_readable(tribes, minimum=3):
    """Plain-English top tribes worth coaching on: 'Detective 5, Human 4'. Empty when no
    subtype reaches `minimum` (a 1-of isn't a tribe)."""
    return ", ".join(f"{st} {n}" for st, n in tribes.items() if n >= minimum)
_TRIBE_LIVE = 3   # a tribe is "live" (turns on its payoffs) at this many members (incl. changelings)
_PIP_RX = re.compile(r"\{([^}]+)\}")
def _castable_in(card, colors):
    """True if `card` is playable in a deck of `colors`. HYBRID-AWARE: parses the mana cost when
    present so a hybrid pip ({W/B}, {2/R}) is castable if EITHER side is available (or it's
    generic/Phyrexian), not treated as needing both colors. Falls back to the card's color letters
    when no mana string is stored (older cache). `colors` None/empty = no filter (whole pool).
    A small letter is a splash ("UGw"): a card may need one mana of it, not two. All small letters
    ("ur", typed by hand) means plain colors."""
    if not colors:
        return True
    on = {c for c in colors if c.isupper()} or set(colors.upper())
    splash = set(colors.upper()) - on
    mana = card.get("mana")
    if mana:                                        # split and two-faced cards: one castable side is enough
        return any(_payable(side, on, splash) for side in mana.split("//"))
    return all(ch in on | splash for ch in (card.get("color") or "") if ch in "WUBRG")

def _payable(mana, on, splash):
    splashed = False
    for g in _PIP_RX.findall(mana):
        parts = g.split("/")
        # a pip is satisfiable if any option is generic/X/snow/Phyrexian (non WUBRG) or on-color
        if any(p not in "WUBRG" for p in parts) or any(p in on for p in parts):
            continue
        if splashed or not any(p in splash for p in parts):
            return False                            # every option is an off-color colored pip
        splashed = True
    return True

# A third color is real at this many cards, and at this share of the second color's count. Below that it
# is a splash once this many gold cards tie it to a main color with a single pip. Set on 109 mythic HOB
# drafts whose decks are known: cards that made the deck but were marked off-color fell from 3.1% to 1.3%,
# and 3 decks got a third color they didn't play.
THIRD_MIN, THIRD_SHARE, SPLASH_GOLD = 5, 0.8, 2

def _needs(card):
    """{color: pips} a card can't be cast without. Hybrid pips aren't in it: either half pays. Of a split
    card it is the easier side."""
    from collections import Counter
    mana = card.get("mana")
    if mana:
        return min((Counter(g for g in _PIP_RX.findall(side) if g in "WUBRG")
                    for side in mana.split("//")), key=len)
    return Counter(ch for ch in card.get("color") or "" if ch in "WUBRG")
def _spells(cards):
    return [c for c in cards if _kind(c.get("type_line") or c.get("type")) != "land"]
def _written(main, splash=()):
    """'UGw': main colors, then splashes in small letters."""
    order = "WUBRG".index
    return "".join(sorted(main, key=order)) + "".join(sorted(splash, key=order)).lower()
def pick_colors(cards):
    """The colors a pile of picks points to: the two with the most mana symbols, plus a third when it is
    really there. '' while there is nothing to go on."""
    from collections import Counter
    cards = _spells(cards)
    pips = Counter(s for c in cards for g in (_PIP_RX.findall(c.get("mana") or "") or [c.get("color") or ""])
                   for s in "WUBRG" if s in g)
    main = [c for c, _n in pips.most_common(2)]
    if len(main) < 2:
        return _written(main)
    needs = [_needs(c) for c in cards]
    count = Counter(s for n in needs for s in n)
    enough = max(THIRD_MIN, THIRD_SHARE * min(count[s] for s in main))
    third = [s for s in "WUBRG" if s not in main and count[s] >= enough]
    splash = [s for s in "WUBRG" if s not in main + third and SPLASH_GOLD <= sum(
        1 for n in needs if n[s] == 1 and len(n) > 1 and set(n) - {s} <= set(main))]
    return _written(main + third, splash)
def deck_colors(cards):
    """The colors of a finished deck, copies listed one by one. Every color a card can't be cast without
    counts; up to three cards that each need a single pip of it make it a splash. '' when too many cards
    are unknown to tell."""
    from collections import Counter
    known = [c for c in _spells(cards) if c.get("mana") or c.get("color") in ("", "C")]
    if not known or len(known) < 0.75 * len(_spells(cards)):
        return ""
    needs = [_needs(c) for c in known]
    count = Counter(s for n in needs for s in n)
    main = [s for i, (s, n) in enumerate(count.most_common()) if i < 2 or n > 3]
    splash = [s for s in count if s not in main]
    for s in list(splash):                          # a card that needs more than one splash pip isn't splashed
        if any(sum(n[x] for x in splash) > 1 for n in needs if n[s]):
            main.append(s); splash.remove(s)
    for c in known:                                 # a hybrid card neither half of which is there yet
        if _castable_in(c, _written(main, splash)):
            continue
        for g in _PIP_RX.findall(c.get("mana") or ""):
            half = [p for p in g.split("/") if p in "WUBRG"]
            if len(half) > 1 and len(half) == len(g.split("/")) and not set(half) & set(main + splash):
                main.append(half[0])
    return _written(main, splash)
def tribal_read(cards, colors=None):
    """Tribal-COHERENCE read over a set of (enriched) cards — the axis that actually decides value in
    a typal set (BLB Squirrels/Birds, etc.), which raw color/curve metrics miss. Returns the dominant
    tribe, how many creatures FEED it (changelings count as every tribe — pure glue), the tribal
    PAYOFFS present and whether each is fed enough to turn on, and the off-tribe 'false friend' count.
    Pass `colors` to read only the cards castable in the deck's colors — without it, off-color cuts in
    the pool pollute the dominant tribe (a WU Birds deck reads as 'Mouse' off its cut red Mice). Empty
    dict when there's no tribal axis (no tribe reaches _TRIBE_LIVE and no payoff) — so non-typal
    decks/sets stay quiet and this never invents synergy that isn't there."""
    from collections import Counter
    cards = [c for c in cards if _castable_in(c, colors)]
    creatures = [c for c in cards if _kind(c.get("type_line") or c.get("type")) == "creature"]
    tribes = Counter()
    changelings = []
    for c in creatures:
        if c.get("changeling") or "changeling" in (c.get("tags") or []):
            changelings.append(c["name"])
        for st in c.get("subtypes") or []:
            tribes[st] += 1
    n_change = len(changelings)
    payoffs = [c for c in cards if c.get("tribal_payoff") or "tribal-payoff" in (c.get("tags") or [])]
    dominant, dom_count = (tribes.most_common(1)[0] if tribes else (None, 0))
    fed = dom_count + n_change
    if (fed < _TRIBE_LIVE) and not payoffs:
        return {}
    def _fed(tp):
        if not tp:
            return None
        if tp.get("flex"):
            return True
        return any((tribes.get(t, 0) + n_change) >= _TRIBE_LIVE for t in tp.get("tribes") or [])
    payoff_rows = []
    for c in payoffs:
        tp = c.get("tribal_payoff") or {"tribes": [], "flex": True, "kind": "typal"}
        payoff_rows.append({"name": c["name"], "tribes": tp.get("tribes") or [],
                            "flex": bool(tp.get("flex")), "kind": tp.get("kind"),
                            "fed": bool(_fed(tp))})
    off = [c["name"] for c in creatures
           if dominant and not (c.get("changeling") or "changeling" in (c.get("tags") or []))
           and dominant not in (c.get("subtypes") or [])]
    return {
        "dominant": dominant, "dominant_count": dom_count, "changelings": changelings,
        "fed": fed, "creatures": len(creatures),
        "concentration": round(fed / len(creatures), 2) if creatures else 0.0,
        "payoffs": payoff_rows, "payoffs_fed": sum(1 for p in payoff_rows if p["fed"]),
        "off_tribe": off,
    }
def tribal_readable(read):
    """Plain-English tribal coherence: 'Squirrel 11/16 (incl 2 changelings) · 3 payoffs fed'. ''
    when there's no tribal axis or no dominant tribe worth coaching on."""
    if not read or not read.get("dominant"):
        return ""
    parts = [f"{read['dominant']} {read['fed']}/{read['creatures']}"]
    nch = len(read.get("changelings") or [])
    if nch:
        parts[0] += f" (incl {nch} changeling{'s' if nch > 1 else ''})"
    pcount = len(read.get("payoffs") or [])
    if pcount:
        fedp = read.get("payoffs_fed", 0)
        tail = f"{pcount} payoff{'s' if pcount > 1 else ''}"
        tail += " fed" if fedp == pcount else f", {fedp}/{pcount} fed"
        parts.append(tail)
    noff = len(read.get("off_tribe") or [])
    if noff:
        parts.append(f"{noff} off-tribe")
    return " · ".join(parts)
def _archetype_lean(themes, curve, counts):
    """Rank the pool's strongest archetype signals (themes manifest, not prescribe). Aggro is a
    curve/creature read; the rest are scored by theme density and only the top couple are returned."""
    leans = []
    nonland = sum(curve.values()) or 1
    low = sum(n for mv, n in curve.items() if mv <= 2)
    if counts.get("creature", 0) >= 14 and low / nonland >= 0.45:
        leans.append("aggro / low-curve")
    scored = [
        ("aristocrats (sacrifice / life-loss)", themes.get("sacrifice", 0) + themes.get("life-loss", 0)),
        ("lifegain / lifedrain", themes.get("lifegain", 0) + themes.get("life-loss", 0)),
        ("clue / artifact value", themes.get("clues", 0)),
        ("graveyard / flashback value",
         themes.get("graveyard", 0) + themes.get("collect-evidence", 0) + themes.get("flashback", 0)),
        ("+1/+1 counters / fractals", themes.get("counters", 0) + themes.get("fractal", 0)),
        ("exile-matters", themes.get("exile", 0)),
        ("disguise / face-down tempo", themes.get("disguise", 0) + themes.get("ward", 0)),
        ("spellslinger (instants & sorceries)",
         themes.get("spells-matter", 0) + themes.get("paradigm", 0)),
        # soup is rare-but-loud: a few Converge/paradigm payoffs already signal the multicolor plan.
        ("soup / Converge (multicolor value)", themes.get("converge", 0) * 2 + themes.get("paradigm", 0)),
        # --- MSH archetypes ---
        ("heroes (GW — ETB / attack payoffs)", themes.get("hero", 0) * 2),
        ("villains (BR — tribal ETBs)",        themes.get("villain", 0) * 2),
        ("teamwork (WU — tap-to-pump spells)", themes.get("teamwork", 0) * 2),
        ("power-up stompy (RG — once-only activated)", themes.get("power-up", 0)),
        ("draw-two (UB — second-card payoffs)", themes.get("draw-two", 0) * 2),
        ("attacks-alone (WB — solo attacker)",  themes.get("attacks-alone", 0) * 3),
        ("plans (WB/WR — plan-counter value)",  themes.get("plan-counter", 0) * 2),
    ]
    strong = sorted((x for x in scored if x[1] >= 6), key=lambda x: -x[1])
    leans += [name for name, _ in strong[:2]]
    return leans
COLOR_NAMES = {"W": "white", "U": "blue", "B": "black", "R": "red", "G": "green", "C": "colorless"}
def _color_phrase(counter):
    """Spell out a {color-letter: count} map in plain English, most-passed first:
    {"G": 20, "R": 14, "U": 6} -> '20 green, 14 red, 6 blue'. Empty -> '' (caller skips it)."""
    items = sorted(counter.items(),
                   key=lambda kv: (-kv[1], "WUBRG".index(kv[0]) if kv[0] in "WUBRG" else 99))
    return ", ".join(f"{n} {COLOR_NAMES.get(ch, ch)}" for ch, n in items if n)
def _premiums_seen_by_color(offered_cards):
    """Premium cards (see is_premium) SEEN across a set of offered cards, counted by color
    pip. SEEN = taken + passed — the *unconfounded* supply reaching the seat. Reading openness off
    cards *passed* is blind to your own colors (you keep the premiums you take, so your drafted color
    never accumulates a passed count and reads as dry); counting what you SAW fixes that confound."""
    from collections import Counter
    return Counter(ch for c in offered_cards
                   if is_premium(c)
                   for ch in (c.get("color") or "") if ch in "WUBRG")
def _open_color_signal(picks):
    """Open-color read: premium cards (see is_premium) still SEEN late (pick >= OPEN_LATE_PICK)
    by color. A premium surviving to pick 5+ means that color is underdrafted upstream WHETHER OR NOT
    you took it — so we count every offered card (taken + passed), not just the ones you let go.
    Returns (signal_list, readable_phrase) with colors at >=4 late premiums seen, most-seen first."""
    from collections import Counter
    seen = Counter()
    for p in picks:
        if p["pick"] >= OPEN_LATE_PICK:
            seen += _premiums_seen_by_color(p["offered"])
    signal = [{"color": col, "color_name": COLOR_NAMES.get(col, col), "late_premiums_seen": n}
              for col, n in seen.most_common() if n >= 4]
    readable = ", ".join(f"{s['late_premiums_seen']} {s['color_name']}" for s in signal)
    return signal, readable
def _deck_needs(n, creatures, two_drops, removal, curve):
    """What the deck still needs RIGHT NOW, scaled to how far through the draft you are — so it reads
    'low on 2-drops' as a live priority instead of screaming 'few creatures' at pick 3. Targets are
    the Be-Boring/CABS end-state (16 creatures · 6 two-drops · 3-4 removal · ≤6 at 5+ MV)."""
    frac = min(1.0, n / 42.0)                       # ~fraction of a 45-card pool drafted
    needs = []
    if two_drops < round(6 * frac):   needs.append(f"2-drops ({two_drops})")
    if removal < round(3.5 * frac):   needs.append(f"removal (~{removal})")
    if creatures < round(16 * frac):  needs.append(f"creatures ({creatures})")
    five_plus = sum(v for k, v in curve.items() if int(k) >= 5)
    if five_plus > 6:                 needs.append(f"top-heavy ({five_plus} at 5+)")
    return needs
