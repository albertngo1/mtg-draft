#!/usr/bin/env python3
"""Sealed pool -> best 40, calibrated on 17Lands trophy decks.

Two signals, deliberately unequal:

  1. sealed GIH WR      (whole 17Lands population)  -- how good the card is
  2. trophy maindeck rate (100 trophy pools)        -- what 7-win players BUILD

They correlate at r=0.82, so trophy rate is mostly redundant. It is therefore not
averaged in; only its *residual* against the rate GIH predicts is used, shrunk
toward zero by sample size. A card that winners play more often than its GIH
implies gets a small bump; one they leave in the sideboard gets a small cut.

Pair choice uses a FRONT-LOADED mean of the pair's top 23 playables (weight
1/(i+4)): in sealed the bombs decide the colour, the 23rd playable does not.

Measured by leave-one-out over the 100 HOB ArenaDirect_Sealed trophy decks:
  colour pair, top-1 ........ 47%   (always-guess-BR baseline: 42%)
  colour pair, top-2 ........ 72%   (with --pair-prior 0.003)
  cards, when pair matches .. 86%   of the algorithm's 23 were in the real 40

Usage:
  python3 src/sealed_algo.py --set HOB --pool mypool.txt
  python3 src/sealed_algo.py --set HOB --pool mypool.txt --json
  python3 src/sealed_algo.py --set HOB --validate
Pool file: one card per line, "2x Name" / "2 Name" / "Name" all work; blanks and
# comments ignored. Basics are ignored.
"""
import argparse, collections, json, math, os, re, statistics as st, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "cache")
WUBRG = "WUBRG"
BASIC = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
PAIRS = [a + b for i, a in enumerate(WUBRG) for b in WUBRG[i + 1:]]

K_SHRINK = 10.0      # pseudo-observations of the GIH-implied play rate
LAMBDA = 0.060       # WR points per unit of play-rate residual
PAIR_PRIOR = 0.003   # WR points per z of format pair frequency (0 = ignore format)
N_SPELLS = 23
CREATURE_FLOOR = 13  # p25 of trophy decks; below this the deck stops functioning
SPLASH_MAX = 2
N_LANDS = 17         # 77 of 93 forty-card trophy decks; 16 only for a very low curve
UTIL_LAND_MIN = 0.50 # shrunk trophy play rate a utility land must clear to take a slot
UTIL_LAND_MAX = 3

# ---------------------------------------------------------------- mana costs
def pips(mana_cost):
    """({hard colour pips}, [{hybrid halves}, ...]) from a {..}{..} cost string."""
    hard, hybrid = set(), []
    for s in re.findall(r"\{([^}]+)\}", mana_cost or ""):
        if "/" in s:
            parts = {p for p in s.split("/") if p in WUBRG}
            if parts:
                hybrid.append(parts)
        elif s in WUBRG:
            hard.add(s)
    return hard, hybrid


def castable(card, pair):
    """Hybrid pips count as either half, so {B/R} cards are mono-pair, not gold."""
    hard, hybrid = pips(card.get("mana_cost", ""))
    return hard.issubset(pair) and all(h & pair for h in hybrid)


def off_colour_pips(card, pair):
    hard, hybrid = pips(card.get("mana_cost", ""))
    return len(hard - pair) + sum(1 for h in hybrid if not (h & pair))


def is_creature(c): return any("Creature" in t for t in c.get("types", []))
def is_land(c):     return any("Land" in t for t in c.get("types", []))

# ---------------------------------------------------------------- scoring
def _fit(rows):
    xs = [r[0] for r in rows]; ys = [r[1] for r in rows]
    mx, my = st.mean(xs), st.mean(ys)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return my - b * mx, b


def build_scores(db, trophy_cards):
    """trophy_cards: [{card, n_pool, n_main}] -> {name: {score, gih, ...}}"""
    tro = {r["card"]: r for r in trophy_cards}
    fit = [(db[n]["gih"], r["n_main"] / r["n_pool"]) for n, r in tro.items()
           if r["n_pool"] >= 8 and db.get(n, {}).get("gih")]
    a, b = _fit(fit)
    rmed = collections.defaultdict(list)
    for v in db.values():
        if v.get("gih"):
            rmed[v["rarity"]].append(v["gih"])
    rmed = {k: st.median(v) for k, v in rmed.items()}

    out = {}
    for n, c in db.items():
        if n in BASIC:
            continue
        r = tro.get(n)
        gih, src = c.get("gih"), "gih"
        if gih is None:
            # No sealed sample at all is itself evidence: nobody plays it.
            if r and r["n_pool"] >= 6 and b:
                gih = max(0.44, min(0.62, (r["n_main"] / r["n_pool"] - a) / b))
                src = "est-play"
            else:
                gih = rmed.get(c.get("rarity", "common"), 0.552) - 0.010
                src = "est-rarity"
        hat = a + b * gih
        p_obs, n_obs = ((r["n_main"] / r["n_pool"], r["n_pool"]) if r and r["n_pool"] else (hat, 0))
        p_adj = (n_obs * p_obs + K_SHRINK * hat) / (n_obs + K_SHRINK)
        out[n] = {"score": gih + LAMBDA * (p_adj - hat), "gih": gih,
                  "play_adj": p_adj, "play_hat": hat, "n_pool": n_obs, "src": src}
    return out, (a, b)


def pair_priors(pairs, total):
    vals = {p: math.log((pairs.get(p, 0) + 1) / (total + 10)) for p in PAIRS}
    m, s = st.mean(vals.values()), st.pstdev(vals.values()) or 1.0
    return {p: (v - m) / s for p, v in vals.items()}

# ---------------------------------------------------------------- build
def evaluate_pair(pool, db, sc, pair):
    P = set(pair)
    cands = sorted(((sc[n]["score"], n) for n in pool
                    if n not in BASIC and n in sc
                    and castable(db[n], P) and not is_land(db[n])), reverse=True)
    top = cands[:N_SPELLS]
    if len(top) < N_SPELLS:
        return None
    w = [1.0 / (i + 4) for i in range(len(top))]
    return sum(s * wi for (s, _), wi in zip(top, w)) / sum(w), top, cands


def build(pool, db, sc, priors, pair_prior=None):
    pp = PAIR_PRIOR if pair_prior is None else pair_prior
    results = []
    for p in PAIRS:
        r = evaluate_pair(pool, db, sc, p)
        if r:
            results.append((r[0] + pp * priors[p], r[0], p, r[1], r[2]))
    if not results:
        raise ValueError("no colour pair has 23 castable non-land cards in this pool")
    results.sort(reverse=True)
    _, mean, pair, top, cands = results[0]
    names = [n for _, n in top]

    creatures = sum(1 for n in names if is_creature(db[n]))
    if creatures < CREATURE_FLOOR:
        spare = [(s, n) for s, n in cands[N_SPELLS:] if is_creature(db[n])]
        weakest = sorted((sc[n]["score"], n) for n in names if not is_creature(db[n]))
        while creatures < CREATURE_FLOOR and spare and weakest:
            _, add = spare.pop(0)
            _, drop = weakest.pop(0)
            names.remove(drop); names.append(add); creatures += 1

    # Utility lands compete with basics, not with the 23 spells: trophy decks run
    # ~2 of them inside a 17-land mana base (Hobbit Hole is played 87% of the time).
    P = set(pair)
    util = sorted(((sc[n]["score"], n) for n in pool
                   if n not in BASIC and n in sc and is_land(db[n])
                   and castable(db[n], P) and sc[n]["play_adj"] >= UTIL_LAND_MIN),
                  reverse=True)[:UTIL_LAND_MAX]

    worst = min(sc[n]["score"] for n in names)
    splash = sorted(((sc[n]["score"], n) for n in set(pool)
                     if n in sc and not is_land(db[n]) and not castable(db[n], set(pair))
                     and off_colour_pips(db[n], set(pair)) == 1 and sc[n]["score"] > worst),
                    reverse=True)[:SPLASH_MAX]
    avg_cmc = st.mean(db[n].get("cmc", 0) for n in names)
    lands = N_LANDS if avg_cmc >= 2.90 else N_LANDS - 1
    util_names = [n for _, n in util]
    basics = lands - len(util_names)
    wpips = collections.Counter()
    for n in names:
        for c in pips(db[n].get("mana_cost", ""))[0]:
            wpips[c] += 1
    # Round the first colour and give the second the rest, so the lands always add up to `lands`.
    both = sum(wpips[c] for c in pair)
    first = round(basics * (wpips[pair[0]] / both if both else 0.5))
    split = {pair[0]: first, pair[1]: basics - first}
    left = collections.Counter(names)            # the creature floor can swap cards across the line
    cut = []
    for _, n in cands:
        if left[n]:
            left[n] -= 1
        else:
            cut.append(n)
    return {"pair": pair, "mean_score": round(mean, 4),
            "pair_scores": [(round(m, 4), p) for _, m, p, _, _ in results],
            "spells": sorted(names, key=lambda n: -sc[n]["score"]),
            "splash": [n for _, n in splash],
            "creatures": creatures, "avg_cmc": round(avg_cmc, 2),
            "lands": lands, "utility_lands": util_names, "basics": split,
            "cut": cut[:12]}

# ---------------------------------------------------------------- io
def read_pool(src):
    """Accept a path or an already-read blob. '2x Name', '2 Name', 'Name', and
    MTGA's own export line ('2 Name (HOB) 123') all parse."""
    text = src if "\n" in src or not os.path.exists(src) else open(src).read()
    pool = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if not line or line.lower() in ("deck", "sideboard", "commander"):
            continue
        line = re.sub(r"\s*\([A-Z0-9]{3,5}\)\s*\d*\s*$", "", line)  # MTGA export suffix
        m = re.match(r"^(\d+)\s*x?\s+(.*)$", line)
        n, name = (int(m.group(1)), m.group(2).strip()) if m else (1, line)
        pool += [name] * n
    return pool


def load(expansion, fmt):
    db = json.load(open(os.path.join(CACHE, f"carddb_{expansion}.json")))
    tro = json.load(open(os.path.join(CACHE, f"trophy_{expansion}_{fmt}.json")))
    return db, tro


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", dest="expansion", required=True)
    ap.add_argument("--format", default="ArenaDirect_Sealed")
    ap.add_argument("--pool", help="pool file, or - for stdin")
    ap.add_argument("--pair-prior", type=float, default=PAIR_PRIOR)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--decks", action="store_true",
                    help="dump the cached trophy decklists as JSON")
    ap.add_argument("--shapes", action="store_true",
                    help="dump the shape of the cached trophy decks as JSON")
    ap.add_argument("--catalog", action="store_true",
                    help="dump every card's score/GIH/trophy play rate as JSON")
    a = ap.parse_args()
    db, tro = load(a.expansion, a.format)
    if a.validate:
        return validate(a.expansion, a.format, db, a.pair_prior)
    if a.decks:
        print(json.dumps(decklists(a.expansion, a.format, db)))
        return 0
    if a.shapes:
        print(json.dumps(shapes(a.expansion, a.format, db, tro)))
        return 0
    if a.catalog:
        sc, (fa, fb) = build_scores(db, tro["cards"])
        rows = []
        for n, s in sc.items():
            c = db[n]
            rows.append({"name": n, "score": s["score"], "gih": s["gih"],
                         "play": s["play_adj"], "play_hat": s["play_hat"],
                         "n_pool": s["n_pool"], "src": s["src"],
                         "delta": s["play_adj"] - s["play_hat"],
                         "img": c.get("img", ""), "mana_cost": c.get("mana_cost", ""),
                         "cmc": c.get("cmc", 0), "rarity": c.get("rarity", ""),
                         "types": c.get("types", []),
                         "colors": sorted(pips(c.get("mana_cost", ""))[0])
                                   or sorted({x for h in pips(c.get("mana_cost", ""))[1] for x in h}),
                         "is_land": is_land(c), "is_creature": is_creature(c)})
        rows.sort(key=lambda r: -r["score"])
        print(json.dumps({"expansion": a.expansion, "format": a.format,
                          "n_decks": tro["n_decks"], "pairs": tro["pairs"],
                          "shapes": tro["shapes"], "creatures": tro["creatures"],
                          "lands": tro["lands"], "fit": [fa, fb], "cards": rows}))
        return 0
    if not a.pool:
        ap.error("--pool or --validate required")
    pool = read_pool(sys.stdin.read() if a.pool == "-" else a.pool)
    unknown = sorted({n for n in pool if n not in db and n not in BASIC})
    if unknown:
        msg = {"error": "unknown card names", "unknown": unknown}
        print(json.dumps(msg) if a.json else
              "unknown card names (check spelling): " + ", ".join(unknown))
        return 1
    sc, _ = build_scores(db, tro["cards"])
    r = build(pool, db, sc, pair_priors(tro["pairs"], tro["n_decks"]), a.pair_prior)
    if a.json:
        r["cards"] = {n: sc[n] | {"img": db[n].get("img", ""),
                                  "mana_cost": db[n].get("mana_cost", ""),
                                  "cmc": db[n].get("cmc", 0),
                                  "rarity": db[n].get("rarity", ""),
                                  "types": db[n].get("types", [])}
                      for n in set(r["spells"] + r["splash"] + r["cut"] + r["utility_lands"])}
        r["trophy_pairs"] = tro["pairs"]
        r["n_trophy_decks"] = tro["n_decks"]
        print(json.dumps(r, indent=1)); return 0

    print(f"POOL {len(pool)} cards | format {a.expansion} {a.format} "
          f"({tro['n_decks']} trophy decks)")
    print("\npair ranking (front-loaded top-23 score):")
    for m, p in r["pair_scores"]:
        star = " <=" if p == r["pair"] else ""
        print(f"  {p}  {m:.4f}  (trophy share {tro['pairs'].get(p,0)}/{tro['n_decks']}){star}")
    mana = ", ".join(f"{v} {n}" for n, v in
                     zip([{"W":"Plains","U":"Island","B":"Swamp","R":"Mountain","G":"Forest"}[c]
                          for c in r["pair"]], r["basics"].values()))
    print(f"\nBUILD {r['pair']} — {len(r['spells'])} spells, {r['creatures']} creatures, "
          f"{r['lands']} lands, avg MV {r['avg_cmc']}")
    print(f"  mana: {mana}" + (f" + {', '.join(r['utility_lands'])}" if r["utility_lands"] else ""))
    print(f"{'':2}{'card':<34}{'score':>7}{'sealGIH':>9}{'trophy play':>13}")
    for n in r["spells"]:
        s = sc[n]
        pr = f"{s['play_adj']*100:.0f}% (n={s['n_pool']})" if s["n_pool"] else "-"
        print(f"  {n:<34}{s['score']:>7.4f}{s['gih']:>9.3f}{pr:>13}")
    if r["splash"]:
        print("\nsplash candidates (single off-colour pip, better than your worst include):")
        for n in r["splash"]:
            print(f"  {n:<34}{sc[n]['score']:>7.4f}  needs {sorted(pips(db[n]['mana_cost'])[0]-set(r['pair']))}")
    print("\nfirst cards below the line:", ", ".join(r["cut"][:8]))
    return 0


# Mana fixing is not only in the lands. A splash is supported by anything that can
# produce the off-colour pip: an on-colour basic, a dual, a land that FETCHES a basic
# (Hobbit Hole, 87% maindecked, reads as a colourless land but is a source for every
# colour), and Treasure makers, which are one-shot but do cast the one card you splashed.
FIX_TAP_RX = re.compile(r"\{T\}[^.\n]{0,45}: Add ([^.\n]{0,60})")
FIX_ANY_RX = re.compile(r"any (?:one )?color", re.I)
# Match the SHAPE of a land search, not one phrasing of it: "up to two basic land cards
# ... put one onto the battlefield" has to count the same as "a basic land card, put it
# onto the battlefield". Whether it reaches the battlefield or only the hand/top is then
# read off the same sentence.
FIX_SEARCH_RX = re.compile(
    r"[Ss]earch your library for[^.]{0,40}basic land[^.]*", re.I)
FIX_ONTO_RX = re.compile(r"onto the battlefield", re.I)
FIX_TREASURE_RX = re.compile(r"[Cc]reate (?:a|X|one|two|three|that many) (?:tapped )?Treasure")
# Effects that hand the mana to the OPPONENT fix their colours, not yours:
# "Gift a Treasure ... they create a Treasure token"; Settle the Wreckage's basics go to
# the player whose creatures were exiled.
FIX_NOT_YOURS_RX = re.compile(
    r"they create a Treasure|opponent creates a Treasure|"
    r"[Tt]hat player may search their library|search their library", re.I)
# A Treasure's own mana ability is quoted as reminder text on every card that makes one,
# sometimes nested inside a larger parenthetical (Bilbo's Gambit). Strip the ability text
# itself, not just the bracket, or the card reads as having a mana ability of its own.
REMINDER = re.compile(r'"?\{T\}, Sacrifice this token: Add one mana of any color\.?"?')


def fixing_kind(name, db, text):
    """How a card can pay for an off-colour pip, strongest class first.

      'source'   a repeatable mana ability that produces the colour — a dual, a rock like
                 Giant's Boulder, or a dork like Woodland Weavemaster ({T}: Add X mana of
                 any ONE color). Colourless-only abilities ({T}: Add {C}) do not count:
                 they ramp, they do not fix.
      'fetch'    puts a basic onto the BATTLEFIELD (Hobbit Hole, Troop of Ponies).
      'tutor'    finds a basic but only to hand or the top of the library — it fixes which
                 land you draw, does not add one, and still costs a land drop.
      'treasure' one shot, and only if the token is yours.

    Returns (kind, colours it can produce)."""
    body = text.get(name, "")
    if not body:
        return None, set()
    bare = REMINDER.sub(" ", body)
    m = FIX_TAP_RX.search(bare)
    if m:
        produced = {c for c in WUBRG if ("{%s}" % c) in m.group(1)}
        if FIX_ANY_RX.search(m.group(1)):
            produced = set(WUBRG)
        if produced:
            return "source", produced
    m = FIX_SEARCH_RX.search(bare)
    if m and not FIX_NOT_YOURS_RX.search(bare):
        return ("fetch" if FIX_ONTO_RX.search(m.group(0)) else "tutor"), set(WUBRG)
    if FIX_TREASURE_RX.search(bare) and not FIX_NOT_YOURS_RX.search(body):
        return "treasure", set(WUBRG)
    return None, set()


REMOVAL_RX = re.compile(
    r"\bdestroy target|\bexile target (?:creature|permanent|attacking)|"
    r"deals? \d+ damage to target|target creature gets -|fight target", re.I)
BASIC_OF = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
COLOR_OF = {v: k for k, v in BASIC_OF.items()}
MAIN_SOURCE_MIN = 4     # a colour you are actually IN, vs one you are splashing


def deck_colors(md, db, text=None):
    """Main colours and splash colours, read off the registered 40 itself.

    17Lands ships a `colors` string per trophy, but it disagrees with the mana base on
    11 of 93 HOB decks — it called one deck 'BGw' that runs 7 Swamp, 6 Mountain, 1 Plains
    and no Forest. The deck is the ground truth, so: a colour with >= MAIN_SOURCE_MIN
    sources (basics plus any nonbasic land that taps for it) is a main colour; a colour
    that appears in the spells' pips with fewer sources than that is a splash."""
    text = text or {}
    src = collections.Counter()
    for m in md:
        if m in BASIC:
            src[COLOR_OF[m]] += 1
        elif is_land(db.get(m, {})):
            body = text.get(m, "")
            for c in WUBRG:
                if ("{%s}" % c) in body or "any color" in body.lower():
                    src[c] += 1
    used = collections.Counter()
    for m in md:
        if m in BASIC or is_land(db.get(m, {})):
            continue
        hard, hybrid = pips(db.get(m, {}).get("mana_cost", ""))
        for c in hard:
            used[c] += 1
        for h in hybrid:
            if len(h) == 1:
                used[next(iter(h))] += 1
    main = {c for c in WUBRG if src[c] >= MAIN_SOURCE_MIN}
    if len(main) < 2:                       # very light mana base — fall back to pip count
        main = {c for c, _ in used.most_common(2)}
    splash = {c for c in WUBRG if used[c] and c not in main}
    return main, splash


_oracle_cache = {}


def _oracle(expansion):
    """Oracle text, for the removal heuristic. Absent is fine — removal just goes unreported."""
    out = {}
    try:
        for ln in open(os.path.join(CACHE, f"cards_{expansion}.ndjson")):
            d = json.loads(ln)
            if "_meta" not in d:
                out[d["name"]] = d.get("text", "")
    except Exception:
        pass
    return out


def _dist(vals):
    return {str(k): v for k, v in sorted(collections.Counter(vals).items())}


def _quart(vals, weights=None):
    """p25 / median / p75, weighted when the sample is stratified.

    The colour sweep over-collects some colour pairs, so an unweighted median over the
    whole corpus is a median of the wrong population. Post-stratification weights put
    each pair back at its true share before the quantiles are read off."""
    pairs = sorted(zip(vals, weights if weights is not None else [1.0] * len(vals)))
    if not pairs:
        return [0, 0, 0]
    total = sum(w for _, w in pairs)
    out, targets, acc, i = [], (0.25, 0.5, 0.75), 0.0, 0
    for t in targets:
        cut = t * total
        while i < len(pairs) - 1 and acc + pairs[i][1] < cut:
            acc += pairs[i][1]
            i += 1
        out.append(pairs[i][0])
    return out


def _wdist(vals, weights):
    """Distribution in whole decks, scaled so the bars stay readable after reweighting."""
    agg = collections.Counter()
    for v, w in zip(vals, weights):
        agg[v] += w
    scale = len(vals) / max(sum(agg.values()), 1e-9)
    return {str(k): round(v * scale, 1) for k, v in sorted(agg.items())}


def shapes(expansion, fmt, db, tro):
    """What the winning 40s actually look like: counts, curve, and splash anatomy.

    Restricted to the UNBIASED deck set (the unfiltered most-recent query) — the colour
    sweep over-samples whichever colours it swept, which would skew every count here."""
    import glob
    d = os.path.join(CACHE, "trophies", f"{expansion}_{fmt}")
    idx_path = os.path.join(CACHE, f"trophy_index_{expansion}_{fmt}.json")
    try:
        idx = json.load(open(idx_path))
        unbiased = set(idx["unbiased"])
        meta = {e["aggregate_id"]: e for e in idx["entries"]}
    except Exception:
        unbiased, meta = set(), {}
    text = _oracle(expansion)
    sc, _ = build_scores(db, tro["cards"])

    decks, splashes = [], []
    land_use = collections.Counter()
    # Given a card opened 2+ times, how often is the second copy maindecked? Split by
    # legendary, because the usual advice is that the legend rule makes copy 2 a dead
    # draw — a set with legendary COMMONS is exactly where that advice breaks.
    dup_open, dup_play = collections.Counter(), collections.Counter()
    core = []          # (index into decks) of the unbiased subset, for the colour truth
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        aid = os.path.basename(f).split("_")[0]
        pass
        try:
            e = json.load(open(f))
        except Exception:
            continue
        cards = e["cards"]
        groups = e["decks"][0]["groups"]
        md = [cards[str(i)]["name"] for i in groups[0]["cards"]]
        if len(md) != 40 or any(m not in db for m in md if m not in BASIC):
            continue
        # 17Lands returns 40 Plains as a placeholder for a deck its owner has not
        # shared. It parses fine and means nothing — drop it before it reaches a
        # mean or a colour read.
        if all(m in BASIC for m in md):
            continue
        sideboard = [cards[str(i)]["name"] for i in (groups[1]["cards"] if len(groups) > 1 else [])]
        pool_names = [cards[str(i)]["name"] for i in e.get("pool", [])
                      if str(i) in cards and cards[str(i)]["name"] not in BASIC]
        basics = [m for m in md if m in BASIC]
        util = [m for m in md if m not in BASIC and is_land(db[m])]
        spells = [m for m in md if m not in BASIC and not is_land(db[m])]
        creatures = [m for m in spells if is_creature(db[m])]
        curve = collections.Counter(min(int(db[m].get("cmc", 0)), 7) for m in spells)
        ccurve = collections.Counter(min(int(db[m].get("cmc", 0)), 7) for m in creatures)
        copies = collections.Counter(spells)
        up, lo = deck_colors(md, db, text)
        shape = ("pure 2c" if len(up) == 2 and not lo else
                 "2c + splash" if len(up) == 2 else "3 colours")
        fix = collections.Counter()
        for m in md:
            if m in BASIC:
                continue
            k, _ = fixing_kind(m, db, text)
            if k:
                fix[k] += 1
        if (not unbiased) or aid in unbiased:
            core.append(len(decks))
        pool_ct, md_ct = collections.Counter(pool_names), collections.Counter(md)
        for c, q in pool_ct.items():
            if q >= 2 and c in db:
                dup_open[c] += 1
                if md_ct.get(c, 0) >= 2:
                    dup_play[c] += 1
        gihs = [sc[m]["gih"] for m in spells if m in sc]
        rar = collections.Counter(db[m].get("rarity") for m in spells)
        # A premium card left in the sideboard that the deck could actually cast is the
        # cleanest available proxy for a build mistake, and winners almost never do it.
        benched = sum(1 for m in set(sideboard)
                      if m not in BASIC and m in sc and sc[m]["gih"] >= 0.60
                      and castable(db[m], up) and not is_land(db[m]))
        dupes = collections.Counter(md)
        decks.append({
            "pair": "".join(sorted(up, key=WUBRG.index)),
            "worst": min(gihs) if gihs else 0,
            "bombs": sum(1 for g in gihs if g >= 0.60),
            "benched": benched,
            "rare": rar.get("rare", 0) + rar.get("mythic", 0),
            "common": rar.get("common", 0), "uncommon": rar.get("uncommon", 0),
            "pool_used": (len(spells) / len(pool_names)) if pool_names else 0,
            "legend_dupes": sum(1 for c, q in dupes.items() if q >= 2 and c not in BASIC
                                and "Legendary" in " ".join(db[c].get("types", []))),
            "duals": fix["source"], "fetchers": fix["fetch"],
            "tutors": fix["tutor"], "treasures": fix["treasure"],
            "spells": len(spells), "lands": len(basics) + len(util), "util": len(util),
            "creatures": len(creatures), "noncreature": len(spells) - len(creatures),
            "removal": sum(1 for m in spells if REMOVAL_RX.search(text.get(m, ""))),
            "early": curve[1] + curve[2], "late": sum(v for k, v in curve.items() if k >= 5),
            "avg_mv": st.mean(db[m].get("cmc", 0) for m in spells),
            "max_copies": max(copies.values()), "shape": shape,
            "curve": curve, "ccurve": ccurve})
        for m in util:
            land_use[m] += 1
        if shape != "2c + splash":
            continue
        off = [m for m in spells if not castable(db[m], up)]
        for c in lo:
            n_basic = sum(1 for m in md if m == BASIC_OF[c])
            kinds = collections.Counter()
            for m in md:
                if m in BASIC:
                    continue
                k, produced = fixing_kind(m, db, text)
                if k and c in produced:
                    kinds[k] += 1
            splashes.append({"w": 1.0, "pair": "".join(sorted(up, key=WUBRG.index)),
                             "color": c, "n_cards": len(off),
                             "basics": n_basic,
                             "duals": kinds["source"], "fetchers": kinds["fetch"],
                             "tutors": kinds["tutor"], "treasures": kinds["treasure"],
                             "fixers": sum(kinds.values()),
                             "sources": n_basic + kinds["source"] + kinds["fetch"],
                             "sources_all": n_basic + sum(kinds.values()),
                             "cards": [{"name": m,
                                        "cost": db[m].get("mana_cost", ""),
                                        "mv": db[m].get("cmc", 0),
                                        "gih": sc[m]["gih"] if m in sc else None,
                                        "img": db[m].get("img", ""),
                                        "off_pips": off_colour_pips(db[m], up),
                                        "kind": ("removal" if REMOVAL_RX.search(text.get(m, ""))
                                                 else "creature" if is_creature(db[m])
                                                 else "other spell")}
                                       for m in off]})
    # Post-stratification: a colour pair's TRUE share comes from the unbiased subset,
    # its sampled share from everything fetched. Weights are clipped so one rare stratum
    # cannot dominate, and a pair absent from the unbiased subset is pushed to the floor.
    truth = collections.Counter(decks[i]["pair"] for i in core)
    samp = collections.Counter(x["pair"] for x in decks)
    weight = {}
    if truth and samp != truth:
        nt, ns = sum(truth.values()), sum(samp.values())
        for k, v in samp.items():
            weight[k] = (min(10.0, max(0.1, (truth.get(k, 0) / nt) / (v / ns)))
                         if truth.get(k) else 0.1)
    W = [weight.get(x["pair"], 1.0) for x in decks]
    for sp_ in splashes:
        sp_["w"] = weight.get(sp_["pair"], 1.0)
    n = len(decks)
    n_eff = (sum(W) ** 2 / sum(w * w for w in W)) if W else 0
    allsp = [(c, s["w"]) for s in splashes for c in s["cards"]]
    rows = {}
    for k in ("spells", "lands", "creatures", "noncreature", "util",
              "removal", "early", "late"):
        rows[k] = {"q": _quart([x[k] for x in decks], W),
                   "dist": _wdist([x[k] for x in decks], W)}
    return {
        "expansion": expansion, "format": fmt, "n_decks": n,
        "n_core": len(core), "n_effective": round(n_eff, 1), "stratified": bool(weight),
        "has_text": bool(text),
        "rows": rows,
        "avg_mv": [round(v, 2) for v in _quart([x["avg_mv"] for x in decks], W)],
        "curve": [{"mv": mv,
                   "all": round(sum(x["curve"][mv] * w for x, w in zip(decks, W)) / sum(W), 2),
                   "creature": round(sum(x["ccurve"][mv] * w for x, w in zip(decks, W)) / sum(W), 2)}
                  for mv in range(1, 8)],
        "copies": {"dist": _wdist([x["max_copies"] for x in decks], W),
                   "with_three_plus": round(sum(w for x, w in zip(decks, W)
                                                if x["max_copies"] >= 3) / sum(W) * n)},
        "by_shape": [{"shape": k, "n": len(v),
                      "lands": st.median([x["lands"] for x in v]),
                      "util": st.median([x["util"] for x in v]),
                      "creatures": st.median([x["creatures"] for x in v]),
                      "removal": st.median([x["removal"] for x in v]),
                      "duals": st.median([x["duals"] for x in v]),
                      "fetchers": st.median([x["fetchers"] for x in v]),
                      "share": round(100 * sum(weight.get(x["pair"], 1.0) for x in v)
                                     / max(sum(W), 1e-9)),
                      "no_fetcher": sum(1 for x in v if not x["fetchers"]),
                      "avg_mv": round(st.median([x["avg_mv"] for x in v]), 2)}
                     for k in ("pure 2c", "2c + splash", "3 colours")
                     for v in [[x for x in decks if x["shape"] == k]] if v],
        "splash": {
            "n": len(splashes),
            "cards_per_deck": _wdist([s["n_cards"] for s in splashes], [s["w"] for s in splashes]),
            "median_cards": _quart([s["n_cards"] for s in splashes],
                                    [s["w"] for s in splashes])[1] if splashes else 0,
            "colors": _wdist([s["color"] for s in splashes], [s["w"] for s in splashes]),
            "off_pips": _wdist([c["off_pips"] for c,_ in allsp], [w for _,w in allsp]),
            "kinds": _wdist([c["kind"] for c, _ in allsp], [w for _, w in allsp]),
            "mv": _wdist([int(c["mv"]) for c,_ in allsp], [w for _,w in allsp]),
            "basics": _wdist([s["basics"] for s in splashes], [s["w"] for s in splashes]),
            "duals": _wdist([s["duals"] for s in splashes], [s["w"] for s in splashes]),
            "fetchers": _wdist([s["fetchers"] for s in splashes], [s["w"] for s in splashes]),
            "tutors": _wdist([s["tutors"] for s in splashes], [s["w"] for s in splashes]),
            "treasures": _wdist([s["treasures"] for s in splashes], [s["w"] for s in splashes]),
            "sources": _wdist([s["sources"] for s in splashes], [s["w"] for s in splashes]),
            "sources_all": _wdist([s["sources_all"] for s in splashes], [s["w"] for s in splashes]),
            "median_sources": _quart([s["sources"] for s in splashes],
                                     [s["w"] for s in splashes])[1] if splashes else 0,
            "median_sources_all": _quart([s["sources_all"] for s in splashes],
                                         [s["w"] for s in splashes])[1] if splashes else 0,
            "naked": round(sum(s["w"] for s in splashes if s["sources_all"] <= 1)
                           / max(sum(s["w"] for s in splashes), 1e-9) * len(splashes)),
            "median_gih": round(_quart([c["gih"] for c, _ in allsp if c["gih"]],
                                       [w for c, w in allsp if c["gih"]])[1], 3) if allsp else 0,
            "top": [{"name": k, "n": round(v),
                     **{f: next(c[f] for c, _ in allsp if c["name"] == k)
                        for f in ("cost", "gih", "kind", "img")}}
                    for k, v in sorted(_wdist([c["name"] for c, _ in allsp],
                                              [w for _, w in allsp]).items(),
                                       key=lambda kv: -kv[1])[:12]],
        },
        "findings": {
            "worst": [round(v, 3) for v in _quart([x["worst"] for x in decks], W)],
            "worst_under": round(sum(w for x, w in zip(decks, W) if x["worst"] < 0.52)
                                 / sum(W) * n),
            "bombs": _quart([x["bombs"] for x in decks], W),
            "bombs_zero": round(sum(w for x, w in zip(decks, W) if not x["bombs"]) / sum(W) * n),
            "benched": _wdist([x["benched"] for x in decks], W),
            "benched_any": round(sum(w for x, w in zip(decks, W) if x["benched"]) / sum(W) * n),
            "rarity": {k: _quart([x[k] for x in decks], W)
                       for k in ("common", "uncommon", "rare")},
            "pool_used": round(_quart([x["pool_used"] for x in decks], W)[1] * 100),
            "legend_dupes": round(sum(w for x, w in zip(decks, W) if x["legend_dupes"])
                                  / sum(W) * n),
            "second_copy": {
                # None = too few pools opened two of one to say anything (not "0%")
                grp: (round(100 * st.median(rates)) if rates else None)
                for grp, rates in (
                    ("legendary", [dup_play.get(c, 0) / v for c, v in dup_open.items()
                                   if v >= 12 and "Legendary" in " ".join(db[c].get("types", []))]),
                    ("other", [dup_play.get(c, 0) / v for c, v in dup_open.items()
                               if v >= 12 and "Legendary" not in " ".join(db[c].get("types", []))]),
                )},
            "second_copy_top": sorted(
                ({"name": c, "rate": round(100 * dup_play.get(c, 0) / v), "n": v}
                 for c, v in dup_open.items()
                 if v >= 15 and "Legendary" in " ".join(db[c].get("types", []))),
                key=lambda x: -x["rate"])[:5],
        },
        "utility_lands": [{"name": k, "n": v, "text": text.get(k, "")}
                          for k, v in land_use.most_common(8)],
        "format_median_gih": round(st.median([c["gih"] for c in db.values() if c.get("gih")]), 3),
    }


def decklists(expansion, fmt, db):
    """The registered 40s themselves, one record per deck, for browsing.

    Unlike shapes(), this returns EVERY cached deck, not just the unbiased sample. The
    colour sweep's bias is a bias in *how many* decks of each colour were fetched — it
    poisons a frequency statistic, but a decklist is still a decklist. Browsing and
    card-level questions ("who played Troop of Ponies, and what with?") get strictly
    better with more of them. Each row carries `unbiased` so a UI can say which ones the
    aggregate was computed from. Each deck is split creatures / other spells / lands with
    copy counts, plus the curve, so a UI can render an index row without re-deriving."""
    import glob
    d = os.path.join(CACHE, "trophies", f"{expansion}_{fmt}")
    try:
        idx = json.load(open(os.path.join(CACHE, f"trophy_index_{expansion}_{fmt}.json")))
        unbiased = set(idx["unbiased"])
        meta = {e["aggregate_id"]: e for e in idx["entries"]}
    except Exception:
        unbiased, meta = set(), {}
    text = _oracle_cache.setdefault(expansion, _oracle(expansion))
    out = []
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        aid = os.path.basename(f).split("_")[0]
        try:
            e = json.load(open(f))
        except Exception:
            continue
        cards = e["cards"]
        md = [cards[str(i)]["name"] for i in e["decks"][0]["groups"][0]["cards"]]
        if len(md) != 40 or any(m not in db for m in md if m not in BASIC):
            continue
        # 17Lands returns 40 Plains as a placeholder for a deck its owner has not
        # shared. It parses fine and means nothing — drop it before it reaches a
        # mean or a colour read.
        if all(m in BASIC for m in md):
            continue
        m = meta.get(aid, {})
        up, lo = deck_colors(md, db, text)
        pair = "".join(sorted(up, key=WUBRG.index))
        colors = pair + "".join(sorted(lo, key=WUBRG.index)).lower()
        counts = collections.Counter(md)
        def group(pred):
            g = [{"name": k, "n": v, "mv": db[k].get("cmc", 0),
                  "cost": db[k].get("mana_cost", ""), "rarity": db[k].get("rarity", ""),
                  "img": db[k].get("img", ""),
                  "fix": fixing_kind(k, db, text)[0] if k not in BASIC else None,
                  "off": (k not in BASIC and not castable(db[k], up))}
                 for k, v in counts.items() if pred(k)]
            return sorted(g, key=lambda x: (x["mv"], x["name"]))
        spells = [m2 for m2 in md if m2 not in BASIC and not is_land(db[m2])]
        curve = collections.Counter(min(int(db[m2].get("cmc", 0)), 7) for m2 in spells)
        out.append({
            "id": aid[:8], "colors": colors, "pair": pair,
            "unbiased": (not unbiased) or aid in unbiased,
            "shape": ("pure 2c" if len(up) == 2 and not lo else
                      "2c + splash" if len(up) == 2 else "3 colours"),
            "colors_17lands": m.get("colors", ""),
            "wins": m.get("wins"), "losses": m.get("losses"), "time": m.get("time", "")[:10],
            "creatures": group(lambda k: k not in BASIC and not is_land(db[k]) and is_creature(db[k])),
            "spells": group(lambda k: k not in BASIC and not is_land(db[k]) and not is_creature(db[k])),
            "lands": group(lambda k: k in BASIC or is_land(db[k])),
            "n_creatures": sum(1 for m2 in spells if is_creature(db[m2])),
            "n_spells": len(spells), "n_lands": 40 - len(spells),
            "avg_mv": round(st.mean(db[m2].get("cmc", 0) for m2 in spells), 2),
            "curve": [curve[i] for i in range(1, 8)],
        })
    out.sort(key=lambda x: (x["pair"], x["shape"]))
    return {"expansion": expansion, "format": fmt, "n_decks": len(out),
            "n_unbiased": sum(1 for x in out if x["unbiased"]), "decks": out}


def validate(expansion, fmt, db, pair_prior):
    """Leave-one-out over the cached trophy events.

    TRAIN on everything, but SCORE only on the unbiased subset (the unfiltered
    100-most-recent query). The rest of the corpus comes from a colour-stratified
    sweep, so using it as the test set measures the algorithm against a colour mix
    that isn't the format's — WU decks are over-represented there roughly 30x."""
    import glob
    d = os.path.join(CACHE, "trophies", f"{expansion}_{fmt}")
    try:
        unbiased = set(json.load(open(os.path.join(
            CACHE, f"trophy_index_{expansion}_{fmt}.json")))["unbiased"])
    except Exception:
        unbiased = set()
    decks = []
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        aid = os.path.basename(f).split("_")[0]
        e = json.load(open(f)); cards = e["cards"]
        nm = lambda i: cards[str(i)]["name"]
        main = [nm(i) for i in e["decks"][0]["groups"][0]["cards"] if nm(i) not in BASIC]
        pool = [nm(i) for i in e["pool"]]
        cs = collections.Counter()
        for n in set(main):
            for c in pips(db[n].get("mana_cost", ""))[0]:
                cs[c] += 1
        # Train on the same decks the shipped aggregate was built from. The cache also holds
        # colour-swept decks; feeding those in raw trains on a colour mix that isn't the
        # format's, which is a different (worse) model than the one actually being served.
        decks.append({"pool": pool, "main": main, "test": (not unbiased) or aid in unbiased,
                      "pair": "".join(sorted((c for c, _ in cs.most_common(2)), key=WUBRG.index))})
    def weights_for(ds):
        """Post-stratification weights, same formula fetch_trophies.derive uses: a deck's
        colour pair's TRUE share (from the unbiased subset) over its share of this sample."""
        samp = collections.Counter(d["pair"] for d in ds)
        truth = collections.Counter(d["pair"] for d in ds if d["test"])
        if not truth or samp == truth:
            return {}
        ns, nt = sum(samp.values()), sum(truth.values())
        return {k: (min(10.0, max(0.1, (truth.get(k, 0) / nt) / (v / ns)))
                    if truth.get(k) else 0.1)
                for k, v in samp.items()}

    def rows(ds):
        w = weights_for(ds)
        pc, mc, w2 = collections.Counter(), collections.Counter(), collections.Counter()
        for x in ds:
            wx = w.get(x["pair"], 1.0)
            for n in set(x["pool"]):
                if n not in BASIC:
                    pc[n] += wx
                    w2[n] += wx * wx
            for n in set(x["main"]):
                mc[n] += wx
        out = []
        for n, raw in pc.items():
            if raw <= 0:
                continue
            n_eff = raw ** 2 / w2[n] if w2[n] else 0      # Kish effective sample size
            out.append({"card": n, "n_pool": n_eff,
                        "n_main": mc.get(n, 0) / raw * n_eff})
        return out
    meta = json.load(open(os.path.join(CACHE, f"trophy_{expansion}_{fmt}.json")))
    train_pool = [d for d in decks if d["test"]] if meta["n_decks"] == meta["n_unbiased"] else decks
    h1 = h2 = 0; ov = []; ovc = []
    for i, x in enumerate(decks):
        if not x["test"]:
            continue
        rest = [d for d in train_pool if d is not x]
        sc, _ = build_scores(db, rows(rest))
        pc = collections.Counter(y["pair"] for y in rest if len(y["pair"]) == 2)
        r = build(x["pool"], db, sc, pair_priors(pc, len(rest)), pair_prior)
        ok = r["pair"] == x["pair"]; h1 += ok
        h2 += x["pair"] in [p for _, p in r["pair_scores"][:2]]
        ca, cb = collections.Counter(x["main"]), collections.Counter(r["spells"])
        o = sum(min(ca[k], cb[k]) for k in cb) / len(r["spells"])
        ov.append(o); ok and ovc.append(o)
    n = len(ov)
    print(f"leave-one-out: trained on {len(train_pool)} decks, scored on the {n} unbiased ones "
          f"(pair-prior {pair_prior})")
    print(f"  pair top-1 {100*h1/n:.0f}%  top-2 {100*h2/n:.0f}%")
    print(f"  cards in the real 40: {100*st.mean(ov):.0f}% overall, "
          f"{100*st.mean(ovc):.0f}% when the pair matches")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
