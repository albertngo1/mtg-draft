import sys, os, json, re, hashlib, subprocess, time
from .config import DRAFTS, REPLAY, ROOT, STREAM
from .sources import UNKNOWN_SET, load_scry, ratings, resolve_ids, stale_ids
from .grades import load_grades_any, load_guide_notes
from .analysis import (COLOR_NAMES, _REMOVAL_RX, _archetype_lean, _card_tags,
                       _castable_in, _changeling, _color_phrase, _deck_needs, _inflation, _kind,
                       _open_color_signal, pick_colors, _premiums_seen_by_color, _tribal_payoff, _tribes,
                       _tribes_readable, is_premium, tribal_read, tribal_readable)
from .scale import grade_letter
from .results import last_colors
from .logread import (_PREM_NOTIFY_RX, _PREM_PICK_RX, infer_colors, premier_events, settle_set)

def _botdraft_payloads(text):
    """Pull every BotDraft DraftPack payload out of the raw stream, in log order."""
    out = []
    for ln in text.splitlines():
        if "BotDraft" not in ln or "DraftPack" not in ln:
            continue
        p = None
        m = re.search(r'"Payload":"(.*)"\}\s*$', ln)
        if m:
            try:                                   # Payload is an embedded escaped-JSON string
                p = json.loads(json.loads('"' + m.group(1) + '"'))
            except Exception:
                p = None
        if not p:                                  # fallback: regex the fields from the escaped line
            pk = re.search(r'PackNumber\\":(\d+)', ln); pi = re.search(r'PickNumber\\":(\d+)', ln)
            dp = re.search(r'DraftPack\\":\[([^\]]*)\]', ln)
            pc = re.search(r'PickedCards\\":\[([^\]]*)\]', ln)
            ev = re.search(r'EventName\\":\\"([^\\"]*)', ln)
            if not (pk and pi and dp):
                continue
            p = {"PackNumber": int(pk.group(1)), "PickNumber": int(pi.group(1)),
                 "DraftPack": re.findall(r"\d{5,7}", dp.group(1)),
                 "PickedCards": re.findall(r"\d{5,7}", pc.group(1)) if pc else [],
                 "EventName": ev.group(1) if ev else ""}
        out.append((p, ln))                            # keep the raw line for per-draft raw.log slicing
    return out
def _took(pick):
    """Every card id taken at one pick: none, one, or two (Pick-Two)."""
    return [i for i in [pick["taken"], *pick.get("also", [])] if i]
def _premier_segments(text):
    """Premier / human drafts log packs as `Draft.Notify` with a `PackCards` CSV (NOT the BotDraft
    `DraftPack` array), and picks as `MakePick` with `GrpIds`, both keyed by `draftId`. `SelfPack`,
    `SelfPick` and MakePick `Pick` are all 1-INDEXED and equal (SelfPick:1 == P1P1). SOS packs hold
    14 cards, so a pick at SelfPick:N has 15-N cards and a complete draft is 3*14 = 42 picks (no
    missing P1P1). A Pick-Two draft takes two cards per pack: 7 picks a pack, 42 cards, and each pick
    lists its second card in `also`. Reconstruct the SAME normalized {event, picks, pool, raw} shape
    `reconstruct_drafts` emits so the rest of the pipeline (enrich/analyze/replay) is format-agnostic."""
    did_event = premier_events(text)               # Draft.Notify itself names no event
    order, offers, takes, raws = [], {}, {}, {}
    for ln in text.splitlines():
        if "Draft.Notify" in ln and "PackCards" in ln:
            for did, spick, spack, cards in _PREM_NOTIFY_RX.findall(ln):
                if did not in raws:
                    raws[did] = []; order.append(did)
                offers.setdefault(did, {})[(int(spack), int(spick))] = re.findall(r"\d{5,7}", cards)
                raws[did].append(ln)
        elif "MakePick" in ln and "GrpIds" in ln:
            for did, gids, pack, pk in _PREM_PICK_RX.findall(ln):
                if did not in raws:
                    raws[did] = []; order.append(did)
                takes.setdefault(did, {})[(int(pack), int(pk))] = re.findall(r"\d+", gids)
                raws[did].append(ln)
    drafts = []
    for did in order:
        off = offers.get(did)
        if not off:                                    # MakePick-only id with no captured packs
            continue
        picks = []
        for spack, spick in sorted(off):
            tk = takes.get(did, {}).get((spack, spick)) or [None]
            picks.append({"pack": spack, "pick": spick, "offered": off[(spack, spick)],
                          "taken": tk[0], **({"also": tk[1:]} if tk[1:] else {})})
        drafts.append({"event": did_event.get(did, ""), "picks": picks,
                       "pool": [i for p in picks for i in _took(p)],
                       "raw": "\n".join(raws.get(did, []))})
    return drafts
def reconstruct_drafts(text):
    """Segment the stream into drafts and reconstruct each pick (offered + what was taken).
    Handles BOTH the BotDraft (Quick) `DraftPack` shape and the Premier/human `Draft.Notify`
    `PackCards` shape (appended via `_premier_segments`).
    Returns a list of {event, picks:[{pack,pick,offered:[ids],taken:id|None}], pool:[ids]}."""
    drafts, cur = [], None
    for p, ln in _botdraft_payloads(text):
        reset = p["PackNumber"] == 0 and p["PickNumber"] == 0
        if cur is None or (reset and cur.get("_last") != (0, 0)):
            cur = {"event": p.get("EventName", ""), "entries": [], "raw": []}
            drafts.append(cur)
        cur["entries"].append(p)
        cur["raw"].append(ln)                          # this draft's slice of the rolling stream
        cur["_last"] = (p["PackNumber"], p["PickNumber"])
    from collections import Counter
    for d in drafts:
        # sort by (pack, pick, #picked) so each pick's post-state (incl. the empty-pack closing
        # entry that shares the last pick's key) sorts AFTER it; dedupe exact repeats.
        seen, seq = set(), []
        for e in sorted(d["entries"], key=lambda e: (e["PackNumber"], e["PickNumber"],
                                                      len(e["PickedCards"]))):
            key = (e["PackNumber"], e["PickNumber"], len(e["PickedCards"]), len(e["DraftPack"]))
            if key in seen:
                continue
            seen.add(key); seq.append(e)
        picks = []
        for i, e in enumerate(seq):
            if not e["DraftPack"]:                  # empty-pack closing state — not a pick offer
                continue
            taken, base = None, Counter(e["PickedCards"])
            for nxt in seq[i + 1:]:                 # taken = first later state with one more card
                diff = Counter(nxt["PickedCards"]) - base
                if diff:
                    # a capture gap can make diff hold 2+ new cards — prefer (deterministically)
                    # one that was actually offered in THIS pack over an arbitrary dict ordering
                    cands = [c for c in e["DraftPack"] if c in diff]
                    taken = cands[0] if cands else next(iter(diff)); break
            if taken is None and len(e["DraftPack"]) == 1:
                taken = e["DraftPack"][0]            # last card of a pack is forced (no post-state needed)
            picks.append({"pack": e["PackNumber"] + 1, "pick": e["PickNumber"] + 1,
                          "offered": e["DraftPack"], "taken": taken})
        d["picks"] = picks
        d["pool"] = seq[-1]["PickedCards"] if seq else []
        d["raw"] = "\n".join(d.get("raw", []))         # join the draft's raw stream lines
        d.pop("entries", None); d.pop("_last", None)
    return drafts + _premier_segments(text)            # Quick (BotDraft) + Premier (Draft.Notify)
def _card_enricher(cfg, ids):
    """Return (fn id -> {name,color,rarity,cmc,gih,iwd,alsa,n,ds}, ratings_fmt) using 17Lands+Scryfall.
    If the live format has no win-rate data yet (e.g. a Quick-Draft re-run early in its window),
    proxy with the set's original PremierDraft over a wide historical window."""
    data, ratings_fmt = ratings(cfg["set"], cfg["fmt"], cfg["days"], cfg["refresh"])
    by_id = {str(c["mtga_id"]): c for c in data if c.get("mtga_id")}
    scry = load_scry()
    missing = stale_ids(scry, {str(i) for i in ids})  # absent OR below current schema -> (re)fetch
    if missing:
        # pass 17Lands names so a set without Scryfall arena_ids yet resolves by name instead
        resolve_ids(missing, {k: v.get("name") for k, v in by_id.items()}, cfg["set"])
        scry = load_scry()
    ds, _ = load_grades_any(cfg["set"])
    guide = load_guide_notes(cfg["set"])
    def card(cid):
        cid = str(cid); s = by_id.get(cid); meta = scry.get(cid, {})
        name = (s["name"] if s else meta.get("name", f"<{cid}?>")).split("//")[0].strip()
        tags = _card_tags(meta)
        c = {"id": cid, "name": name,
             "color": (s.get("color") if s else meta.get("color")) or "C",
             "rarity": ((s.get("rarity") if s else meta.get("rarity")) or "?")[:1].upper(),
             "cmc": meta.get("cmc"), "mana": meta.get("mana"), "type": meta.get("type", ""),
             "type_line": meta.get("type_line", ""),
             "types": meta.get("types", []), "subtypes": meta.get("subtypes", []),
             "keywords": meta.get("keywords", []), "loyalty": meta.get("loyalty"),
             "gih": s.get("ever_drawn_win_rate") if s else None,
             "z": s.get("z") if s else None,                   # GIH against the list's average (scale.py)
             "gp": s.get("win_rate") if s else None,           # Games Played WIN RATE
             "pr": s.get("play_rate") if s else None,          # play rate = % of decks that maindeck it
             "iwd": s.get("drawn_improvement_win_rate") if s else None,
             "alsa": s.get("avg_seen") if s else None,
             "n": (s.get("ever_drawn_game_count") if s else 0) or 0,
             "ds": ds.get(name.lower()),
             "tags": tags}
        if s and s.get("rated_in"):                # no win rate in this format yet: from this one
            c["rated_in"] = s["rated_in"]
        inflation = _inflation(meta, tags)
        if inflation:                              # only present when the GIH is selection-bias-inflated
            c["inflation"] = inflation
        if _changeling(meta):                      # counts as every creature type — tribal glue
            c["changeling"] = True
        payoff = _tribal_payoff(meta)
        if payoff:                                 # lord/anthem/typal payoff → which tribe it rewards
            c["tribal_payoff"] = payoff
        note = guide.get(name.lower())
        if note:                                   # expert per-card note from the LoL set guide, if any
            c["guide"] = note
        return c
    return card, ratings_fmt
def export_cards(cfg):
    """Lean per-card data for the WHOLE set, emitted once so the coaching agent can load it at
    draft start and resolve each pick's IDs against in-context data — no per-pick oracle-text
    streaming and no second 'let me read the card' fetch. Static during a draft (17Lands/Scryfall/
    grades/guide don't change), so it caches cleanly. Fields: id,name,color,cmc,pt,type,grade
    (a reviewer's), vs_set (the letter for its GIH WR), gih,alsa,iwd,n,text,(guide),(inflation)."""
    data, ratings_fmt = ratings(cfg["set"], cfg["fmt"], cfg["days"], cfg["refresh"])
    ids = [str(c["mtga_id"]) for c in data if c.get("mtga_id")]
    card, _ = _card_enricher(cfg, ids)
    scry = load_scry()
    out, seen = [], set()
    for cid in ids:
        c = card(cid)
        if c["name"] in seen:                      # one row per card (drop alt-art id duplicates)
            continue
        seen.add(c["name"])
        meta = scry.get(cid, {})
        rnd = lambda v, p: round(v, p) if isinstance(v, (int, float)) else v
        rec = {"id": c["id"], "name": c["name"], "color": c["color"], "cmc": c["cmc"],
               "pt": meta.get("pt"), "type": c.get("type_line") or c.get("type", ""),
               "grade": c.get("ds"), "vs_set": grade_letter(c["z"]), "gih": rnd(c["gih"], 4), "gp": rnd(c["gp"], 4),
               "pr": rnd(c["pr"], 3), "alsa": rnd(c["alsa"], 2), "iwd": rnd(c["iwd"], 3),
               "n": c["n"], "text": (meta.get("text") or "").strip()}
        if c.get("rated_in"):
            rec["rated_in"] = c["rated_in"]
        if c.get("guide"):
            rec["guide"] = c["guide"]
        if c.get("inflation"):
            rec["inflation"] = c["inflation"]
        out.append(rec)
    out.sort(key=lambda r: r["name"])
    return out, ratings_fmt
def analyze_pool(pool, picks, colors):
    """Deckbuilding metrics over the picked pool: composition, curve, two-drops, removal estimate,
    signals (on-color premiums available late = open lane), and target-vs-actual flags."""
    from collections import Counter
    scry = load_scry()
    counts = Counter(_kind(c.get("type")) for c in pool)
    nonland = [c for c in pool if _kind(c.get("type")) != "land"]
    curve = Counter(int(c["cmc"]) for c in nonland if isinstance(c["cmc"], int))
    removal = sum(1 for c in pool
                  if _REMOVAL_RX.search((scry.get(c["id"], {}).get("text", "") or "")))
    signals = []                                    # premium on-color cards still seen late (pick >= 6)
    for p in picks:
        if p["pick"] >= 6:
            for c in p["offered"]:
                if is_premium(c) and _castable_in(c, colors):
                    signals.append({"pack": p["pack"], "pick": p["pick"],
                                    "name": c["name"], "gih": round(c["gih"], 3)})
    five_plus = sum(n for mv, n in curve.items() if mv >= 5)
    flags = []
    if counts.get("creature", 0) < 15:
        flags.append(f"few creatures ({counts.get('creature',0)}/15-18)")
    if curve.get(2, 0) < 5:
        flags.append(f"low on 2-drops ({curve.get(2,0)}/5-7)")
    if removal < 3:
        flags.append(f"thin removal (~{removal}/3-4)")
    if five_plus > 6:
        flags.append(f"top-heavy ({five_plus} at 5+ MV, cap ~5-6)")
    # theme tags across the pool -> emergent archetype lean
    themes = Counter(t for c in pool for t in c.get("tags", []))
    lean = _archetype_lean(themes, curve, counts)
    tribes = _tribes(pool)                          # creature-subtype counts (Detective tribal etc.)
    tribal = tribal_read(pool, colors)               # coherence: on-color dominant tribe + payoffs fed
    # open-color read: premium cards (B- or better) still SEEN late (pick >= 5) by color — taken +
    # passed, NOT just passed. A premium surviving to pick 5+ means the color is underdrafted upstream
    # whether or not you took it; reading off *passed* would be blind to your own drafted colors (you
    # keep the premiums you take, so they'd never count). (Pick 1-4 are too early to mean much.)
    open_signal, open_readable = _open_color_signal(picks)
    return {
        "colors": colors,
        "counts": {"creatures": counts.get("creature", 0), "spells": counts.get("spell", 0),
                   "other": counts.get("other", 0), "lands": counts.get("land", 0),
                   "nonland": len(nonland), "total": len(pool)},
        "curve": {str(mv): curve[mv] for mv in sorted(curve)},
        "two_drops": curve.get(2, 0), "five_plus": five_plus, "removal_est": removal,
        "targets": {"creatures": "15-18", "two_drops": "5-7", "removal": "3-4",
                    "lands": 17, "five_plus_cap": "~5-6"},
        "themes": dict(themes.most_common()), "archetype_lean": lean,
        "tribes": tribes, "tribes_readable": _tribes_readable(tribes),
        "tribal": tribal, "tribal_readable": tribal_readable(tribal),
        "open_color_signal": open_signal, "open_color_readable": open_readable,
        "signals": signals[:12], "flags": flags,
    }
def _running_metrics(taken_cards, passed_cards, seen_cards, scry):
    """Compact cumulative deck state THROUGH the current pick, embedded per pick so a reader never
    has to reconstruct the pool. For the live (pending) pick this is your pool-so-far as you decide.
    `passed_cards` are the cards you saw and DIDN'T take so far — the "signaling to my left" view.
    `seen_cards` are ALL offered cards (taken + passed) — the unconfounded openness supply: read
    open colors off `premiums_seen_by_color`, NOT off what you passed (your own drafted color never
    accumulates a passed count, so passed-by-color reads your main color as dry — the confound)."""
    from collections import Counter
    counts = Counter(_kind(c.get("type")) for c in taken_cards)
    nonland = [c for c in taken_cards if _kind(c.get("type")) != "land"]
    curve = Counter(int(c["cmc"]) for c in nonland if isinstance(c["cmc"], int))
    removal = sum(1 for c in taken_cards
                  if _REMOVAL_RX.search(scry.get(c["id"], {}).get("text", "") or ""))
    colors = pick_colors(taken_cards)
    passed_by_color = Counter(ch for c in passed_cards
                              for ch in (c.get("color") or "") if ch in "WUBRG")
    prem_by_color = Counter(ch for c in passed_cards if is_premium(c)
                            for ch in (c.get("color") or "") if ch in "WUBRG")
    # premiums SEEN (taken + passed) by color — the unconfounded openness read (includes your own
    # drafted colors, which premiums_passed_by_color structurally misses).
    seen_prem_by_color = _premiums_seen_by_color(seen_cards)
    themes = Counter(t for c in taken_cards for t in c.get("tags", []))
    tribes = _tribes(taken_cards)                   # creature-subtype counts in the pool so far
    tribal = tribal_read(taken_cards, colors)        # coherence: on-color dominant tribe + payoffs
    curve_d = {str(mv): curve[mv] for mv in sorted(curve)}
    needs = _deck_needs(len(taken_cards), counts.get("creature", 0), curve.get(2, 0), removal, curve_d)
    return {"n": len(taken_cards), "colors": colors,
            "creatures": counts.get("creature", 0), "spells": counts.get("spell", 0),
            "other": counts.get("other", 0), "two_drops": curve.get(2, 0),
            "removal_est": removal, "curve": curve_d,
            "needs": needs, "needs_readable": ", ".join(needs) if needs else "on track",
            "passed_by_color": dict(passed_by_color),
            "passed_readable": _color_phrase(passed_by_color),
            "premiums_passed_by_color": dict(prem_by_color),
            "premiums_passed_readable": _color_phrase(prem_by_color),
            "premiums_seen_by_color": dict(seen_prem_by_color),
            "premiums_seen_readable": _color_phrase(seen_prem_by_color),
            "themes": dict(themes.most_common()),
            "tribes": tribes, "tribes_readable": _tribes_readable(tribes),
            "tribal": tribal, "tribal_readable": tribal_readable(tribal)}
def _by_grade(c):
    """Sort key: best first is the same order as GIH WR, but also holds when some cards are rated in
    another format. Unrated cards come last."""
    return -99 if c["z"] is None else c["z"]
def enrich_draft(cfg, draft):
    """Resolve every id in a reconstructed draft to names+ratings; offered lists sorted by GIH WR.
    Each pick carries (a) a cumulative `running` deck-state and (b) `wheel` flags on offered cards
    that came back around (seen one lap of the table earlier in the same pack: 8 picks, or 4 in a
    Pick-Two draft, which seats four). Adds a final `analysis` block."""
    pool_ids = [i for p in draft["picks"] for i in _took(p)]       # the deck = every card taken
    ids = {i for p in draft["picks"] for i in p["offered"]} | set(pool_ids)
    card, ratings_fmt = _card_enricher(cfg, ids)
    offered_ids = {(p["pack"], p["pick"]): set(p["offered"]) for p in draft["picks"]}
    lap = 4 if any(p.get("also") for p in draft["picks"]) else 8
    scry = load_scry()
    picks, taken_sofar, passed_sofar, seen_sofar = [], [], [], []
    for p in draft["picks"]:
        prev = offered_ids.get((p["pack"], p["pick"] - lap), set())   # same pack, one lap earlier
        mine = _took(p)
        offered = [dict(card(i), taken=(i in mine), wheel=(i in prev)) for i in p["offered"]]
        offered.sort(key=_by_grade, reverse=True)
        took = sorted((card(i) for i in mine), key=_by_grade, reverse=True)
        tk = took[0] if took else None              # Pick-Two: the better card leads, `also_taken` = the other
        if tk:                                      # only a MADE pick passes cards — the pending
            taken_sofar = taken_sofar + took        # pack's cards aren't "passed" while deciding.
            # NB: wheel laps re-add the same physical cards — intended, it overweights colors the
            # table keeps passing (which is exactly the open-lane signal being read).
            passed_sofar = passed_sofar + [c for c in offered if not c["taken"]]
            seen_sofar = seen_sofar + offered       # SEEN = taken + passed: the whole offered pack,
            # including the card you took — the unconfounded supply behind premiums_seen_by_color.
        picks.append({"pack": p["pack"], "pick": p["pick"], "taken": tk,
                      **({"also_taken": took[1:]} if took[1:] else {}),
                      "running": _running_metrics(taken_sofar, passed_sofar, seen_sofar, scry),
                      "offered": offered})
    pool = [card(i) for i in pool_ids]
    colors = cfg["colors"] if cfg.get("colors_explicit") else infer_colors(pool_ids, cfg)
    return {"set": cfg["set"], "fmt": cfg["fmt"], "event": draft.get("event", ""),
            "ratings_fmt": ratings_fmt, "n_picks": len(picks),
            "analysis": analyze_pool(pool, picks, colors), "picks": picks, "pool": pool}
def _write_json(path, obj):
    # pid-suffixed tmp: the capture daemon's on_data and a CLI `pull`/`draft` can both refresh
    # the same files concurrently — a shared tmp name would interleave their writes.
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)
def recolor(folder):
    """Redo a saved draft's analysis for the deck that was really submitted, when its colors differ from the
    ones guessed off the picks. Works from the saved file: the log may be long gone. True if it changed."""
    path = os.path.join(folder, "draft.json")
    try:
        with open(path) as f:
            state = json.load(f)
    except FileNotFoundError:                       # an event without a captured draft
        return False
    old = state["analysis"].get("colors", "")
    new = last_colors(folder)
    if not new or new == old:
        return False
    state["analysis"] = analyze_pool(state["pool"], state["picks"], new)
    _write_json(path, state)
    cur = os.path.join(DRAFTS, "current.json")
    try:
        with open(cur) as f:
            is_current = json.load(f).get("draft_id") == state.get("draft_id")
        if is_current:
            _write_json(cur, state)
    except (OSError, ValueError):
        pass
    replay = os.path.join(folder, "replay.md")      # written when the draft ended, before the deck was built
    if os.path.exists(replay):
        with open(replay, encoding="utf-8") as f:
            text = f.read()
        with open(replay, "w", encoding="utf-8") as f:
            f.write(text.replace(f"**Final deck: {old or '—'}**", f"**Final deck: {new}**", 1))
    return True
def _draft_fingerprint(draft):
    """Stable id for a draft = hash of its P1P1 pack, so re-runs overwrite the same archive file
    (no per-pick duplicates) and a different draft gets a different file."""
    first = sorted(draft["picks"][0]["offered"]) if draft["picks"] else []
    return hashlib.sha1((",".join(first)).encode()).hexdigest()[:8]
def _draft_date(draft, raw_log=None):
    """'YYYY-MM-DD_HHMM' stamp for a draft's bundle folder name. The DAY is the EventName's 8-digit
    date when present (e.g. 'QuickDraft_MKM_20260611' -> 2026-06-11), else the first-creation day.
    The HHMM time-of-day is stamped once at first creation — so MULTIPLE DRAFTS ON THE SAME DAY get
    distinct, chronologically-ordered folders (the day alone collided before). It is NOT recomputed
    afterwards: refresh_current reuses the existing folder's stamp for a known draft, so the name
    stays a stable idempotency key (a re-run overwrites the same folder) while still sorting by time.
    `raw_log`, when given, sources the time from its mtime instead of now()."""
    import datetime
    event = draft.get("event", "") or ""
    day = None
    m = re.search(r"(\d{8})(?:\D|$)", event)
    if m:
        y, mo, da = m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:8]
        if "2000" <= y <= "2099" and "01" <= mo <= "12" and "01" <= da <= "31":
            day = f"{y}-{mo}-{da}"
    when = (datetime.datetime.fromtimestamp(os.path.getmtime(raw_log))
            if raw_log and os.path.exists(raw_log) else datetime.datetime.now())
    return f"{day or when.date().isoformat()}_{when.strftime('%H%M')}"
def _bundle_parts(name):
    """Split a bundle folder name into (set, date, fingerprint). The fingerprint is the LAST
    '_'-segment, the set is the FIRST, and the date (if any) is the middle. Robust to both the new
    '<SET>_<YYYY-MM-DD>_<fp>' shape and the legacy '<SET>_<fp>' shape (date=None)."""
    parts = name.split("_")
    if len(parts) < 2:
        return (name, None, None)
    return (parts[0], "_".join(parts[1:-1]) or None, parts[-1])
def _find_bundle(set_code, fp):
    """Path of an existing bundle folder for this fingerprint (any date), or None. Lets a re-run
    reuse the prior bundle (and its raw.log mtime) instead of minting a new dated folder. A folder
    filed under another set still counts (it is the same draft, labelled before its set was known);
    one already under `set_code` wins."""
    try:
        names = sorted(os.listdir(DRAFTS))
    except FileNotFoundError:
        return None
    found = [n for n in names if _bundle_parts(n)[2] == fp and os.path.isdir(os.path.join(DRAFTS, n))]
    found.sort(key=lambda n: _bundle_parts(n)[0] != set_code)
    return os.path.join(DRAFTS, found[0]) if found else None
def _draft_cfg(cfg, draft):
    """Per-draft copy of cfg with set/fmt auto-detected from this draft's EventName, or its cards."""
    dcfg = dict(cfg)                                # "QuickDraft_MKM_20260608" -> fmt, set
    settle_set(dcfg, draft.get("event", ""), [i for p in draft["picks"] for i in p["offered"]])
    return dcfg
def _is_complete(picks):
    """Has this draft finished? True once the final pack has been drafted to its last pick — i.e.
    we've reached pack 3+ and its last pick equals pack 1's size (the pack length). A draft still
    in progress (the current one) has fewer picks and stays open. Derived purely from the log, so
    it works whether or not the tool was driven live."""
    if not picks:
        return False
    by_pack = {}
    for p in picks:
        by_pack.setdefault(p["pack"], []).append(p["pick"])
    pack_size = max(by_pack.get(1, [0]))
    last_pack = max(by_pack)
    return last_pack >= 3 and pack_size > 0 and max(by_pack[last_pack]) >= pack_size

def _replay_ai_enabled():
    """Add the model-written per-pick takes? MTG_REPLAY_AI overrides explicitly (1/0); otherwise
    default ON exactly when the auth token file is present — its presence IS the opt-in, and it
    survives daemon recycles (an env flag would be lost when a flag-less CLI respawns the daemon)."""
    v = os.environ.get("MTG_REPLAY_AI")
    if v is not None:
        return v.lower() not in ("", "0", "false", "no")
    return os.path.exists(os.path.join(ROOT, "claude-token.txt"))
still_working = lambda: None      # called every 30 s while a replay is written; the capture service sets it
def _make_replay(draft_json, out_md):
    """Best-effort: render the coached replay for a completed draft into its folder. Subprocess so a
    replay failure can never disturb the ETL/capture path. With AI takes enabled this is TWO sequential
    claude -p calls (per-pick takes + closing audit, ~2 min each, 240s inner timeout apiece), so the
    outer cap must exceed their sum — 300s used to kill a slow render mid-flight, silently dropping the
    AI commentary that the render-once guard then locked in forever (see _needs_replay)."""
    cmd = [sys.executable, REPLAY, draft_json, out_md]
    cmd.append("--ai" if _replay_ai_enabled() else "--no-ai")   # explicit: replay now defaults AI on
    try:
        p, end = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), time.time() + 600
        while True:
            try:
                p.wait(timeout=30)
                return
            except subprocess.TimeoutExpired:
                if time.time() > end:
                    p.kill(); p.wait()
                    return
                still_working()
    except Exception:
        pass

def _needs_replay(folder, replay_md, max_ai_retries=3):
    """Should we (re)render this draft's replay.md? Yes when none exists yet. Additionally SELF-HEAL:
    if AI takes are enabled but a prior render produced none (a transient claude failure — timeout,
    401 during a token refresh, network blip — silently yields an AI-less replay that the old
    render-once guard would lock in permanently), re-render to backfill the takes. Bounded by a sidecar
    attempt counter so a *persistent* AI outage can't loop a multi-minute claude call on every poll."""
    if not os.path.exists(replay_md):
        return True
    if not _replay_ai_enabled():
        return False                                  # AI off → deterministic replay is final
    try:
        if "\U0001f916" in open(replay_md, encoding="utf-8").read():
            return False                              # 🤖 takes already present — done
    except Exception:
        return False
    marker = os.path.join(folder, ".replay_ai_attempts")
    try:
        n = int(open(marker).read().strip())
    except Exception:
        n = 0
    if n >= max_ai_retries:
        return False                                  # gave up — keep the AI-less deterministic replay
    try:
        open(marker, "w").write(str(n + 1))
    except Exception:
        pass
    return True

def refresh_current(cfg):
    """Parse the capture stream and persist every draft in it as a self-contained BUNDLE folder:
    drafts/<set>_<YYYY-MM-DD>_<fingerprint>/ holding draft.json (the enriched cumulative store), raw.log (just
    this draft's slice of the rolling stream), and — once the draft is complete — replay.md (the
    coached audit/playback). The most recent draft is also mirrored to drafts/current.json. Older,
    already-bundled drafts are skipped (they don't change), so this stays cheap to call every pick.
    Returns (latest_state, n_drafts, current_path) or None if there's nothing to parse."""
    try:
        with open(STREAM, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return None
    drafts = reconstruct_drafts(text)
    if not drafts:
        return None
    # Arena periodically TRUNCATES its own Player.log; the follower then re-dumps a SHORT copy of a
    # draft we've already captured in full. That surfaces as a second same-fingerprint segment with
    # fewer picks. Collapse segments by fingerprint, keeping the MOST COMPLETE (max picks) instance,
    # so a truncated re-dump can never regress a draft's history. Order by first appearance so the
    # "latest" draft stays the most recent one.
    best, order = {}, []
    for d in drafts:
        fp = _draft_fingerprint(d)
        if fp not in best:
            order.append(fp); best[fp] = d
        elif len(d.get("picks") or []) > len(best[fp].get("picks") or []):
            best[fp] = d
    drafts = [best[fp] for fp in order]
    os.makedirs(DRAFTS, exist_ok=True)
    # "Latest" = the draft whose bytes sit LAST in the live stream (the actively-drafted one is always
    # at the tail). This is TRUE physical recency, robust where the older keys fail: the EventName date
    # ties across every same-day Quick draft (so position decided — fragile), and a bundle's frozen
    # folder date embeds its CREATION clock-time, so a stale draft first written at 23:11 days ago would
    # permanently outrank one written 16:09 today. The fingerprint-collapse above already kept each
    # draft's most-complete instance, so a truncated re-dump of an old draft (short → dropped) can't
    # hijack the tail. Tiebreak by list position. (Folder naming still uses the frozen date for
    # idempotency — only the latest/current.json choice changed.)
    def _end_off(d):
        raw = d.get("raw") or ""
        anchor = raw.rsplit("\n", 1)[-1] or raw
        return text.rfind(anchor) if anchor else -1
    ends = [_end_off(d) for d in drafts]
    latest_idx = max(range(len(drafts)), key=lambda i: (ends[i], i)) if drafts else -1
    # Precompute each draft's deterministic bundle metadata (set/fingerprint/date). The date is
    # parsed from the EventName (raw.log mtime fallback for malformed dates), so it — NOT list
    # position — is the right key for "which draft is most recent." reconstruct_drafts returns ALL
    # Quick (BotDraft) drafts before ALL Premier segments, so an old Premier re-dump always lands
    # last; choosing latest by position would then mirror that stale draft into current.json.
    # Pick the chronologically newest instead (tiebreak: later stream position wins on equal dates).
    meta = []
    for idx, d in enumerate(drafts):
        # --set / --fmt / --colors are about the draft on screen, never about older ones in the stream
        dcfg = _draft_cfg(cfg if idx == latest_idx else
                          {**cfg, "set_explicit": False, "fmt_explicit": False, "colors_explicit": False}, d)
        fp = _draft_fingerprint(d)
        existing = _find_bundle(dcfg["set"], fp)
        # Date is deterministic: REUSE the existing bundle's own folder-embedded date once written
        # (it never changes), so a reprocess can't re-date the same draft into a second folder.
        # Only compute fresh on first creation — clean 8-digit EventName date, else today() (the
        # capture-day, since live drafts are bundled the day they happen; MKM's malformed 7-digit
        # date can't be parsed). raw.log mtime is a poor key (rewritten every refresh), so it's gone.
        if existing:
            old_set, date, _fp = _bundle_parts(os.path.basename(existing))
            if dcfg["set"] == UNKNOWN_SET:
                dcfg["set"] = old_set
        folder = os.path.join(DRAFTS, f"{dcfg['set']}_{(existing and date) or _draft_date(d)}_{fp}")
        relabelled = bool(existing) and existing != folder
        if relabelled:                              # same draft, better label: move it, don't copy it
            try:
                os.rename(existing, folder)
            except OSError:
                pass
        meta.append((dcfg, fp, folder, relabelled))
    latest = None
    for idx, d in enumerate(drafts):
        is_latest = idx == latest_idx
        # Bundle name carries the draft's date (deterministic; see _draft_date) so it sorts/reads
        # chronologically while staying the idempotency key.
        dcfg, fp, folder, relabelled = meta[idx]
        draft_json = os.path.join(folder, "draft.json")
        if not is_latest and os.path.exists(draft_json):
            # Skip re-bundling an already-written draft ONLY when it can't have grown. A bundle
            # first written early (e.g. 1 pick) and later treated as "not latest" would otherwise
            # stay frozen; re-enrich it when this pass reconstructed MORE picks or more taken cards
            # (the last pick of a draft can arrive together with the next draft's first pack).
            try:
                with open(draft_json) as jf:
                    old = json.load(jf)
                stored = (old.get("set"), old.get("n_picks", 0), len(old.get("pool") or []))
            except Exception:
                stored = (None, 0, 0)
            if stored[0] == dcfg["set"] and stored[1] >= len(d["picks"]) and stored[2] >= len(d["pool"]):
                continue                            # already bundled at full length; won't change
        os.makedirs(folder, exist_ok=True)
        raw = d.pop("raw", "")                       # keep raw out of the enriched JSON
        played = "" if dcfg.get("colors_explicit") else last_colors(folder)
        state = enrich_draft({**dcfg, "colors": played, "colors_explicit": True} if played else dcfg, d)
        state["draft_id"] = fp
        _write_json(draft_json, state)
        try:
            with open(os.path.join(folder, "raw.log"), "w", encoding="utf-8") as f:
                f.write(raw + "\n")
        except Exception:
            pass
        # Render the replay when the draft is first seen complete. We do NOT re-render a replay that
        # already has its content (the latest complete draft stays "latest" until the next draft
        # starts, and every refresh in that window would otherwise clobber it / burn a claude call) —
        # but _needs_replay DOES retry, bounded, when AI takes were requested yet a transient failure
        # produced an AI-less replay, so a missed run self-heals instead of locking in forever. To
        # force a re-render after a code change, run src/replay.py on the bundle by hand.
        replay_md = os.path.join(folder, "replay.md")
        if ((not is_latest) or _is_complete(state["picks"])) \
                and (relabelled or _needs_replay(folder, replay_md)):
            _make_replay(draft_json, replay_md)
        if is_latest:
            cur_path = os.path.join(DRAFTS, "current.json")
            _write_json(cur_path, state)
            latest = (state, len(drafts), cur_path)
    return latest
