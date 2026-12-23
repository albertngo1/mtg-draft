import os, re, glob, json, time, datetime, urllib.error, urllib.request, urllib.parse
from .config import CACHE, SCRY_CACHE, UA
from .scale import grade_scale, z_score

# Scryfall cache entry schema version. Bump whenever _scry_rec() starts storing new fields
# so older thin entries (cached before the change) are treated as cache misses and lazily
# re-fetched + re-enriched. v2 added type_line/types/subtypes/keywords/loyalty/color_identity.
# v3 adds image_url (front-face normal Scryfall image) so replay.md can embed card images.
SCRYFALL_SCHEMA = 3

UNKNOWN_SET = "UNKNOWN"   # a draft whose set could not be worked out (see logread.settle_set)

def is_fresh(rec):
    """True if a cached Scryfall record is at the current schema and safe to serve.
    A record is fresh if it stamps the current schema (`_v` >= SCRYFALL_SCHEMA). Anything
    else is stale and re-fetches — including v2 entries that predate `image_url`, and
    failed-lookup placeholders (no `type_line`)."""
    if not isinstance(rec, dict):
        return False
    return rec.get("_v", 0) >= SCRYFALL_SCHEMA

def stale_ids(scry, ids):
    """Subset of `ids` that need a (re)fetch: absent from cache or holding a stale entry."""
    return [c for c in ids if not is_fresh(scry.get(c))]

class NoRatings(RuntimeError):
    """17Lands can't be reached and nothing is saved for this set and format."""

QUICK = 5              # seconds to wait for a site when the draft can go on without its answer
DOWN_SECS = 600        # a site that didn't answer is left alone this long
MISSING_SECS = 86400   # a card Scryfall doesn't have is asked for again after this long

def _get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()
def _down_file(site):
    return os.path.join(CACHE, f"{site}.down")
def _is_down(site):
    """Did `site` fail to answer in the last few minutes? Kept in a file so it holds across commands:
    each `pull` is a new process, and would otherwise wait out the same dead connection every pick."""
    try:
        return time.time() - os.path.getmtime(_down_file(site)) < DOWN_SECS
    except OSError:
        return False
def _ask(site, url, timeout=30):
    """_get, remembering whether the site answers at all. "No such card" is an answer; a timeout, a
    dropped connection, a server error or "too many requests" is not."""
    try:
        body = _get(url, timeout)
    except Exception as e:
        if not isinstance(e, urllib.error.HTTPError) or e.code >= 500 or e.code == 429:
            with open(_down_file(site), "w"):
                pass
        raise
    if os.path.exists(_down_file(site)):
        os.remove(_down_file(site))
    return body
def load_scry():
    try:
        with open(SCRY_CACHE) as f:
            return json.load(f)
    except Exception:
        return {}
def merge_scry(updates):
    """Reload-and-merge: re-read the on-disk cache immediately before writing and overlay only
    the freshly-fetched `updates` (id -> rec) on top, then write atomically. Avoids the lost-update
    race where the capture daemon's enrich and a concurrent CLI command each load the cache, mutate
    their own copy, and the last writer clobbers the other's new entries. We re-read late so we
    overwrite the smallest possible window; the atomic os.replace makes the write itself indivisible."""
    if not updates:
        return
    merged = load_scry()
    merged.update(updates)
    _atomic_json(SCRY_CACHE, merged)
def _atomic_json(path, obj):
    """Write JSON atomically, pid-suffixed tmp so concurrent writers (capture daemon + a CLI
    command both refreshing) can't interleave into the same tmp file."""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)
def _parse_type_line(type_line):
    """Split a front-face type line into (full, types, subtypes).
    'Legendary Creature — Human Detective' -> ('Legendary Creature — Human Detective',
    ['Legendary','Creature'], ['Human','Detective']). Subtypes are the post-dash words
    (creature tribes, land/artifact/enchantment subtypes); types are the supertypes+card
    types before the dash. Handles either em-dash (—) or hyphen separators from Scryfall."""
    front = (type_line or "").split("//")[0].strip()
    # Scryfall uses the em-dash, but be defensive about a plain hyphen too.
    sep = "—" if "—" in front else (" - " if " - " in front else None)
    if sep:
        left, _, right = front.partition(sep)
    else:
        left, right = front, ""
    types = left.split()
    subtypes = right.split()
    return front, types, subtypes
def _scry_rec(d):
    ci = d.get("color_identity", [])
    faces = d.get("card_faces", [])
    text = d.get("oracle_text", "")
    if not text and faces:  # split / MDFC: stitch the faces
        text = " // ".join(f.get("oracle_text", "") for f in faces if f.get("oracle_text"))
    mana = d.get("mana_cost", "") or (faces[0].get("mana_cost", "") if faces else "")
    pt = ""
    if d.get("power") is not None:
        pt = f"{d.get('power')}/{d.get('toughness')}"
    elif faces and faces[0].get("power") is not None:
        pt = f"{faces[0].get('power')}/{faces[0].get('toughness')}"
    # capture the FULL front-face type line and parse it into structured fields. The top-level
    # type_line is present for normal cards; for MDFCs/split cards fall back to the first face.
    raw_tl = d.get("type_line") or (faces[0].get("type_line", "") if faces else "")
    full_tl, types, subtypes = _parse_type_line(raw_tl)
    loyalty = d.get("loyalty")
    if loyalty is None and faces:
        loyalty = next((f.get("loyalty") for f in faces if f.get("loyalty") is not None), None)
    # Front-face card image (Scryfall CDN). For split / MDFC cards the top-level image_uris
    # is absent — fall back to the first face. `normal` is ~488x680, the right size for embed.
    imgs = d.get("image_uris") or (faces[0].get("image_uris") if faces else None) or {}
    image_url = imgs.get("normal", "") or imgs.get("large", "") or imgs.get("small", "")
    return {
        "_v": SCRYFALL_SCHEMA,                      # schema stamp; stale entries lacking it re-fetch
        "name": (d.get("name", "?").split("//")[0].strip()),
        "full_name": d.get("name", "?"),
        "cmc": int(d.get("cmc", 0)),
        "mana": mana,
        "pt": pt,
        "color": "".join(ci) if ci else "C",
        "color_identity": list(ci),
        "rarity": d.get("rarity", "?")[:1].upper(),
        "type": full_tl.split("—")[0].strip(),   # back-compat: pre-dash type only ("Creature")
        "type_line": full_tl,                      # full string, e.g. "Creature — Human Detective"
        "types": types,                            # supertypes+card types, e.g. ["Legendary","Creature"]
        "subtypes": subtypes,                      # post-dash, e.g. ["Human","Detective"]
        "keywords": d.get("keywords", []),
        "loyalty": loyalty,
        "text": text.replace("\n", " "),
        "image_url": image_url,                    # front-face normal image; replay.md embeds it
    }
def _front_name(name):
    """Front-face name, the form 17Lands uses ('A // B' -> 'A'). Match key for the name fallback."""
    return (name or "").split("//")[0].strip()
def _fetch_by_name(name, set_code=None, timeout=30):
    """Scryfall exact-name lookup, optionally pinned to a set. The fallback path for cards whose
    arena_id Scryfall has not assigned yet (every card of a set, for ~the first weeks after its
    Arena release) — see resolve_ids/set_fetch."""
    url = f"https://api.scryfall.com/cards/named?exact={urllib.parse.quote(name)}"
    if set_code:
        url += f"&set={set_code.lower()}"
    return _scry_rec(json.loads(_ask("scryfall", url, timeout)))
def resolve_ids(ids, names=None, set_code=None):
    """Return {id: {name, cmc, color, type}} resolving misses via Scryfall (cached, 1-by-1).

    Scryfall keys Arena printings by `arena_id`, but it does not assign those until some weeks
    after a set hits Arena — so for a brand-new set EVERY id 404s here and the whole set comes
    back as failed placeholders (cmc 0, no mana cost, no oracle text). `names` ({id: 17Lands card
    name}) enables the fallback: on a 404, look the card up by exact name instead, then cache the
    result under the Arena id so the rest of the pipeline (which joins on id) is unchanged.

    A card Scryfall doesn't have is remembered for a day. When Scryfall doesn't answer, the rest of
    the cards are skipped and nothing is saved, so they are looked up again later."""
    names = {str(k): v for k, v in (names or {}).items()}
    cache = load_scry()
    out, fetched = {}, {}
    for cid in ids:
        cid = str(cid)
        old = cache.get(cid) or {}
        if is_fresh(old) or time.time() - old.get("_tried", 0) < MISSING_SECS:
            out[cid] = old            # served from cache; stale/missing entries fall through to fetch
            continue
        blank = {"name": names.get(cid) or f"<{cid}?>", "full_name": "?", "cmc": 0,
                 "color": "?", "rarity": "?", "type": "(lookup failed: Scryfall didn't answer)"}
        if _is_down("scryfall"):
            out[cid] = old or blank
            continue
        try:
            rec = _scry_rec(json.loads(_ask("scryfall", f"https://api.scryfall.com/cards/arena/{cid}", QUICK)))
        except Exception as e:
            rec = None
            # no arena_id yet -> look up the exact name: in this set, else anywhere (bonus-sheet cards
            # are drafted with a set but printed under another code)
            for code in dict.fromkeys((set_code, None)):
                if rec or not names.get(cid) or _is_down("scryfall"):
                    break
                try:
                    rec = _fetch_by_name(names[cid], code, QUICK)
                except Exception:
                    rec = None
                time.sleep(0.06)
            if rec is None and _is_down("scryfall"):
                out[cid] = old or blank
                continue
            if rec is None:
                rec = {**blank, "type": f"(lookup failed: {e})", "_tried": time.time()}
        cache[cid] = rec
        out[cid] = rec
        fetched[cid] = rec     # only the freshly-fetched entries; merged in late to avoid clobbering
        time.sleep(0.06)  # be polite to Scryfall
    merge_scry(fetched)        # reload-and-merge so a concurrent writer's new entries survive
    return out
def set_fetch(set_code, id_names=None):
    """Page the whole set from Scryfall's search endpoint, caching each printing by arena_id
    (cost + oracle text + P/T). One paginated walk (~2-3 requests) instead of 1-per-card.

    Scryfall assigns `arena_id` only some weeks after a set reaches Arena, so for a brand-new
    set this walk finds the cards but caches NOTHING (every printing has arena_id None) and the
    live table ends up with MV 0 and an empty oracle-text section. `id_names` ({mtga_id: name},
    which 17Lands supplies) closes that gap: the same printings get indexed by front-face name
    and re-keyed onto the Arena ids, so the id-joined pipeline downstream needs no changes.
    Returns (n_by_arena_id, n_by_name)."""
    url = (f"https://api.scryfall.com/cards/search?q=e:{set_code.lower()}"
           f"&unique=prints&format=json")
    fetched, by_name = {}, {}
    n = 0
    while url:
        resp = json.loads(_ask("scryfall", url))
        for d in resp.get("data", []):
            rec = _scry_rec(d)
            by_name.setdefault(_front_name(rec.get("name")), rec)
            aid = d.get("arena_id")
            if aid is None:
                continue
            fetched[str(aid)] = rec
            n += 1
        url = resp.get("next_page") if resp.get("has_more") else None
        if url:
            time.sleep(0.1)
    # Name-join backfill for every id the arena_id pass didn't cover.
    n_named = 0
    for cid, name in (id_names or {}).items():
        cid = str(cid)
        if cid in fetched:
            continue
        rec = by_name.get(_front_name(name))
        if rec:
            fetched[cid] = rec
            n_named += 1
    merge_scry(fetched)        # reload-and-merge so a concurrent writer's new entries survive
    return n, n_named
def warm_set(cfg):
    """Pre-cache the whole set so live drafts make ZERO per-card queries.
    17Lands gives name/color/rarity/stats keyed by mtga_id; Scryfall supplies cost + text + P/T.
    Exits with an error when something is missing, so "Done" always means the set is ready."""
    print(f"\n  Warming {cfg['set']} from Scryfall (cost + oracle text + P/T)...")
    # 17Lands is the source of the id->name map that lets set_fetch/resolve_ids fall back to a
    # name lookup for sets Scryfall hasn't assigned arena_ids to yet.
    missing = []
    try:
        data = seventeen(cfg["set"], cfg["fmt"], cfg["days"], cfg["refresh"])
    except Exception as e:
        data = []
        missing.append(f"win rates ({e})")
    id_names = {str(c["mtga_id"]): c.get("name") for c in data if c.get("mtga_id")}
    try:
        n, n_named = set_fetch(cfg["set"], id_names)
        note = f" (+{n_named} matched by name — Scryfall has no arena_id for them yet)" if n_named else ""
        print(f"  Cached {n + n_named} printings{note}. "
              f"Scryfall cache now holds {len(load_scry())} cards.")
    except Exception as e:
        print(f"  set search failed ({e}). Falling back to per-card from 17Lands ids...")
        if _is_down("scryfall"):
            missing.append("card texts (Scryfall didn't answer)")
        else:
            got = resolve_ids(list(id_names), id_names, cfg["set"])
            unread = sum(not is_fresh(r) for r in got.values())
            if unread or not got:
                missing.append(f"card texts for {unread or 'all'} cards")
    if missing:
        raise SystemExit(f"\n  {cfg['set']} is not ready. Missing: {'; '.join(missing)}.\n"
                         f"  Check your connection and the set code, then run `warm --set {cfg['set']}` again.\n")
    print("  Done — future `pull`/`rank` for this set = 0 live queries "
          "(17Lands itself caches 24h).\n")
def _time_period(days):
    """Map a days-window to 17Lands' time_period enum (the new /api/card_data endpoint
    takes an enum, not arbitrary dates). The default 120d and the 1200d historical-proxy
    window both collapse to ALL_TIME — which is the richest sample, so that's the right
    default for an active set."""
    d = int(days)
    if d <= 1:
        return "LAST_DAY"
    if d <= 7:
        return "LAST_WEEK"
    if d <= 14:
        return "LAST_TWO_WEEKS"
    return "ALL_TIME"
_TOLD = set()          # saved lists we already said we're using, so one command says it once
def seventeen(set_code, fmt, days, refresh=False, optional=False):
    """The 17Lands card list, saved for a day. A saved copy also covers for 17Lands when it doesn't
    answer: then we only wait a few seconds, and not again for ten minutes. `optional`: the caller can
    do without this list, so don't wait long for it either."""
    path = os.path.join(CACHE, f"17lands_{set_code}_{fmt}_{days}d.json")
    have = os.path.exists(path)
    def saved(why):
        day = datetime.date.fromtimestamp(os.path.getmtime(path))
        if path not in _TOLD:
            _TOLD.add(path)
            print(f"  ⚠ {why}. Using the {set_code} {fmt} win rates saved on {day}.")
        with open(path) as f:
            return json.load(f)
    if not refresh and have and (time.time() - os.path.getmtime(path) < 86400):
        with open(path) as f:
            return json.load(f)
    hurry = (have or optional) and not refresh
    if hurry and _is_down("17lands"):
        if have:
            return saved("17Lands isn't answering")
        raise NoRatings(f"17Lands isn't answering and no {set_code} {fmt} win rates are saved")
    # 17Lands moved the live card-stats feed to /api/card_data (event_type + time_period).
    # The old /card_ratings/data endpoint still answers but now returns the card list with
    # every win-rate/seen stat nulled — so it must not be used. The new payload wraps the
    # rows in {"copyright","notes","data":[...]}; we unwrap and cache the bare list so all
    # downstream callers (and pre-existing bare-list caches) keep working unchanged.
    url = (f"https://www.17lands.com/api/card_data?expansion={set_code}"
           f"&event_type={fmt}&time_period={_time_period(days)}")
    try:
        raw = json.loads(_ask("17lands", url, QUICK if hurry else 30))
        data = raw["data"] if isinstance(raw, dict) and "data" in raw else raw
    except Exception as e:
        # 17Lands outage / network error: fall back to a stale cache if we have
        # one, otherwise surface a clear error instead of an opaque URLError.
        if have:
            return saved(f"17Lands fetch failed ({e})")
        raise NoRatings(f"17Lands fetch failed ({e}) and no {set_code} {fmt} win rates are saved") from e
    for c in data if isinstance(data, list) else []:
        c["url"] = _scryfall_image(c.get("url"))
    _atomic_json(path, data)
    return data


_LANDSCAPES = re.compile(r"^https://cards\.17landscapes\.com/\w+/(front|back)/(\w/\w/[0-9a-f-]{36})\.\w+")


def _scryfall_image(url):
    """17Lands moved card images (Nov 2026) from cards.scryfall.io to its own
    cards.17landscapes.com webp mirror, keyed by the same Scryfall card id. Map them
    back so references keep hotlinking Scryfall and --local-images' /large/ -> /normal/
    swap still works. Anything unrecognised passes through unchanged."""
    m = _LANDSCAPES.match(url or "")
    return f"https://cards.scryfall.io/large/{m.group(1)}/{m.group(2)}.jpg" if m else url


_SET_LISTS = {}   # path -> (mtime, card ids): the lists are only re-read when they change
def set_of_cards(ids):
    """The set most of these Arena card ids belong to, going by the saved 17Lands card lists, or ''
    when no saved list holds at least half of them."""
    best = {}                                     # set -> its biggest saved list (same ids in each)
    for path in glob.glob(os.path.join(CACHE, "17lands_*d.json")):
        m = re.fullmatch(r"17lands_(.+)_[A-Za-z]+_\d+d\.json", os.path.basename(path))
        if m and os.path.getsize(path) > best.get(m.group(1), ("", 0))[1]:
            best[m.group(1)] = (path, os.path.getsize(path))
    ids, hits = {str(i) for i in ids}, []
    for code, (path, _size) in best.items():
        mtime = os.path.getmtime(path)
        if _SET_LISTS.get(path, (None,))[0] != mtime:
            try:
                with open(path) as f:
                    _SET_LISTS[path] = (mtime, {str(c.get("mtga_id")) for c in json.load(f)})
            except Exception:
                continue                          # half-written or damaged list: skip it
        hits.append((len(ids & _SET_LISTS[path][1]), code))
    hits.sort(reverse=True)
    if not hits or hits[0][0] * 2 < max(len(ids), 1) or (len(hits) > 1 and hits[1][0] == hits[0][0]):
        return ""
    return hits[0][1]


_WIN_STATS = ("ever_drawn_win_rate", "ever_drawn_game_count", "drawn_improvement_win_rate", "win_rate")
def _with_z(data):
    """Give every rated card its `z`: how far it sits from this list's average (see scale.py)."""
    scale = grade_scale([c.get("ever_drawn_win_rate") for c in data])
    for c in data:
        c["z"] = z_score(c.get("ever_drawn_win_rate"), scale)
    return data
def ratings(set_code, fmt, days, refresh=False):
    """17Lands dataset for one set + format, each rated card with its `z`. 17Lands hides a card's win
    rate under 500 games, so early in a format's window (a Quick Draft re-run) most cards have none.
    Those take their win rate from the set's PremierDraft data and are marked `rated_in`; their `z` is
    measured against that list, so a grade stays comparable. A format with no win rates at all (or a
    junk format) uses the PremierDraft list whole. Returns (data, ratings_fmt_label)."""
    if set_code == UNKNOWN_SET:
        return [], fmt
    data = _with_z(seventeen(set_code, fmt, days, refresh))
    rated = [c for c in data if c.get("ever_drawn_win_rate")]
    if (data and len(rated) == len(data)) or (rated and fmt == "PremierDraft"):
        return data, fmt
    try:
        premier = _with_z(seventeen(set_code, "PremierDraft", max(int(days), 1200), refresh, bool(rated)))
    except NoRatings:                             # no answer and nothing saved: go with what there is
        return data, fmt
    known = {c.get("mtga_id"): c for c in premier if c.get("ever_drawn_win_rate")}
    if not rated:
        return (premier, "PremierDraft (historical proxy)") if known else (data, fmt)
    gaps = [c for c in data if not c.get("ever_drawn_win_rate") and c.get("mtga_id") in known]
    for c in gaps:
        p = known[c["mtga_id"]]
        c.update({k: p.get(k) for k in _WIN_STATS}, z=p["z"], rated_in="PremierDraft")
    return data, f"{fmt}, {len(gaps)} of {len(data)} cards from PremierDraft" if gaps else fmt
