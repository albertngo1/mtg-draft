import sys, os, json, re, time
from .config import DRAFTS, HERE
from .sources import UNKNOWN_SET, NoRatings, load_scry, ratings, resolve_ids, stale_ids
from .analysis import COLOR_NAMES, _castable_in
from .grades import load_grades_any
from .scale import grade_letter, grade_scale
from .results import deck_line, of_draft, record_line
from .logread import LogUnreachable, _read_mode, infer_colors, pull_pack, settle_set

def print_pool_line(picked):
    """POOL line listing every card taken so far, with `xN` for duplicates. Built from the LIVE
    picked-card IDs (pull_pack's `picked`) — the same fresh source as the pack itself — so it can
    NEVER go stale the way current.json can when the daemon lags. Resolves names from the warm
    Scryfall cache (no fetch). The point: the agent reads the exact pool every pick, never recalls
    card counts from memory. Best-effort: silent if there are no picks / cache is cold."""
    if not picked:
        return
    from collections import Counter
    scry = load_scry()
    cnt, color = Counter(), {}
    for i in picked:
        rec = scry.get(str(i), {})
        n = (rec.get("name") or f"<{i}?>").split("//")[0].strip()
        cnt[n] += 1
        color[n] = rec.get("color") or "C"
    # color tag per card so on/off-color is visible at a glance (the auto-detected colors in the
    # table can be polluted by stray off-color picks — the agent judges on/off from these tags).
    parts = [f"{n}({color[n]})" + (f"x{k}" if k > 1 else "") for n, k in sorted(cnt.items())]
    print(f"  POOL ({sum(cnt.values())}): " + " · ".join(parts))

def print_deck_state():
    """Print the FULL strategic deck-state dashboard read from the structured store
    (data/drafts/current.json, kept fresh by the capture daemon): counts/curve, archetype lean,
    themes, the open-color signal, premiums passed by color, and target flags — so the coach can
    reason about signals / open lanes / curve / needs on EVERY pick straight from the output, not
    just raw creature counts. Best-effort: silent if the store isn't ready yet."""
    try:
        with open(os.path.join(DRAFTS, "current.json")) as f:
            d = json.load(f)
        a = d.get("analysis", {}); c = a.get("counts", {}) or {}
        run = ((d.get("picks") or [{}])[-1] or {}).get("running", {}) or {}
        cv = a.get("curve", {}) or {}
        curve = " ".join(f"{k}:{cv[k]}" for k in sorted(cv, key=lambda x: int(x)))
        print(f"  DECK (current.json): {c.get('creatures', 0)} creatures · {c.get('spells', 0)} spells"
              f" · {c.get('other', 0)} other · removal {a.get('removal_est', '?')}"
              f" · 2-drops {a.get('two_drops', '?')} · 5+ {a.get('five_plus', '?')} · curve {curve}")
        lean = a.get("archetype_lean") or []
        if lean:
            print(f"  ARCHETYPE: {' · '.join(lean)}   [colors {a.get('colors', '?')}]")
        themes = a.get("themes") or {}
        if themes:
            print("  THEMES: " + " · ".join(f"{k} {v}" for k, v in list(themes.items())[:6]))
        if a.get("tribal_readable"):                # coherence read (dominant tribe fed-count + payoffs)
            print(f"  TRIBES: {a['tribal_readable']}")
        elif a.get("tribes_readable"):
            print(f"  TRIBES: {a['tribes_readable']}")
        if a.get("open_color_readable"):
            print(f"  OPEN (premiums flowing late): {a['open_color_readable']}")
        if run.get("premiums_passed_readable"):
            print(f"  PASSED (premiums let go): {run['premiums_passed_readable']}")
        # progress-scaled needs only — analysis.flags use END-STATE thresholds ("few creatures"
        # fires from pick 1) and overlap needs (e.g. top-heavy in both), so they'd duplicate/alarm.
        print(f"  NEED: {run.get('needs_readable') or 'on track'}")
    except Exception:
        pass

def print_draft_summary(state, n_drafts, path):
    head = state["event"] or f"{state['set']} {state['fmt']}"
    extra = f"  ({n_drafts} drafts in stream — showing most recent)" if n_drafts > 1 else ""
    print(f"\n  DRAFT — {head} — {state['n_picks']} picks{extra}")
    print(f"  ratings: {state.get('ratings_fmt', state['fmt'])}   ·   full detail: "
          f"{os.path.relpath(path, HERE)}")
    res = of_draft(state.get("draft_id"))
    if res and record_line(res):
        print(f"  RECORD: {record_line(res)}")
    print()
    for p in state["picks"]:
        tk = p["taken"]
        if not tk:
            print(f"  P{p['pack']}P{p['pick']:<2} (current pack — no pick yet)")
            continue
        g = f"{tk['gih']*100:.1f}%" if tk.get("gih") else "n/a"
        line = f"  P{p['pack']}P{p['pick']:<2} {tk['name']} ({tk['color']} {g})"
        for c in p.get("also_taken") or []:         # Pick-Two: the second card
            line += f" + {c['name']} ({c['color']} " + (f"{c['gih']*100:.1f}%)" if c.get("gih") else "n/a)")
        best = p["offered"][0]                      # flag a clearly-better card left in the pack
        if best["id"] != tk["id"] and best.get("gih") and tk.get("gih") \
                and best.get("rated_in") == tk.get("rated_in") and best["gih"] - tk["gih"] > 0.03:
            line += f"   ⚠ passed {best['name']} ({best['gih']*100:.1f}%)"
        print(line)
    a = state.get("analysis")
    if a:
        c = a["counts"]
        print(f"\n  DECK ({a['colors'] or '—'}):  {c['creatures']} creatures · {c['spells']} spells · "
              f"{c['other']} other · {c['lands']} land   |   ~{a['removal_est']} removal · "
              f"{a['two_drops']} two-drops · {a['five_plus']} at 5+ MV")
        print("  CURVE (nonland):  " + ("  ".join(f"{mv}:{n}" for mv, n in a["curve"].items()) or "—"))
        if a.get("themes"):
            th = "  ".join(f"{t}:{n}" for t, n in list(a["themes"].items())[:8])
            print(f"  THEMES:  {th}")
        if a.get("tribal_readable"):
            print(f"  TRIBES:  {a['tribal_readable']}")
        elif a.get("tribes_readable"):
            print(f"  TRIBES:  {a['tribes_readable']}")
        if a.get("archetype_lean"):
            print(f"  ARCHETYPE LEAN:  {'  ·  '.join(a['archetype_lean'])}")
        if a.get("open_color_readable"):
            print(f"  OPEN COLORS (premiums still flowing to you, pick 5+):  {a['open_color_readable']}")
        last_run = next((p["running"] for p in reversed(state["picks"]) if p.get("running")), None)
        if last_run and last_run.get("premiums_passed_readable"):
            print(f"  PREMIUMS PASSED (good cards you let go, by color):  "
                  f"{last_run['premiums_passed_readable']}")
        if last_run and last_run.get("needs_readable"):
            print(f"  STILL NEEDS (prioritize next picks):  {last_run['needs_readable']}")
        if a["flags"]:
            print("  ⚠ " + "  ·  ".join(a["flags"]))
    if res and res["decks"]:
        d, n = res["decks"][-1], len(res["decks"])
        print(f"\n  SUBMITTED DECK{f' (version {n} of {n})' if n > 1 else ''}, {sum(d['main'].values())} cards:  {deck_line(res, d)}")
    print()
def watch(cfg):
    """Poll Player.log and auto-print the ranked table each time a new pack appears.
    Standalone/blocking — run it in its own terminal (ideally on the laptop with --local).
    Ctrl-C to stop."""
    try:
        sys.stdout.reconfigure(line_buffering=True)   # stream live even when piped
    except Exception:
        pass
    where = f"{cfg['ssh']} over SSH" if _read_mode(cfg) == "ssh" else "local log"
    print(f"\n  Watching {where} for new packs — {cfg['set']} {cfg['fmt']}"
          + (f", colors {cfg['colors']}" if cfg["colors"] else "")
          + f". Poll {cfg['poll']}s. Ctrl-C to stop.\n")
    last = trouble = None
    while True:
        try:
            ids, pk, pi, picked, event = pull_pack(cfg)   # handles both Quick (DraftPack) and Premier
        except LogUnreachable as e:                       # say so once, then keep trying
            if trouble != str(e):
                trouble = str(e)
                print(f"  {trouble}\n  Still trying.")
            time.sleep(cfg["poll"])
            continue
        except SystemExit:                                # no pack yet / draft not open — keep polling
            time.sleep(cfg["poll"])
            continue
        except Exception as e:
            print(f"  (log read failed: {e} — retrying)")
            time.sleep(cfg["poll"])
            continue
        trouble = None
        key = (pk, pi, tuple(ids))
        if key != last:
            last = key
            settle_set(cfg, event, ids + picked)      # set/fmt from the event or cards, unless explicit
            if not cfg["colors_explicit"]:            # re-infer as the pool clarifies
                cfg["colors"] = infer_colors(picked, cfg)
            label = f"P{pk+1}P{pi+1}" if pk >= 0 else "pack"
            auto = "" if cfg["colors_explicit"] else f"   (colors auto: {cfg['colors'] or '—'})"
            print("\n" + "=" * 74 + f"\n  >> {label}{auto}")
            print_deck_state()                        # lead with the deck-state dashboard (if store present)
            try:
                print_table(ids, cfg, show_text=not cfg["brief"])
            except NoRatings as e:                    # show this pack again once there are numbers
                print(f"  {e}. Still trying.")
                last = None
        time.sleep(cfg["poll"])
def print_pool(ids, cfg, noun="picks"):
    data, _ = ratings(cfg["set"], cfg["fmt"], cfg["days"], cfg["refresh"])
    by_id = {str(c["mtga_id"]): c for c in data if c.get("mtga_id")}
    scry = load_scry()
    missing = stale_ids(scry, [str(i) for i in ids])  # absent OR below current schema -> (re)fetch
    if missing:
        # pass 17Lands names so a set without Scryfall arena_ids yet resolves by name instead
        resolve_ids(missing, {k: v.get("name") for k, v in by_id.items()}, cfg["set"])
        scry = load_scry()
    on = set(cfg["colors"].upper())

    # aggregate duplicates by id -> (count, record)
    from collections import Counter
    counts = Counter(str(i) for i in ids)
    cats = {"Creatures": [], "Spells": [], "Other": [], "Lands": []}
    off = []
    curve = {}  # mv -> count, on-color nonland only
    ncre = nspell = 0
    for cid, n in counts.items():
        s = by_id.get(cid)
        meta = scry.get(cid, {})
        name = (s["name"] if s else meta.get("name", f"<{cid}?>")).split("//")[0].strip()
        color = ((s.get("color") if s else meta.get("color", "")) or "C")
        cmc = meta.get("cmc", "?")
        types = " ".join(s.get("types", [])) if s else meta.get("type", "")
        if "Land" in types:
            cat = "Lands"
        elif "Creature" in types or "Vehicle" in types:
            cat = "Creatures"
        elif "Instant" in types or "Sorcery" in types:
            cat = "Spells"
        else:
            cat = "Other"
        oncol = _castable_in({"mana": meta.get("mana"), "color": color}, cfg["colors"])
        label = f"{name}{(' x'+str(n)) if n > 1 else ''} ({color}{cmc})"
        if on and not oncol and cat != "Lands":
            off.append((cmc, label))
        else:
            cats[cat].append((cmc, label))
            if cat != "Lands":
                curve[cmc] = curve.get(cmc, 0) + n
                if cat == "Creatures":
                    ncre += n
                else:
                    nspell += n

    print(f"\n  YOUR POOL — {len(ids)} {noun}" + (f"  (on-color = {cfg['colors']}){_splash_note(cfg['colors'])}" if on else "") + "\n")
    for cat in ("Creatures", "Spells", "Other", "Lands"):
        rows = sorted(cats[cat], key=lambda r: (r[0] if isinstance(r[0], int) else 99))
        if not rows:
            continue
        tot = sum(int(x[1].split(' x')[1].split(' ')[0]) if ' x' in x[1] else 1 for x in rows)
        print(f"  {cat} ({tot}):")
        print("     " + " · ".join(r[1] for r in rows) + "\n")
    if off:
        rows = sorted(off, key=lambda r: (r[0] if isinstance(r[0], int) else 99))
        print(f"  Off-color / uncastable ({len(rows)}):")
        print("     " + " · ".join(r[1] for r in rows) + "\n")

    mvs = [m for m in curve if isinstance(m, int)]
    if mvs:
        print("  Curve (on-color nonland):")
        for mv in range(0, max(mvs) + 1):
            c = curve.get(mv, 0)
            if c:
                print(f"     {mv}: {'▮'*c} {c}")
        n5plus = sum(c for m, c in curve.items() if isinstance(m, int) and m >= 5)
        print(f"\n  CABS check: {ncre} creatures (target 15-18) · {nspell} spells · "
              f"{n5plus} cards at 5+ (cap ~5-6)\n")
def print_table(ids, cfg, show_text=True):
    data, rfmt = ratings(cfg["set"], cfg["fmt"], cfg["days"], cfg["refresh"])
    by_id = {str(c["mtga_id"]): c for c in data if c.get("mtga_id")}  # identity + stats
    scry = load_scry()
    # cmc + oracle text come from Scryfall; resolve any that `warm` didn't pre-cache
    missing = stale_ids(scry, [str(i) for i in ids])  # absent OR below current schema -> (re)fetch
    if missing:
        # pass 17Lands names so a set without Scryfall arena_ids yet resolves by name instead
        resolve_ids(missing, {k: v.get("name") for k, v in by_id.items()}, cfg["set"])
        scry = load_scry()
    on = set(cfg["colors"].upper())
    ds, ds_label = load_grades_any(cfg["set"])   # external reviewer grades (Draftsim x/5 or CGB tier)

    rows = []
    for cid in ids:
        scid = str(cid)
        s = by_id.get(scid)                  # 17Lands record (stats + name/color/rarity)
        meta = scry.get(scid, {})            # Scryfall record (cmc/mana/pt/text)
        if s:
            name = s["name"].split("//")[0].strip()
            color = s.get("color") or "C"
            rarity = (s.get("rarity") or "?")[:1].upper()
            gih = s.get("ever_drawn_win_rate")
            iwd = s.get("drawn_improvement_win_rate")
            alsa = s.get("avg_seen")
            n = s.get("ever_drawn_game_count") or 0
        else:                                # no 17Lands data (basics / brand-new) -> Scryfall only
            name = meta.get("name", f"<{cid}?>")
            color = meta.get("color", "?")
            rarity = meta.get("rarity", "?")
            gih = iwd = alsa = None
            n = 0
        col = color if color else "C"
        oncol = _castable_in({"mana": meta.get("mana"), "color": col}, cfg["colors"])
        nm = name.lower()
        rows.append({"z": s.get("z") if s else None, "from": s.get("rated_in") if s else None,
                     "oncol": oncol, "name": name, "color": col,
                     "rarity": rarity, "cmc": meta.get("cmc", "?"), "mana": meta.get("mana", ""),
                     "pt": meta.get("pt", ""), "text": meta.get("text", ""),
                     "g": gih, "iwd": iwd, "alsa": alsa, "n": n,
                     "ds": ds.get(nm)})
    rows.sort(key=lambda r: -99 if r["z"] is None else r["z"], reverse=True)   # GIH WR order; unrated last

    dsh = f"{ds_label:5}" if ds else ""      # only show a grade column if that source is cached
    proxy = f"  ·  ratings: {rfmt}" if rfmt != cfg["fmt"] else ""
    print(f"\n  {cfg['set']} {cfg['fmt']}  ({len(ids)} cards"
          + (f", on-color = {cfg['colors']}" if on else "") + f"){proxy}{_splash_note(cfg['colors'])}\n")
    print(f"   {'CARD':24}{'CLR':5}{'R':3}{'MV':3}{'GIHWR':8}{'IWD':7}{'ALSA':6}{'N':8}{dsh} GRADE")
    print("  " + "-" * (74 + len(dsh)))
    for r in rows:
        mark = "▸" if (on and r["oncol"]) else " "
        g = f"{r['g']*100:.1f}%{'*' if r['from'] else ''}" if r["g"] else "n/a"
        i = f"{r['iwd']*100:+.1f}" if r["iwd"] is not None else "n/a"
        a = f"{r['alsa']:.1f}" if r["alsa"] else "n/a"
        dim = "" if (not on or r["oncol"]) else "  (off)"
        dsc = f"{(str(r['ds']) if r['ds'] is not None else '-'):5}" if ds else ""
        print(f"  {mark}{r['name'][:23]:24}{r['color']:5}{r['rarity']:3}"
              f"{str(r['cmc']):<3}{g:8}{i:7}{a:6}{str(r['n']):8}{dsc} {grade_letter(r['z'])}{dim}")
    scale = grade_scale([c.get("ever_drawn_win_rate") for c in data if not c.get("rated_in")])
    if scale and any(r["g"] for r in rows):
        print(f"\n  GRADE = GIHWR against the average {cfg['set']} card here, {scale[0]*100:.1f}%: "
              "A is far above, C average, F far below.")
        if any(r["from"] for r in rows):
            print(f"  * = its PremierDraft win rate and grade: too few {cfg['fmt']} games yet.")

    if cfg["set"] == UNKNOWN_SET:
        print("\n  Couldn't tell which set this is, so there are no win rates. Run it again with the set's\n"
              "  code, like --set TRK.")
    if show_text:
        print("\n  WHAT EACH CARD DOES (read fit, not just stats):")
        for r in rows:
            mark = "▸" if (on and r["oncol"]) else " "
            hdr = f"{r['name']} {r['mana']}".strip()
            if r["pt"]:
                hdr += f"  {r['pt']}"
            print(f"\n  {mark}{hdr}  [{r['color']} {r['rarity']} · {grade_letter(r['z']) or 'no win rate'}]")
            if r["text"]:
                for line in _wrap(r["text"], 92):
                    print(f"      {line}")
    print()
def _splash_note(colors):
    small = [COLOR_NAMES[c.upper()] for c in colors if c.islower()]
    return f"  ·  splashing {' and '.join(small)}" if small and any(c.isupper() for c in colors) else ""
def _wrap(s, width):
    out, cur = [], ""
    for w in s.split():
        if len(cur) + len(w) + 1 > width:
            out.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        out.append(cur)
    return out
