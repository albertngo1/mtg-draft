"""What happened after the draft: every deck submitted, every match played, and the record.

Saved as results.json inside the draft's own folder, next to draft.json but never inside it: draft.json
is rebuilt from the log at will, results.json only ever gains facts. An event with no captured draft
(Sealed, or a draft the log lost) gets a folder of its own holding just results.json."""
import contextlib, datetime, hashlib, json, math, os, time
from collections import Counter
from .analysis import deck_colors
from .config import DRAFTS, STREAM
from .gamelog import heading, review
from .logread import event_set
from .matchlog import LogReader
from .sources import UNKNOWN_SET, _atomic_json, load_scry, ratings, resolve_ids, set_of_cards, stale_ids

FILE = "results.json"


# -- the file ---------------------------------------------------------------------------------------

def load(folder):
    """A folder's saved results, or None when it has none. A damaged file is an error, not "none"."""
    try:
        with open(os.path.join(folder, FILE)) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


@contextlib.contextmanager
def _locked(folder, wait=10):
    """One writer at a time: read, merge and write must not interleave. A lock left by a killed process
    is broken after `wait` seconds."""
    path, end = os.path.join(folder, ".results.lock"), time.time() + wait
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            if time.time() > end:
                with contextlib.suppress(OSError):
                    os.remove(path)
            time.sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


def deck_id(main):
    return hashlib.sha1(json.dumps(sorted(main.items())).encode()).hexdigest()[:8]


def merge(old, new):
    """`old` plus whatever `new` adds. Nothing known is ever dropped or replaced by "unknown", and wins
    and losses only go up, because the log is read again from the start after every restart."""
    out = json.loads(json.dumps(old or {"v": 1, "event": "", "course": None, "pool": [],
                                        "wins": 0, "losses": 0, "decks": [], "matches": {}, "basics": {}}))
    out["event"] = out["event"] or new.get("event") or ""
    out["course"] = out["course"] or new.get("course")
    if len(new.get("pool") or []) > len(out["pool"]):
        out["pool"] = new["pool"]
    for k in ("wins", "losses"):
        out[k] = max(out[k], new.get(k) or 0)
    out["basics"].update(new.get("basics") or {})
    for d in new.get("decks") or []:
        same = next((x for x in out["decks"] if x["id"] == d["id"]), None)
        if not same:
            out["decks"].append(d)
            continue
        times = [t for t in (same.get("when"), same.get("last"), d.get("when"), d.get("last")) if t]
        if times:                                   # first and last use: going back to an earlier deck
            same["when"] = min(times)               # makes that one the current deck again
            if max(times) != same["when"]:
                same["last"] = max(times)
    out["decks"].sort(key=lambda d: d.get("last") or d.get("when") or "9")      # the current deck is last
    for mid, m in (new.get("matches") or {}).items():
        have = out["matches"].setdefault(mid, {})
        for k, v in m.items():
            if have.get(k) is None or (k == "games" and _known(v) > _known(have[k])):
                have[k] = v
    return out


def _known(games):
    return sum(1 for g in games or [] if g.get("result"))


def save(folder, new):
    """Merge `new` into the folder's results. True when that changed anything."""
    os.makedirs(folder, exist_ok=True)
    with _locked(folder):
        path = os.path.join(folder, FILE)
        try:
            old = load(folder)
        except ValueError:                          # damaged: keep it for a person to look at
            os.replace(path, f"{path}.damaged-{int(time.time())}")
            old = None
        out = merge(old, new)
        if out == old:
            return False
        _atomic_json(path, out)
        return True


def _game_file(folder, match_id, number):
    return os.path.join(folder, "games", f"{match_id}-{number}.json")


def load_game(folder, match_id, number):
    try:
        with open(_game_file(folder, match_id, number)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_game(folder, match_id, game):
    """Keep the fullest account of a game: a restart can leave a second one that starts halfway."""
    have = load_game(folder, match_id, game["game"])
    if not game["turns"] or (have and len(have["turns"]) >= len(game["turns"])):
        return False
    path = _game_file(folder, match_id, game["game"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _atomic_json(path, game)
    return True


# -- which draft is it? -------------------------------------------------------------------------------

def _folders():
    try:
        names = sorted(os.listdir(DRAFTS))
    except FileNotFoundError:
        return []
    return [p for p in (os.path.join(DRAFTS, n) for n in names) if os.path.isdir(p)]


_CARDS = {}                                         # folder -> (draft.json's mtime, picked, offered)
def _draft_cards(folder):
    """(cards picked, every card offered) of a saved draft, or None. Remembered until the file changes:
    each one is 400 KB, and the capture service asks on every match."""
    path = os.path.join(folder, "draft.json")
    try:
        at = os.path.getmtime(path)
        if folder not in _CARDS or _CARDS[folder][0] != at:
            with open(path) as f:
                d = json.load(f)
            _CARDS[folder] = (at, Counter(str(c["id"]) for c in d.get("pool") or []),
                              {str(c["id"]) for p in d.get("picks") or [] for c in p["offered"]})
        return _CARDS[folder][1:]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _basics(ids):
    scry = load_scry()
    return {i for i in ids if "Basic" in (scry.get(i, {}).get("type_line") or "")}


def holds(cards, pool):
    """Is `pool` (nearly) all in `cards`? Submitted decks add free basic lands, so extra cards are fine.
    A tenth may be missing: captures lose a pick now and then. Two drafts never share nine tenths."""
    return bool(pool) and sum((Counter(cards) & Counter(pool)).values()) >= 0.9 * sum(Counter(pool).values())


def find_draft(event, cards):
    """The folder of the captured draft these cards were picked in, or None."""
    code, best = event_set(event), (0, None)
    for folder in _folders():
        if code and os.path.basename(folder).split("_")[0] not in (code, UNKNOWN_SET):
            continue
        known = _draft_cards(folder)
        if not known:
            continue
        picked, offered = known
        if len(cards) >= 40 and sum(picked.values()) >= 6:   # fewer proves nothing
            score = sum((Counter(cards) & picked).values()) if holds(cards, picked) else 0
        elif len(cards) >= 40 and not picked and offered:   # its picks weren't recorded, only its packs:
            own = set(cards) - _basics(set(cards))          # every single card must have been in one
            score = len(own) if own <= offered else 0
        else:
            score = 0
        if score > best[0]:
            best = (score, folder)
    return best[1]


def _home(event, course, cards, when):
    """The folder results for this event belong in; created when no captured draft matches."""
    alone = None                                    # a folder made here earlier, with no draft in it
    for folder in _folders():
        with contextlib.suppress(ValueError):
            have = load(folder)
            if have and ((course and have["course"] == course)
                         or (have["event"] == event and holds(cards, have["pool"]))):
                if os.path.exists(os.path.join(folder, "draft.json")):
                    return folder
                alone = folder
    draft = find_draft(event, cards)
    if draft and alone:                             # the draft turned up after its results did
        save(draft, load(alone))
        if os.path.isdir(os.path.join(alone, "games")) and not os.path.exists(os.path.join(draft, "games")):
            os.rename(os.path.join(alone, "games"), os.path.join(draft, "games"))
        os.replace(os.path.join(alone, FILE), os.path.join(alone, FILE + ".moved"))
        return draft
    if draft or alone:
        return draft or alone
    stamp = datetime.datetime.fromisoformat(when) if when else datetime.datetime.now()
    code = event_set(event) or set_of_cards(cards) or UNKNOWN_SET
    fp = hashlib.sha1(",".join(sorted(cards)).encode()).hexdigest()[:8]
    return os.path.join(DRAFTS, f"{code}_{stamp:%Y-%m-%d}_{fp}")


# -- from the log to the file -------------------------------------------------------------------------

def _flat(*stacks):
    return [i for s in stacks for i, n in (s or {}).items() for _ in range(n)]


class Recorder:
    """Saves decks and results as log bytes come in. `feed` returns the folders that changed."""

    def __init__(self):
        self.reader = LogReader()
        self.pools = {}                             # event -> (course id, pool) as last listed
        self.waiting = []                           # results seen before the log named their pool
        self.errors = self.reader.errors

    def feed(self, data):
        return self._all(self.reader.feed(data))

    def close(self):
        return self._all(self.reader.close())

    def _all(self, facts):
        changed = set()
        for fact in facts:
            try:
                changed |= self._take(fact)
            except Exception as e:                  # the next match must still be saved
                self.errors.append(f"{type(e).__name__}: {e} saving a {fact['kind']}")
        return changed

    def _take(self, fact):
        event, changed = fact["event"], set()
        if fact["kind"] == "course":
            if len(fact["pool"]) < 20 or "Draft" in fact["stage"]:      # still drafting
                return changed
            self.pools[event] = (fact["course"], fact["pool"])
            queue, self.waiting = self.waiting, []
            for old in queue:
                changed |= self._take(old)
            if not (fact["main"] or fact["wins"] or fact["losses"]):
                return changed                      # deck not built yet: nothing to save
        cards = _flat(fact["main"], fact["side"])
        course, pool = self.pools.get(event, (None, []))
        if cards and not holds(cards, pool):        # the pool listed last is another draft's
            course, pool = None, []
            if not find_draft(event, cards):
                self.waiting.append(fact)
                return changed
        elif not pool:
            self.waiting.append(fact)
            return changed
        new = {"event": event, "course": course, "pool": pool}
        when = fact.get("when") or fact.get("start") or fact.get("end")
        if fact["main"]:
            new["decks"] = [{"id": deck_id(fact["main"]), "when": when,
                             "main": fact["main"], "side": fact["side"]}]
        if fact["kind"] == "course":
            new.update(wins=fact["wins"], losses=fact["losses"])
        if fact["kind"] == "match":
            new["basics"] = fact["basics"]
            new["matches"] = {fact["id"]: {
                **{k: fact[k] for k in ("start", "end", "result", "how", "games")},
                "deck": deck_id(fact["main"]) if fact["main"] else None}}
        folder = _home(event, course, pool or cards, when)
        if save(folder, new):
            changed.add(folder)
        for g in fact.get("logs") or []:
            if save_game(folder, fact["id"], g):
                changed.add(folder)
        return changed


def scan(path=None):
    """Save every result the captured log still holds. Safe to repeat.
    Returns (folders changed, results that couldn't be tied to an event, unreadable lines)."""
    rec, changed = Recorder(), set()
    with open(path or STREAM, "rb") as f:
        while chunk := f.read(4_000_000):
            changed |= rec.feed(chunk)
    changed |= rec.close()
    return changed, rec.waiting, rec.errors


# -- reading it back ------------------------------------------------------------------------------------

def record(res):
    """(wins, losses). Arena's own count and the matches seen can each lag behind, never run ahead."""
    seen = Counter(m.get("result") for m in res["matches"].values())
    return max(res["wins"], seen["win"]), max(res["losses"], seen["loss"])


def of_draft(fp):
    """The results saved beside the draft with this fingerprint, or None."""
    for folder in _folders():
        if folder.endswith(f"_{fp}"):
            with contextlib.suppress(ValueError):
                return load(folder)
    return None


def record_line(res):
    """'2-2 · 4 of 4 matches saved', or '' when nothing was played yet."""
    won, lost = record(res)
    if not won + lost:
        return "deck submitted, no match finished yet" if res["decks"] else ""
    seen = sum(1 for m in res["matches"].values() if m.get("result") in ("win", "loss"))
    gap = "" if seen == won + lost else f"  (Arena's count; {seen} of these {won + lost} matches were captured)"
    return f"{won}-{lost}{gap}"


def cards_of(res, ids):
    """{id: Scryfall entry} for cards of these results. Basic lands come from the log itself: Scryfall
    doesn't know a new set's. Anything else unknown is looked up once and kept."""
    ids = {str(i) for i in ids}
    basic = {i: {"name": n, "cmc": 0, "mana": "", "color": "", "color_identity": [_BASIC.get(n, "")],
                 "type": "Land", "type_line": f"Basic Land — {n}"} for i, n in res.get("basics", {}).items()}
    scry = load_scry()
    missing = [i for i in stale_ids(scry, ids) if i not in basic]
    if missing:
        try:                                        # 17Lands' names find cards Scryfall has no Arena id for
            code = event_set(res["event"])
            rows, _fmt = ratings(code, "PremierDraft", 120)
            resolve_ids(missing, {str(c["mtga_id"]): c["name"] for c in rows if c.get("mtga_id")}, code)
            scry = load_scry()
        except Exception:                           # offline: say <id?> rather than fail
            pass
    return {i: basic.get(i) or scry.get(i, {}) for i in ids}


_BASIC = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}


def deck_line(res, deck):
    """A submitted deck on one line: spells by mana value, then lands."""
    cards, spells, lands = cards_of(res, deck["main"]), [], []
    for i, n in deck["main"].items():
        c = cards[i]
        name = (c.get("name") or f"<{i}?>").split("//")[0].strip()
        land = "Land" in (c.get("type_line") or c.get("type") or "")
        (lands if land else spells).append((c.get("cmc") or 0, name, n))
    return " · ".join(f"{n} {name}" for _mv, name, n in sorted(spells) + sorted(lands))


def colors_of(res, deck):
    return deck_colors([c for i, c in cards_of(res, deck["main"]).items() for _ in range(deck["main"][i])])


def last_colors(folder):
    """The colors of the deck last submitted in this draft's folder, or ''."""
    with contextlib.suppress(ValueError):
        res = load(folder)
        if res and res["decks"]:
            return colors_of(res, res["decks"][-1])
    return ""


def submitted_colors(picked):
    """The colors of the deck last submitted with these picks, or '' when none was."""
    for folder in _folders():
        with contextlib.suppress(ValueError):
            res = load(folder)
            if res and res["decks"]:
                deck = res["decks"][-1]
                if holds(picked, res["pool"]) or (not res["pool"] and holds(_flat(deck["main"], deck["side"]), picked)
                                                  and len(picked) >= 38):
                    return colors_of(res, deck)
    return ""


def every():
    """[(folder, results)] of everything saved, oldest first."""
    out = []
    for folder in _folders():
        try:
            res = load(folder)
        except ValueError:
            print(f"  (skipped, damaged: {os.path.join(folder, FILE)})")
            continue
        if res and (res["decks"] or sum(record(res))):
            out.append((folder, res))
    return sorted(out, key=lambda x: _first(x[1]) or os.path.basename(x[0]).split("_", 1)[-1])


def _first(res):
    return min((t for t in [*(d.get("when") for d in res["decks"]),
                            *(m.get("start") or m.get("end") for m in res["matches"].values())] if t), default="")


# -- what the results can and can't say -------------------------------------------------------------------

MIN_GROUP = 30          # matches on each side before two groups are compared at all


def likely_range(won, n):
    """95% range (Wilson) for the real win rate behind `won` of `n`."""
    if not n:
        return 0.0, 1.0
    z, p = 1.96, won / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (mid - half) / (1 + z * z / n), (mid + half) / (1 + z * z / n)


def chance(a, b):
    """How often luck alone gives two groups (won, lost) this far apart (Fisher's exact test)."""
    (aw, al), (bw, bl) = a, b
    n, won, size = aw + al + bw + bl, aw + bw, aw + al
    ways = lambda k: math.comb(won, k) * math.comb(n - won, size - k)
    here = ways(aw)
    return sum(w for k in range(max(0, size - (n - won)), min(won, size) + 1)
               if (w := ways(k)) <= here) / math.comb(n, size)


def compare(a, b, tests=1):
    """One plain sentence on two (won, lost) groups. It names a difference only when both groups are big
    enough and luck would show one like it less than 1 time in 20, shared over all `tests` comparisons."""
    if min(sum(a), sum(b)) < MIN_GROUP:
        return f"too few matches to compare (needs {MIN_GROUP} on each side)"
    if chance(a, b) < 0.05 / tests:
        return "a bigger gap than luck usually gives; it doesn't show the cause"
    return "no difference that luck couldn't explain"


def followed(folder):
    """Share of real choices where the player took the tool's best-rated card, or None. A pick counts when
    at least four cards were on offer and the draft's picks were recorded."""
    try:
        with open(os.path.join(folder, "draft.json")) as f:
            picks = json.load(f)["picks"]
    except (OSError, ValueError, KeyError):
        return None
    real = [p for p in picks if p.get("taken") and len(p["offered"]) >= 4 and p["offered"][0].get("gih")]
    if len(real) < 15:
        return None
    return sum(1 for p in real if p["offered"][0].get("taken")) / len(real)


def _splits(rows):
    """[(question, [(label, (won, lost))])] for the two-way comparisons worth watching."""
    def tally(pick):
        groups = {}
        for folder, res in rows:
            label = pick(folder, res)
            if label:
                w, l = groups.get(label, (0, 0)); a, b = record(res)
                groups[label] = (w + a, l + b)
        return sorted(groups.items())
    def advice(folder, _res):
        share = followed(folder)
        return None if share is None else ("took the tool's top-rated card on half the picks or more"
                                           if share >= 0.5 else "took it on fewer than half")
    colors = {}                                     # by match, not event: the deck can change in between
    for _folder, res in rows:
        kind = {d["id"]: len(colors_of(res, d)) for d in res["decks"]}
        for m in res["matches"].values():
            if m.get("result") in ("win", "loss") and kind.get(m.get("deck")):
                label = "three or more, splashes included" if kind[m["deck"]] > 2 else "one or two"
                w, l = colors.get(label, (0, 0))
                colors[label] = (w + (m["result"] == "win"), l + (m["result"] == "loss"))
    return [("Following the ratings", tally(advice)), ("Colors in the deck", sorted(colors.items()))]


def print_results(decks=False):
    rows = every()
    if not rows:
        print("\n  No results saved yet. They are saved as you play, while the capture service runs.\n"
              "  `results scan` saves what the captured log still holds.\n")
        return
    won, lost = (sum(x) for x in zip(*(record(r) for _f, r in rows)))
    n = won + lost
    print(f"\n  RESULTS — {won}-{lost} over {n} match{'es' * (n != 1)}, {len(rows)} event{'s' * (len(rows) != 1)}")
    if n:
        lo, hi = likely_range(won, n)
        print(f"  Win rate {won / n * 100:.0f}%. With {n} match{'es' * (n != 1)}, your real rate could be anywhere from "
              f"{lo * 100:.0f}% to {hi * 100:.0f}%.")
    print()
    for folder, res in rows if decks else rows[-15:]:
        versions = len(res["decks"])
        colors = colors_of(res, res["decks"][-1]) if res["decks"] else ""
        print(f"  {(_first(res) or '?')[:10]}  {res['event'] or os.path.basename(folder):34} {colors or '?':6} {record_line(res)}"
              + (f"  · {versions} deck versions" if versions > 1 else ""))
        if decks:
            for d in res["decks"]:
                print(f"      {sum(d['main'].values())} cards: {deck_line(res, d)}")
    if len(rows) > 15 and not decks:
        print(f"  … and {len(rows) - 15} earlier (all with --decks)")
    splits = _splits(rows)
    if any(groups for _q, groups in splits):
        print("\n  WHAT MAKES A DIFFERENCE?")
        for question, groups in splits:
            if not groups:
                continue
            print(f"  {question}: " + "  |  ".join(f"{label} {w}-{l}" for label, (w, l) in groups))
            print("     → " + (compare(groups[0][1], groups[1][1], len(splits)) if len(groups) == 2
                               else "nothing to compare with yet"))
    print()


def lost_games():
    """[(folder, results, match id, match, game number, outcome)], newest first."""
    out = []
    for folder, res in every():
        for mid, m in res["matches"].items():
            for number, g in enumerate(m.get("games") or [], 1):
                if g.get("result") == "loss":
                    out.append((folder, res, mid, m, number, g))
    return sorted(out, key=lambda x: (x[3].get("start") or x[3].get("end") or "", x[4]), reverse=True)


def print_review(which=1):
    """The review of the `which`-th most recent lost game."""
    lost = lost_games()
    if not lost:
        print("\n  No lost game saved yet. Games are saved as you play, while the capture service runs.\n")
        return
    if not 1 <= which <= len(lost):
        print(f"\n  Only {len(lost)} lost game{'s' * (len(lost) != 1)} saved: `review 1` is the latest.\n")
        return
    folder, res, mid, m, number, outcome = lost[which - 1]
    print(f"\n  LOSS REVIEW — {heading(res, m)}" + (f", game {number}" if len(m["games"]) > 1 else "")
          + f"   ({which} of {len(lost)} lost games, newest first)\n")
    game = load_game(folder, mid, number)
    if not game:
        print("  Only the result of this game was captured, not its turns, so there is nothing to review.\n")
        return
    cards = cards_of(res, game["kinds"])
    names = {i: (c.get("name") or f"<{i}?>").split("//")[0].strip() for i, c in cards.items()}
    flash = {i for i, c in cards.items() if "Flash" in (c.get("keywords") or [])}
    for line in review(game, outcome, names, flash):
        print(f"  {line}".rstrip())
    print()
